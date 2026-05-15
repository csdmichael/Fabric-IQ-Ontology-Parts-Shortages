from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingRegressor, RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, f1_score, mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

SUCCESS_OUTCOMES = {'resolved', 'improved', 'success', 'closed'}


def _resolve_data_path(input_dir: Path, override: Path | None, file_name: str) -> Path:
    if override is not None:
        return override
    return input_dir / file_name


def _validate_columns(df: pd.DataFrame, required_columns: list[str], label: str) -> None:
    missing = [column for column in required_columns if column not in df.columns]
    if missing:
        raise ValueError(f'{label} missing required columns: {missing}')


def _build_preprocessor(categorical_features: list[str], numeric_features: list[str]) -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            ('categorical', OneHotEncoder(handle_unknown='ignore'), categorical_features),
            ('numeric', 'passthrough', numeric_features),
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


def _prepare_risk_data(shortages: pd.DataFrame) -> pd.DataFrame:
    frame = shortages.copy()
    frame['gap_qty'] = (frame['demand_qty'] - frame['onhand_qty']).clip(lower=0)
    frame['onhand_ratio'] = frame['onhand_qty'] / frame['demand_qty'].clip(lower=1)
    frame['event_date'] = pd.to_datetime(frame['event_date'])
    frame['event_day_of_week'] = frame['event_date'].dt.dayofweek
    frame['event_week_of_year'] = frame['event_date'].dt.isocalendar().week.astype(int)
    return frame


def train_risk_models(shortages: pd.DataFrame, target_accuracy: float) -> tuple[dict[str, Any], dict[str, Pipeline]]:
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

    binary_pipeline = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(categorical_features, numeric_features)),
            ('classifier', RandomForestClassifier(n_estimators=240, random_state=42, class_weight='balanced_subsample')),
        ]
    )

    binary_pipeline.fit(X_train_b, y_train_b)
    y_pred_b = binary_pipeline.predict(X_test_b)

    binary_accuracy = accuracy_score(y_test_b, y_pred_b)
    binary_f1 = f1_score(y_test_b, y_pred_b, average='binary')

    y_severity = risk_df['severity'].astype(str)
    X_train_s, X_test_s, y_train_s, y_test_s = train_test_split(
        X, y_severity, test_size=0.2, random_state=42, stratify=y_severity
    )

    severity_pipeline = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(categorical_features, numeric_features)),
            ('classifier', RandomForestClassifier(n_estimators=260, random_state=42, class_weight='balanced_subsample')),
        ]
    )

    severity_pipeline.fit(X_train_s, y_train_s)
    y_pred_s = severity_pipeline.predict(X_test_s)

    severity_accuracy = accuracy_score(y_test_s, y_pred_s)
    severity_f1 = f1_score(y_test_s, y_pred_s, average='weighted')

    metrics = {
        'binary': {
            'targetAccuracy': float(target_accuracy),
            'accuracy': float(binary_accuracy),
            'f1': float(binary_f1),
            'classificationReport': classification_report(y_test_b, y_pred_b, output_dict=True),
            'status': 'passed' if binary_accuracy >= target_accuracy else 'below_target',
            'rowsTrain': int(len(X_train_b)),
            'rowsTest': int(len(X_test_b)),
        },
        'severity': {
            'accuracy': float(severity_accuracy),
            'f1Weighted': float(severity_f1),
            'classificationReport': classification_report(y_test_s, y_pred_s, output_dict=True),
            'rowsTrain': int(len(X_train_s)),
            'rowsTest': int(len(X_test_s)),
        },
        'features': feature_columns,
    }

    return metrics, {'binary': binary_pipeline, 'severity': severity_pipeline}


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

    model_df = daily.dropna(subset=['lag_1_rate', 'lag_7_rate', 'rolling_7_rate', 'rolling_14_rate', 'target_shortage_rate_t_plus_1']).copy()
    return model_df


def train_forecasting_model(shortages: pd.DataFrame) -> tuple[dict[str, Any], Pipeline]:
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

    forecast_pipeline = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(categorical_features, numeric_features)),
            ('regressor', GradientBoostingRegressor(random_state=42)),
        ]
    )

    forecast_pipeline.fit(X_train, y_train)
    predictions = np.clip(forecast_pipeline.predict(X_test), 0.0, 1.0)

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
    }
    return metrics, forecast_pipeline


def _outcome_to_success(series: pd.Series) -> pd.Series:
    normalized = series.astype(str).str.strip().str.lower()
    return normalized.isin(SUCCESS_OUTCOMES).astype(int)


def build_recommendation_scores(
    context_df: pd.DataFrame,
    policy_model: Pipeline,
    outcome_model: Pipeline,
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


def train_recommendation_models(shortages: pd.DataFrame, feedback: pd.DataFrame, min_feedback_rows: int) -> tuple[dict[str, Any], dict[str, Pipeline], pd.DataFrame]:
    _validate_columns(feedback, ['shortage_id', 'approved_path', 'outcome_status'], 'feedback dataset')

    merged = feedback.merge(shortages, on='shortage_id', how='inner', suffixes=('_feedback', ''))
    available_rows = len(merged)
    minimum_floor = 60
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

    policy_model = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(context_categorical, context_numeric)),
            ('classifier', RandomForestClassifier(n_estimators=220, random_state=42, class_weight='balanced_subsample')),
        ]
    )
    policy_model.fit(X_train_p, y_train_p)
    policy_predictions = policy_model.predict(X_test_p)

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

    outcome_model = Pipeline(
        steps=[
            ('preprocess', _build_preprocessor(outcome_categorical, outcome_numeric)),
            ('classifier', RandomForestClassifier(n_estimators=240, random_state=42, class_weight='balanced_subsample')),
        ]
    )
    outcome_model.fit(X_train_o, y_train_o)
    outcome_predictions = outcome_model.predict(X_test_o)

    outcome_accuracy = accuracy_score(y_test_o, outcome_predictions)
    outcome_f1 = f1_score(y_test_o, outcome_predictions, average='binary')

    action_labels = sorted(merged['approved_path'].astype(str).unique().tolist())
    recommendations = build_recommendation_scores(
        context_df=X_test_p.reset_index(drop=True),
        policy_model=policy_model,
        outcome_model=outcome_model,
        action_labels=action_labels,
    )

    metrics = {
        'policyModel': {
            'accuracy': float(policy_accuracy),
            'f1Weighted': float(policy_f1),
            'classificationReport': classification_report(y_test_p, policy_predictions, output_dict=True),
            'rowsTrain': int(len(X_train_p)),
            'rowsTest': int(len(X_test_p)),
        },
        'outcomeModel': {
            'accuracy': float(outcome_accuracy),
            'f1': float(outcome_f1),
            'classificationReport': classification_report(y_test_o, outcome_predictions, output_dict=True),
            'rowsTrain': int(len(X_train_o)),
            'rowsTest': int(len(X_test_o)),
        },
        'actions': action_labels,
        'rowsJoinedFeedback': int(available_rows),
        'requestedMinFeedbackRows': int(min_feedback_rows),
        'effectiveMinFeedbackRows': int(effective_min_feedback_rows),
        'minFeedbackFloor': int(minimum_floor),
    }

    models = {'policy': policy_model, 'outcome': outcome_model}
    return metrics, models, recommendations


def save_artifacts(output_dir: Path, metrics: dict[str, Any], model_registry: dict[str, Pipeline], recommendation_samples: pd.DataFrame | None = None) -> None:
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
    parser.add_argument(
        '--input-dir',
        type=Path,
        default=Path('fabric/output/objects'),
        help='Directory containing generated object CSV files.',
    )
    parser.add_argument(
        '--shortages-file',
        type=Path,
        default=None,
        help='Optional explicit path to shortages CSV. Overrides --input-dir default file lookup.',
    )
    parser.add_argument(
        '--feedback-file',
        type=Path,
        default=None,
        help='Optional explicit path to feedback CSV. Overrides --input-dir default file lookup.',
    )
    parser.add_argument(
        '--output-dir',
        type=Path,
        default=Path('fabric/output/model_artifacts'),
        help='Output directory for trained model artifacts and metrics.',
    )
    parser.add_argument(
        '--target-accuracy',
        type=float,
        default=0.95,
        help='Desired binary risk classifier accuracy threshold.',
    )
    parser.add_argument(
        '--min-feedback-rows',
        type=int,
        default=500,
        help='Minimum joined feedback rows required to train recommendation models.',
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    shortages_path = _resolve_data_path(args.input_dir, args.shortages_file, 'ecc.zspm_shortages.csv')
    feedback_path = _resolve_data_path(args.input_dir, args.feedback_file, 'ecc.zspm_shortages_feedback.csv')

    shortages = pd.read_csv(shortages_path)
    required_shortage_columns = [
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
    ]
    _validate_columns(shortages, required_shortage_columns, 'shortages dataset')

    feedback = pd.read_csv(feedback_path)

    risk_metrics, risk_models = train_risk_models(shortages=shortages, target_accuracy=args.target_accuracy)
    print(f"[Risk] Binary Accuracy: {risk_metrics['binary']['accuracy']:.4f}")
    print(f"[Risk] Severity Accuracy: {risk_metrics['severity']['accuracy']:.4f}")

    forecast_metrics, forecast_model = train_forecasting_model(shortages=shortages)
    print(f"[Forecast] MAE: {forecast_metrics['mae']:.4f} | RMSE: {forecast_metrics['rmse']:.4f} | R2: {forecast_metrics['r2']:.4f}")

    recommender_metrics, recommender_models, recommendation_samples = train_recommendation_models(
        shortages=shortages,
        feedback=feedback,
        min_feedback_rows=args.min_feedback_rows,
    )
    print(f"[Recommend] Policy Accuracy: {recommender_metrics['policyModel']['accuracy']:.4f}")
    print(f"[Recommend] Outcome Accuracy: {recommender_metrics['outcomeModel']['accuracy']:.4f}")

    all_models: dict[str, Pipeline] = {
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

    print(f'Artifacts written to: {args.output_dir.resolve()}')
    if risk_metrics['binary']['status'] != 'passed':
        print('Risk model target threshold not met. Continue feature and model tuning before promotion.')
    else:
        print('Multi-model pipeline training completed with target binary risk accuracy met.')


if __name__ == '__main__':
    main()
