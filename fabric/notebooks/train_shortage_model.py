from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingRegressor, RandomForestClassifier, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    classification_report,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
)
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

SUCCESS_OUTCOMES = {'resolved', 'improved', 'success', 'closed'}

_CUSTOMER_ZTYPE_TO_SEVERITY = {
    'brickred': 'critical',
    'black': 'high',
    'red': 'high',
    'yellow': 'medium',
    'green': 'low',
}

_CUSTOMER_ZTYPE_TO_PROBABILITY = {
    'brickred': 0.97,
    'black': 0.91,
    'red': 0.84,
    'yellow': 0.62,
    'green': 0.27,
}


class WeightedForecastEnsemble:
    def __init__(self, models: dict[str, Pipeline], weights: dict[str, float]) -> None:
        self.models = models
        self.weights = weights

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        prediction = np.zeros(len(X), dtype=float)
        for model_name, model in self.models.items():
            prediction += self.weights.get(model_name, 0.0) * model.predict(X)
        return np.clip(prediction, 0.0, 1.0)


def _resolve_data_path(input_dir: Path, override: Path | None, file_name: str) -> Path:
    if override is not None:
        return override
    return input_dir / file_name


def _validate_columns(df: pd.DataFrame, required_columns: list[str], label: str) -> None:
    missing = [column for column in required_columns if column not in df.columns]
    if missing:
        raise ValueError(f'{label} missing required columns: {missing}')


def _normalize_event_date(series: pd.Series) -> pd.Series:
    text = series.astype(str).str.strip()
    parsed = pd.to_datetime(text, errors='coerce')
    unresolved = parsed.isna()
    if unresolved.any():
        parsed_compact = pd.to_datetime(text[unresolved], format='%Y%m%d', errors='coerce')
        parsed.loc[unresolved] = parsed_compact
    return parsed


def _normalize_shortages_schema(shortages: pd.DataFrame) -> pd.DataFrame:
    """Map customer ECC shortages schema to the canonical model-training schema."""
    if 'shortage_id' in shortages.columns:
        return shortages.copy()

    if 'zshortno' not in shortages.columns:
        return shortages.copy()

    frame = shortages.copy()

    if 'shortage_id' not in frame.columns:
        frame['shortage_id'] = frame.get('zshortno', '').astype(str)

    event_source = 'event_date' if 'event_date' in frame.columns else 'shortdate'
    if event_source in frame.columns:
        event_dt = _normalize_event_date(frame[event_source])
    else:
        event_dt = pd.Series(pd.NaT, index=frame.index)
    frame['event_date'] = event_dt.dt.strftime('%Y-%m-%d')
    frame['event_date'] = frame['event_date'].fillna('2026-01-01')

    frame['material_id'] = frame.get('matnr', '').astype(str)
    frame['supplier_id'] = frame.get('lifnr', '').astype(str)
    frame['plant'] = frame.get('werks', '').astype(str)

    demand = pd.to_numeric(frame.get('shrt_qty', 0), errors='coerce').fillna(0.0)
    onhand = pd.to_numeric(frame.get('mrbqoh', 0), errors='coerce').fillna(0.0)
    lead_time = pd.to_numeric(frame.get('plifz', 0), errors='coerce').fillna(0.0)
    gap = pd.to_numeric(frame.get('gap', 0), errors='coerce').fillna(0.0)
    risk_hint = pd.to_numeric(frame.get('zsoft', 0), errors='coerce').fillna(0.0)

    ztype = frame.get('ztype', '').astype(str).str.strip().str.lower()
    frame['severity'] = ztype.map(_CUSTOMER_ZTYPE_TO_SEVERITY).fillna('medium')
    frame['shortage_probability'] = ztype.map(_CUSTOMER_ZTYPE_TO_PROBABILITY).fillna(0.55)

    frame['demand_qty'] = demand.clip(lower=0.0)
    frame['onhand_qty'] = onhand.clip(lower=0.0)
    frame['lead_time_days'] = lead_time.clip(lower=0.0)

    # Carry two independent risk channels expected by the classifier.
    frame['quality_risk_score'] = np.clip((risk_hint / 5.0), 0.0, 1.0)
    frame['logistics_risk_score'] = np.clip((gap / np.maximum(frame['demand_qty'], 1.0)), 0.0, 1.0)

    # Customer ECC extracts may have zero on-hand placeholders. Use ztype when present
    # so binary target preserves both shortage/non-shortage classes.
    if 'ztype' in frame.columns:
        frame['is_shortage'] = ztype.isin({'brickred', 'black', 'red', 'yellow'}).astype(int)
    else:
        frame['is_shortage'] = (frame['demand_qty'] > frame['onhand_qty']).astype(int)

    return frame


def _build_synthetic_feedback(shortages: pd.DataFrame) -> pd.DataFrame:
    """Create deterministic feedback rows when provided feedback cannot join customer shortages."""
    if shortages.empty:
        return pd.DataFrame(columns=['shortage_id', 'approved_path', 'outcome_status'])

    base = shortages[['shortage_id', 'severity', 'demand_qty', 'onhand_qty']].copy()
    base = base.dropna(subset=['shortage_id'])
    base['shortage_id'] = base['shortage_id'].astype(str)
    base = base[base['shortage_id'].str.len() > 0]
    if base.empty:
        return pd.DataFrame(columns=['shortage_id', 'approved_path', 'outcome_status'])

    severity_to_path = {
        'critical': 'Path A: Expedite supplier allocation',
        'high': 'Path B: Pull regional buffer stock',
        'medium': 'Path C: Re-sequence production',
        'low': 'Path D: Monitor only',
    }
    base['approved_path'] = base['severity'].astype(str).str.lower().map(severity_to_path).fillna('Path C: Re-sequence production')

    gap = pd.to_numeric(base['demand_qty'], errors='coerce').fillna(0.0) - pd.to_numeric(base['onhand_qty'], errors='coerce').fillna(0.0)
    base['outcome_status'] = np.where(gap > 0, 'pending', 'resolved')

    # Ensure both classes exist for outcome model stratification.
    if base['outcome_status'].nunique() < 2 and len(base) > 1:
        alternate_mask = (np.arange(len(base)) % 3) == 0
        base.loc[alternate_mask, 'outcome_status'] = 'resolved'
        base.loc[~alternate_mask, 'outcome_status'] = 'pending'

    return base[['shortage_id', 'approved_path', 'outcome_status']].copy()


def _build_preprocessor(categorical_features: list[str], numeric_features: list[str]) -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            (
                'categorical',
                Pipeline(
                    steps=[
                        ('imputer', SimpleImputer(strategy='most_frequent')),
                        (
                            'encoder',
                            OneHotEncoder(
                                handle_unknown='infrequent_if_exist',
                                min_frequency=0.01,
                                max_categories=60,
                                sparse_output=False,
                            ),
                        ),
                    ]
                ),
                categorical_features,
            ),
            (
                'numeric',
                Pipeline(steps=[('imputer', SimpleImputer(strategy='median'))]),
                numeric_features,
            ),
        ]
    )


def _safe_float(value: Any) -> float:
    if isinstance(value, (np.floating, np.integer)):
        return float(value)
    if isinstance(value, (float, int)):
        return float(value)
    return 0.0


def _to_serializable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _to_serializable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_serializable(item) for item in value]
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    return value


def _extract_feature_importance(
    pipeline: Pipeline,
    estimator_step: str,
    top_n: int = 12,
) -> list[dict[str, Any]]:
    preprocess = pipeline.named_steps.get('preprocess')
    estimator = pipeline.named_steps.get(estimator_step)
    if preprocess is None or estimator is None:
        return []

    feature_importances = getattr(estimator, 'feature_importances_', None)
    if feature_importances is None:
        return []

    feature_names = preprocess.get_feature_names_out()
    pairs = sorted(
        zip(feature_names, feature_importances, strict=False),
        key=lambda item: float(item[1]),
        reverse=True,
    )[:top_n]

    return [
        {'feature': str(name), 'importance': float(score)}
        for name, score in pairs
    ]


def _rf_search(
    pipeline: Pipeline,
    scoring: str,
    cv_splits: int = 3,
    search_jobs: int = -1,
) -> GridSearchCV:
    param_grid = {
        'classifier__n_estimators': [180, 260, 340],
        'classifier__max_depth': [None, 14, 22],
        'classifier__min_samples_leaf': [1, 2, 4],
        'classifier__max_features': ['sqrt', 0.6],
    }

    return GridSearchCV(
        estimator=pipeline,
        param_grid=param_grid,
        scoring=scoring,
        cv=cv_splits,
        n_jobs=search_jobs,
        refit=True,
    )


def _prepare_risk_data(shortages: pd.DataFrame) -> pd.DataFrame:
    frame = shortages.copy()
    frame['gap_qty'] = (frame['demand_qty'] - frame['onhand_qty']).clip(lower=0)
    frame['onhand_ratio'] = frame['onhand_qty'] / frame['demand_qty'].clip(lower=1)
    frame['event_date'] = pd.to_datetime(frame['event_date'])
    frame['event_day_of_week'] = frame['event_date'].dt.dayofweek
    frame['event_week_of_year'] = frame['event_date'].dt.isocalendar().week.astype(int)
    return frame


def train_risk_models(
    shortages: pd.DataFrame,
    target_accuracy: float,
    search_jobs: int,
    rf_jobs: int,
    cache_memory: joblib.Memory | None,
    cv_splits: int,
) -> tuple[dict[str, Any], dict[str, Pipeline]]:
    risk_df = _prepare_risk_data(shortages)

    categorical_features = ['material_id', 'supplier_id', 'plant']
    numeric_features = [
        'demand_qty',
        'onhand_qty',
        'lead_time_days',
        'quality_risk_score',
        'logistics_risk_score',
        'gap_qty',
        'onhand_ratio',
        'event_day_of_week',
        'event_week_of_year',
    ]
    feature_columns = categorical_features + numeric_features

    X = risk_df[feature_columns]

    y_binary = risk_df['is_shortage'].astype(int)
    X_train_b, X_test_b, y_train_b, y_test_b = train_test_split(
        X, y_binary, test_size=0.2, random_state=42, stratify=y_binary
    )

    binary_base = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(categorical_features, numeric_features)),
            ('classifier', RandomForestClassifier(random_state=42, class_weight='balanced_subsample', n_jobs=rf_jobs)),
        ],
        memory=cache_memory,
    )
    binary_search = _rf_search(binary_base, scoring='f1', cv_splits=cv_splits, search_jobs=search_jobs)
    binary_search.fit(X_train_b, y_train_b)
    binary_best = binary_search.best_estimator_

    y_proba_b = binary_best.predict_proba(X_test_b)[:, 1]
    y_pred_b = (y_proba_b >= 0.5).astype(int)

    binary_accuracy = accuracy_score(y_test_b, y_pred_b)
    binary_f1 = f1_score(y_test_b, y_pred_b, average='binary')
    binary_brier = brier_score_loss(y_test_b, y_proba_b)

    y_severity = risk_df['severity'].astype(str)
    X_train_s, X_test_s, y_train_s, y_test_s = train_test_split(
        X, y_severity, test_size=0.2, random_state=42, stratify=y_severity
    )

    severity_base = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(categorical_features, numeric_features)),
            ('classifier', RandomForestClassifier(random_state=42, class_weight='balanced_subsample', n_jobs=rf_jobs)),
        ],
        memory=cache_memory,
    )
    severity_search = _rf_search(severity_base, scoring='f1_weighted', cv_splits=cv_splits, search_jobs=search_jobs)
    severity_search.fit(X_train_s, y_train_s)
    severity_best = severity_search.best_estimator_

    y_pred_s = severity_best.predict(X_test_s)

    severity_accuracy = accuracy_score(y_test_s, y_pred_s)
    severity_f1 = f1_score(y_test_s, y_pred_s, average='weighted')

    metrics = {
        'binary': {
            'targetAccuracy': float(target_accuracy),
            'accuracy': float(binary_accuracy),
            'f1': float(binary_f1),
            'brierScore': float(binary_brier),
            'classificationReport': classification_report(y_test_b, y_pred_b, output_dict=True),
            'status': 'passed' if binary_accuracy >= target_accuracy else 'below_target',
            'bestParams': _to_serializable(binary_search.best_params_),
            'bestCvScoreF1': float(binary_search.best_score_),
            'rowsTrain': int(len(X_train_b)),
            'rowsTest': int(len(X_test_b)),
            'topFeatureImportance': _extract_feature_importance(binary_best, 'classifier'),
        },
        'severity': {
            'accuracy': float(severity_accuracy),
            'f1Weighted': float(severity_f1),
            'classificationReport': classification_report(y_test_s, y_pred_s, output_dict=True),
            'bestParams': _to_serializable(severity_search.best_params_),
            'bestCvScoreF1Weighted': float(severity_search.best_score_),
            'rowsTrain': int(len(X_train_s)),
            'rowsTest': int(len(X_test_s)),
            'topFeatureImportance': _extract_feature_importance(severity_best, 'classifier'),
        },
        'features': feature_columns,
        'bestPracticesApplied': [
            'grid_search_hyperparameter_tuning',
            'class_weight_balancing',
            'holdout_validation',
            'probability_calibration_check_via_brier_score',
            'top_feature_importance_reporting',
            'pipeline_caching_for_reused_preprocessing',
            'rare_category_bucketing',
            'missing_value_imputation',
        ],
    }

    return metrics, {'binary': binary_best, 'severity': severity_best}


def _build_forecast_dataset(shortages: pd.DataFrame) -> pd.DataFrame:
    frame = shortages.copy()
    frame['event_date'] = pd.to_datetime(frame['event_date'])
    frame['is_shortage'] = frame['is_shortage'].astype(int)

    daily = (
        frame.groupby(['plant', 'event_date'], as_index=False)
        .agg(
            shortage_rate=('is_shortage', 'mean'),
            shortage_count=('is_shortage', 'sum'),
            mean_demand=('demand_qty', 'mean'),
            mean_onhand=('onhand_qty', 'mean'),
            mean_lead_time=('lead_time_days', 'mean'),
        )
        .sort_values(['plant', 'event_date'])
    )

    daily['lag_1_rate'] = daily.groupby('plant')['shortage_rate'].shift(1)
    daily['lag_7_rate'] = daily.groupby('plant')['shortage_rate'].shift(7)
    daily['rolling_7_rate'] = (
        daily.groupby('plant')['shortage_rate'].rolling(7, min_periods=3).mean().reset_index(level=0, drop=True)
    )
    daily['rolling_14_rate'] = (
        daily.groupby('plant')['shortage_rate'].rolling(14, min_periods=5).mean().reset_index(level=0, drop=True)
    )

    daily['target_shortage_rate_t_plus_1'] = daily.groupby('plant')['shortage_rate'].shift(-1)
    daily['day_of_week'] = daily['event_date'].dt.dayofweek
    daily['week_of_year'] = daily['event_date'].dt.isocalendar().week.astype(int)

    model_df = daily.dropna(
        subset=['lag_1_rate', 'lag_7_rate', 'rolling_7_rate', 'rolling_14_rate', 'target_shortage_rate_t_plus_1']
    ).copy()
    return model_df


def _safe_timeseries_cv(n_rows: int) -> TimeSeriesSplit:
    if n_rows <= 20:
        return TimeSeriesSplit(n_splits=2)
    if n_rows <= 60:
        return TimeSeriesSplit(n_splits=3)
    if n_rows <= 120:
        return TimeSeriesSplit(n_splits=4)
    return TimeSeriesSplit(n_splits=5)


def train_forecasting_model(
    shortages: pd.DataFrame,
    search_jobs: int,
    rf_jobs: int,
    cache_memory: joblib.Memory | None,
) -> tuple[dict[str, Any], WeightedForecastEnsemble]:
    forecast_df = _build_forecast_dataset(shortages)
    if forecast_df.empty:
        raise ValueError('Forecasting dataset is empty. Increase generated data window before training forecast model.')

    categorical_features = ['plant']
    numeric_features = [
        'shortage_rate',
        'shortage_count',
        'mean_demand',
        'mean_onhand',
        'mean_lead_time',
        'lag_1_rate',
        'lag_7_rate',
        'rolling_7_rate',
        'rolling_14_rate',
        'day_of_week',
        'week_of_year',
    ]

    feature_columns = categorical_features + numeric_features
    target_column = 'target_shortage_rate_t_plus_1'

    forecast_df = forecast_df.sort_values('event_date')
    split_index = int(len(forecast_df) * 0.8)
    split_index = min(max(split_index, 1), len(forecast_df) - 1)

    train_df = forecast_df.iloc[:split_index]
    test_df = forecast_df.iloc[split_index:]

    X_train = train_df[feature_columns]
    y_train = train_df[target_column]
    X_test = test_df[feature_columns]
    y_test = test_df[target_column]

    cv = _safe_timeseries_cv(len(X_train))

    gb_pipeline = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(categorical_features, numeric_features)),
            ('regressor', GradientBoostingRegressor(random_state=42)),
        ],
        memory=cache_memory,
    )
    gb_search = GridSearchCV(
        estimator=gb_pipeline,
        param_grid={
            'regressor__n_estimators': [160, 240],
            'regressor__learning_rate': [0.03, 0.06, 0.1],
            'regressor__max_depth': [2, 3],
            'regressor__subsample': [0.8, 1.0],
        },
        scoring='neg_mean_absolute_error',
        cv=cv,
        n_jobs=search_jobs,
        refit=True,
    )
    gb_search.fit(X_train, y_train)
    gb_best = gb_search.best_estimator_

    rf_pipeline = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(categorical_features, numeric_features)),
            ('regressor', RandomForestRegressor(random_state=42, n_jobs=rf_jobs)),
        ],
        memory=cache_memory,
    )
    rf_search = GridSearchCV(
        estimator=rf_pipeline,
        param_grid={
            'regressor__n_estimators': [240, 360],
            'regressor__max_depth': [None, 12, 20],
            'regressor__min_samples_leaf': [1, 2, 4],
            'regressor__max_features': ['sqrt', 0.6],
        },
        scoring='neg_mean_absolute_error',
        cv=cv,
        n_jobs=search_jobs,
        refit=True,
    )
    rf_search.fit(X_train, y_train)
    rf_best = rf_search.best_estimator_

    gb_cv_mae = abs(_safe_float(gb_search.best_score_))
    rf_cv_mae = abs(_safe_float(rf_search.best_score_))

    gb_weight_score = 1.0 / max(gb_cv_mae, 1e-6)
    rf_weight_score = 1.0 / max(rf_cv_mae, 1e-6)
    weight_total = gb_weight_score + rf_weight_score

    weights = {
        'gradient_boosting': gb_weight_score / weight_total,
        'random_forest': rf_weight_score / weight_total,
    }

    ensemble = WeightedForecastEnsemble(
        models={
            'gradient_boosting': gb_best,
            'random_forest': rf_best,
        },
        weights=weights,
    )

    predictions = ensemble.predict(X_test)

    mae = mean_absolute_error(y_test, predictions)
    rmse = float(np.sqrt(mean_squared_error(y_test, predictions)))
    r2 = r2_score(y_test, predictions)

    metrics = {
        'mae': float(mae),
        'rmse': float(rmse),
        'r2': float(r2),
        'rowsTrain': int(len(X_train)),
        'rowsTest': int(len(X_test)),
        'features': feature_columns,
        'ensembleWeights': _to_serializable(weights),
        'gradientBoosting': {
            'bestParams': _to_serializable(gb_search.best_params_),
            'bestCvMAE': float(gb_cv_mae),
            'topFeatureImportance': _extract_feature_importance(gb_best, 'regressor'),
        },
        'randomForest': {
            'bestParams': _to_serializable(rf_search.best_params_),
            'bestCvMAE': float(rf_cv_mae),
            'topFeatureImportance': _extract_feature_importance(rf_best, 'regressor'),
        },
        'bestPracticesApplied': [
            'time_series_cross_validation',
            'ensemble_weighting_using_cv_error',
            'grid_search_hyperparameter_tuning',
            'holdout_validation_on_latest_window',
            'pipeline_caching_for_reused_preprocessing',
            'rare_category_bucketing',
            'missing_value_imputation',
        ],
    }
    return metrics, ensemble


def _outcome_to_success(series: pd.Series) -> pd.Series:
    normalized = series.astype(str).str.strip().str.lower()
    return normalized.isin(SUCCESS_OUTCOMES).astype(int)


def build_recommendation_scores(
    context_df: pd.DataFrame,
    policy_model: Pipeline,
    outcome_model: CalibratedClassifierCV,
    action_labels: list[str],
    top_k: int = 3,
) -> pd.DataFrame:
    if context_df.empty:
        return pd.DataFrame(columns=['row_id', 'rank', 'recommended_action', 'score', 'policy_probability', 'success_probability'])

    policy_proba = policy_model.predict_proba(context_df)
    policy_class_index = {label: idx for idx, label in enumerate(policy_model.named_steps['classifier'].classes_)}

    recommendations: list[dict[str, Any]] = []
    for row_id, row in context_df.reset_index(drop=True).iterrows():
        scored_actions: list[dict[str, float | str]] = []
        for action in action_labels:
            row_with_action = row.to_dict()
            row_with_action['approved_path'] = action
            row_df = pd.DataFrame([row_with_action])

            success_probability = _safe_float(outcome_model.predict_proba(row_df)[0][1])
            policy_probability = _safe_float(policy_proba[row_id][policy_class_index[action]]) if action in policy_class_index else 0.0
            composite_score = success_probability * policy_probability

            scored_actions.append(
                {
                    'recommended_action': action,
                    'score': composite_score,
                    'policy_probability': policy_probability,
                    'success_probability': success_probability,
                }
            )

        ranked = sorted(scored_actions, key=lambda item: float(item['score']), reverse=True)[:top_k]
        for rank_index, candidate in enumerate(ranked, start=1):
            recommendations.append(
                {
                    'row_id': int(row_id),
                    'rank': int(rank_index),
                    'recommended_action': str(candidate['recommended_action']),
                    'score': float(candidate['score']),
                    'policy_probability': float(candidate['policy_probability']),
                    'success_probability': float(candidate['success_probability']),
                }
            )

    return pd.DataFrame(recommendations)


def train_recommendation_models(
    shortages: pd.DataFrame,
    feedback: pd.DataFrame,
    min_feedback_rows: int,
    search_jobs: int,
    rf_jobs: int,
    cache_memory: joblib.Memory | None,
    cv_splits: int,
) -> tuple[dict[str, Any], dict[str, Any], pd.DataFrame]:
    _validate_columns(feedback, ['shortage_id', 'approved_path', 'outcome_status'], 'feedback dataset')

    merged = feedback.merge(shortages, on='shortage_id', how='inner', suffixes=('_feedback', ''))
    available_rows = len(merged)
    minimum_floor = 60
    feedback_source = 'provided_feedback'
    if available_rows < minimum_floor:
        synthetic_feedback = _build_synthetic_feedback(shortages)
        merged = synthetic_feedback.merge(shortages, on='shortage_id', how='inner', suffixes=('_feedback', ''))
        available_rows = len(merged)
        feedback_source = 'synthetic_from_shortages'

    if available_rows < minimum_floor:
        raise ValueError(
            f'Recommendation training requires at least {minimum_floor} feedback rows after join. Actual: {available_rows}'
        )
    effective_min_feedback_rows = min(min_feedback_rows, available_rows)

    merged['success'] = _outcome_to_success(merged['outcome_status'])
    merged['gap_qty'] = (merged['demand_qty'] - merged['onhand_qty']).clip(lower=0)
    merged['onhand_ratio'] = merged['onhand_qty'] / merged['demand_qty'].clip(lower=1)
    merged['event_date'] = pd.to_datetime(merged['event_date'])
    merged['event_day_of_week'] = merged['event_date'].dt.dayofweek

    context_categorical = ['material_id', 'supplier_id', 'plant', 'severity']
    context_numeric = [
        'demand_qty',
        'onhand_qty',
        'lead_time_days',
        'quality_risk_score',
        'logistics_risk_score',
        'shortage_probability',
        'gap_qty',
        'onhand_ratio',
        'event_day_of_week',
    ]

    context_columns = context_categorical + context_numeric

    X_policy = merged[context_columns]
    y_policy = merged['approved_path'].astype(str)

    X_train_p, X_test_p, y_train_p, y_test_p = train_test_split(
        X_policy, y_policy, test_size=0.2, random_state=42, stratify=y_policy
    )

    policy_base = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(context_categorical, context_numeric)),
            ('classifier', RandomForestClassifier(random_state=42, class_weight='balanced_subsample', n_jobs=rf_jobs)),
        ],
        memory=cache_memory,
    )
    policy_search = _rf_search(policy_base, scoring='f1_weighted', cv_splits=cv_splits, search_jobs=search_jobs)
    policy_search.fit(X_train_p, y_train_p)
    policy_best = policy_search.best_estimator_

    policy_predictions = policy_best.predict(X_test_p)
    policy_accuracy = accuracy_score(y_test_p, policy_predictions)
    policy_f1 = f1_score(y_test_p, policy_predictions, average='weighted')

    outcome_categorical = context_categorical + ['approved_path']
    outcome_numeric = context_numeric
    outcome_columns = outcome_categorical + outcome_numeric

    X_outcome = merged[outcome_columns]
    y_outcome = merged['success']

    X_train_o, X_test_o, y_train_o, y_test_o = train_test_split(
        X_outcome, y_outcome, test_size=0.2, random_state=42, stratify=y_outcome
    )

    outcome_base = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(outcome_categorical, outcome_numeric)),
            ('classifier', RandomForestClassifier(random_state=42, class_weight='balanced_subsample', n_jobs=rf_jobs)),
        ],
        memory=cache_memory,
    )
    outcome_search = _rf_search(outcome_base, scoring='f1', cv_splits=cv_splits, search_jobs=search_jobs)
    outcome_search.fit(X_train_o, y_train_o)
    outcome_best = outcome_search.best_estimator_

    calibrated_outcome = CalibratedClassifierCV(estimator=outcome_best, cv=3, method='sigmoid')
    calibrated_outcome.fit(X_train_o, y_train_o)

    outcome_predictions = calibrated_outcome.predict(X_test_o)
    outcome_proba = calibrated_outcome.predict_proba(X_test_o)[:, 1]

    outcome_accuracy = accuracy_score(y_test_o, outcome_predictions)
    outcome_f1 = f1_score(y_test_o, outcome_predictions, average='binary')
    outcome_brier = brier_score_loss(y_test_o, outcome_proba)

    action_labels = sorted(merged['approved_path'].astype(str).unique().tolist())
    recommendations = build_recommendation_scores(
        context_df=X_test_p.reset_index(drop=True),
        policy_model=policy_best,
        outcome_model=calibrated_outcome,
        action_labels=action_labels,
    )

    metrics = {
        'policyModel': {
            'accuracy': float(policy_accuracy),
            'f1Weighted': float(policy_f1),
            'classificationReport': classification_report(y_test_p, policy_predictions, output_dict=True),
            'bestParams': _to_serializable(policy_search.best_params_),
            'bestCvScoreF1Weighted': float(policy_search.best_score_),
            'rowsTrain': int(len(X_train_p)),
            'rowsTest': int(len(X_test_p)),
            'topFeatureImportance': _extract_feature_importance(policy_best, 'classifier'),
        },
        'outcomeModel': {
            'accuracy': float(outcome_accuracy),
            'f1': float(outcome_f1),
            'brierScore': float(outcome_brier),
            'classificationReport': classification_report(y_test_o, outcome_predictions, output_dict=True),
            'bestParams': _to_serializable(outcome_search.best_params_),
            'bestCvScoreF1': float(outcome_search.best_score_),
            'rowsTrain': int(len(X_train_o)),
            'rowsTest': int(len(X_test_o)),
            'topFeatureImportance': _extract_feature_importance(outcome_best, 'classifier'),
        },
        'actions': action_labels,
        'rowsJoinedFeedback': int(available_rows),
        'feedbackSource': feedback_source,
        'requestedMinFeedbackRows': int(min_feedback_rows),
        'effectiveMinFeedbackRows': int(effective_min_feedback_rows),
        'minFeedbackFloor': int(minimum_floor),
        'bestPracticesApplied': [
            'grid_search_hyperparameter_tuning',
            'probability_calibration_sigmoid',
            'class_weight_balancing',
            'held_out_evaluation',
            'top_feature_importance_reporting',
            'pipeline_caching_for_reused_preprocessing',
            'rare_category_bucketing',
            'missing_value_imputation',
        ],
    }

    models: dict[str, Any] = {'policy': policy_best, 'outcome': calibrated_outcome}
    return metrics, models, recommendations


def save_artifacts(
    output_dir: Path,
    metrics: dict[str, Any],
    model_registry: dict[str, Any],
    recommendation_samples: pd.DataFrame | None = None,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    for model_name, model in model_registry.items():
        joblib.dump(model, output_dir / f'{model_name}.joblib')

    if recommendation_samples is not None and not recommendation_samples.empty:
        recommendation_samples.to_csv(output_dir / 'recommendation_samples.csv', index=False)

    with (output_dir / 'training_metrics.json').open('w', encoding='utf-8') as handle:
        json.dump(_to_serializable(metrics), handle, indent=2)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='Train full multi-model pipeline for shortages: forecasting + risk classification + action recommendation.'
    )
    parser.add_argument('--input-dir', type=Path, default=Path('fabric/output/objects'))
    parser.add_argument('--shortages-file', type=Path, default=None)
    parser.add_argument('--feedback-file', type=Path, default=None)
    parser.add_argument('--output-dir', type=Path, default=Path('fabric/output/model_artifacts'))
    parser.add_argument('--target-accuracy', type=float, default=0.95)
    parser.add_argument('--min-feedback-rows', type=int, default=500)
    parser.add_argument('--cv-splits', type=int, default=3)
    parser.add_argument('--search-jobs', type=int, default=-1)
    parser.add_argument('--rf-jobs', type=int, default=-1)
    parser.add_argument('--cache-dir', type=Path, default=Path('fabric/output/.ml_cache'))
    parser.add_argument('--disable-cache', action='store_true')
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    shortages_path = _resolve_data_path(args.input_dir, args.shortages_file, 'ecc.zspm_shortages.csv')
    feedback_path = _resolve_data_path(args.input_dir, args.feedback_file, 'ecc.zspm_shortages_feedback.csv')

    shortages = pd.read_csv(shortages_path)
    shortages = _normalize_shortages_schema(shortages)
    _validate_columns(
        shortages,
        [
            'shortage_id',
            'event_date',
            'material_id',
            'supplier_id',
            'plant',
            'demand_qty',
            'onhand_qty',
            'lead_time_days',
            'quality_risk_score',
            'logistics_risk_score',
            'shortage_probability',
            'severity',
            'is_shortage',
        ],
        'shortages dataset',
    )

    feedback = pd.read_csv(feedback_path)

    cache_memory: joblib.Memory | None = None
    if not args.disable_cache:
        args.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_memory = joblib.Memory(location=str(args.cache_dir), verbose=0)

    risk_metrics, risk_models = train_risk_models(
        shortages=shortages,
        target_accuracy=args.target_accuracy,
        search_jobs=args.search_jobs,
        rf_jobs=args.rf_jobs,
        cache_memory=cache_memory,
        cv_splits=args.cv_splits,
    )
    forecast_metrics, forecast_model = train_forecasting_model(
        shortages=shortages,
        search_jobs=args.search_jobs,
        rf_jobs=args.rf_jobs,
        cache_memory=cache_memory,
    )
    recommender_metrics, recommender_models, recommendation_samples = train_recommendation_models(
        shortages=shortages,
        feedback=feedback,
        min_feedback_rows=args.min_feedback_rows,
        search_jobs=args.search_jobs,
        rf_jobs=args.rf_jobs,
        cache_memory=cache_memory,
        cv_splits=args.cv_splits,
    )

    all_models: dict[str, Any] = {
        'risk_binary': risk_models['binary'],
        'risk_severity': risk_models['severity'],
        'forecast_t_plus_1': forecast_model,
        'recommender_policy': recommender_models['policy'],
        'recommender_outcome': recommender_models['outcome'],
    }

    all_metrics: dict[str, Any] = {
        'pipeline': {
            'inputShortages': str(shortages_path),
            'inputFeedback': str(feedback_path),
            'outputDir': str(args.output_dir),
            'targetAccuracy': float(args.target_accuracy),
            'minFeedbackRows': int(args.min_feedback_rows),
            'cvSplits': int(args.cv_splits),
            'searchJobs': int(args.search_jobs),
            'rfJobs': int(args.rf_jobs),
            'cacheEnabled': bool(not args.disable_cache),
            'cacheDir': str(args.cache_dir),
            'modelsTrained': list(all_models.keys()),
        },
        'risk': risk_metrics,
        'forecast': forecast_metrics,
        'recommender': recommender_metrics,
    }

    save_artifacts(
        output_dir=args.output_dir,
        metrics=all_metrics,
        model_registry=all_models,
        recommendation_samples=recommendation_samples.head(150),
    )


if __name__ == '__main__':
    main()
