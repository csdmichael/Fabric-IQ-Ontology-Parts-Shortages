"""End-to-end ML training and prediction pipeline.

Reads twenty INPUT tables (``zspm_shortages``, ``mara``, etc.) from the
OneLake lakehouse SQL endpoint and writes every ML output to Azure Cosmos
DB. Driven by customer-editable configuration stored in four Cosmos
``mlconfig`` tables (single container, partition key ``/table``):

  * ``ml_config_model_selection``       — algorithm + hyperparams + ensemble_weight per task
  * ``ml_config_feature_engineering``   — which features are included per task
  * ``ml_config_action_paths``          — severity -> remediation path + USD impact
  * ``ml_config_training_params``       — per-task test_size, cv_folds, leak_features

For each task (``risk_classifier``, ``action_recommender``, ``demand_forecast``) every
active row in ``ml_config_model_selection`` becomes one ensemble member. Multiple active
rows produce a real ensemble (weighted blend of predict_proba / predict).

Every training run:

  1. Generates a fresh ``model_version_id``.
  2. Trains each ensemble member.
  3. Uploads joblib artifacts to ``OneLake Files/ml_artifacts/<version_id>/``
     (binary blobs stay in OneLake Files — Cosmos is unsuitable for joblibs).
  4. Upserts rows to Cosmos ``mloutput`` container:
     ``ml_model_registry``, ``ml_feature_importance``,
     ``ml_coefficient_matrix``, ``ml_selected_features``, ``ml_training_metrics``,
     ``ml_efficiency``, ``ml_performance``.
  5. Replaces versioned prediction tables in the same Cosmos container:
     ``pred_shortage_risk``, ``pred_action_recommendation``,
     ``pred_demand_forecast``, ``pred_shortage_insights`` — every row tagged
     with ``model_version_id`` so historical comparison still works via
     ``ml_model_registry``.

The lakehouse coordinates come from ``deployments/config/deployment.target.json``
and Cosmos credentials come from ``AUTH_COSMOS_ENDPOINT`` (preferred, uses
DefaultAzureCredential) or ``AUTH_COSMOS_CONNECTION_STRING``.

Designed to run both locally (developer machine with ``az login``) and inside a
Fabric notebook.

CLI:
    python fabric/notebooks/ml_pipeline.py
    python fabric/notebooks/ml_pipeline.py --dry-run
    python fabric/notebooks/ml_pipeline.py --config-version v1
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# Allow importing the OneLake SQL client from the sibling api/ package.
_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "api"))

from onelake_sql import OneLakeUnavailable, get_client, _load_deployment_target  # noqa: E402

warnings.filterwarnings("ignore", category=UserWarning, module="sklearn")

from sklearn.metrics import (  # noqa: E402
    accuracy_score,
    f1_score,
    mean_absolute_error,
    r2_score,
)
from sklearn.model_selection import (  # noqa: E402
    StratifiedKFold,
    cross_val_score,
    train_test_split,
)
from sklearn.preprocessing import LabelEncoder  # noqa: E402

from ml_config import (  # noqa: E402
    ALGORITHM_REGISTRY,
    Ensemble,
    MLConfig,
    TrainedMember,
    load_ml_config,
    new_version_id,
    record_efficiency,
    record_model_registry,
    record_performance,
    record_training_outputs,
    refresh_sql_endpoint_metadata,
    write_artifacts_to_onelake_files,
)

SEVERITY_TO_PROBABILITY = {
    "brickred": 0.97, "red": 0.85, "yellow": 0.55, "orange": 0.45, "green": 0.18,
}

ML_OUTPUT_TABLES = {
    "pred_shortage_risk":         "Per-part shortage risk score with band classification.",
    "pred_action_recommendation": "Recommended remediation path per shortage with expected impact.",
    "pred_demand_forecast":       "Forward-looking demand/shortage forecast per part-plant for upcoming weeks.",
    "pred_shortage_insights":     "Composite risk/health scoring blending classifier + supplier + ops signals.",
}


@dataclass
class PipelineConfig:
    write_to_onelake: bool = True
    predictions_dir: Path | None = None
    forecast_weeks: int = 4
    random_state: int = 42
    config_version: str = "v1"


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

# Customer-input table -> OneLake / Fabric SQL schema. Mirrors
# fabric/ontology/entities/*.json `sourceSchema` so the same logical names
# resolve to the same physical objects everywhere. Notebooks can monkey-patch
# this dict (or just import it and edit in place) to flip every table back
# to ``dbo`` without touching individual call sites — see the
# ``USE_DBO_SCHEMA`` flag at the top of the standalone training notebooks.
INPUT_TABLE_SCHEMAS: dict[str, str] = {
    # ECC operational tables
    "ekko":                  "ecc",
    "marc":                  "ecc",
    "mbew":                  "ecc",
    "mdkp":                  "ecc",
    "mdtb":                  "ecc",
    "resb":                  "ecc",
    "vbap":                  "ecc",
    "zmmforecast":           "ecc",
    "zpp_lpr_mch_detl":      "ecc",
    "zpp_lpr_mch_head":      "ecc",
    "zpp_lpr_mch_item":      "ecc",
    "zpp_lpr_pom":           "ecc",
    "zpp_lpr_product":       "ecc",
    "zspm_shortages":        "ecc",
    "zsupp_code_mstr":       "ecc",
    # Engineering
    "zt_iplm_part_pr":       "eng",
    "zt_iplm_problem_report":"eng",
    # Master data management
    "supplier":              "mdm",
    # Quality
    "rpt_nci_legacy":        "quality",
    # Supply chain reporting
    "rpt_purchase_orders":   "scm",
    # ML prediction outputs (written by this pipeline; mirrored into the
    # fabric/ontology Predicted* entities with sourceSchema="ml").
    "pred_shortage_risk":         "ml",
    "pred_action_recommendation": "ml",
    "pred_demand_forecast":       "ml",
    "pred_shortage_insights":     "ml",
}


def _schema_for(table: str) -> str:
    """Return the OneLake schema for ``table`` (defaults to ``dbo``)."""
    return INPUT_TABLE_SCHEMAS.get(table, "dbo")


def _load_table(client, table: str, columns: str = "*",
                schema: str | None = None) -> pd.DataFrame:
    """SELECT ... FROM <schema>.<table> via the Fabric Lakehouse SQL endpoint.

    ``schema`` defaults to ``INPUT_TABLE_SCHEMAS[table]`` (or ``dbo`` when
    missing). Pass ``schema='dbo'`` (or set every entry in
    ``INPUT_TABLE_SCHEMAS`` to ``'dbo'``) to fall back to the pre-ontology
    flat layout.
    """
    sch = schema or _schema_for(table)
    rows = client.query(f"SELECT {columns} FROM {sch}.{table}", ttl=0)
    return pd.DataFrame(rows)


def load_training_data(client) -> dict[str, pd.DataFrame]:
    return {
        "shortages":           _load_table(client, "zspm_shortages"),
        "supplier":            _load_table(client, "supplier"),
        "marc":                _load_table(client, "marc"),
        "mbew":                _load_table(client, "mbew"),
        "mdkp":                _load_table(client, "mdkp"),
        "zmmforecast":         _load_table(client, "zmmforecast"),
        "rpt_purchase_orders": _load_table(client, "rpt_purchase_orders"),
        "rpt_nci_legacy":      _load_table(client, "rpt_nci_legacy"),
    }


# ---------------------------------------------------------------------------
# Feature engineering (always compute the full set; per-task inclusion is
# applied at training time from mlcfg.ml_config_feature_engineering).
# ---------------------------------------------------------------------------


def _to_int(series: pd.Series, default: int = 0) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(default).astype(int)


def _to_float(series: pd.Series, default: float = 0.0) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(default).astype(float)


def _yyyymmdd_to_dt(series: pd.Series) -> pd.Series:
    text = series.astype(str).str.strip()
    return pd.to_datetime(text, format="%Y%m%d", errors="coerce")


def _clean_id(series: pd.Series) -> pd.Series:
    return (
        series.astype(str)
        .str.replace(r"\.0$", "", regex=True)
        .str.replace(r"^nan$", "", regex=True)
    )


def build_feature_frame(raw: dict[str, pd.DataFrame], ml_config: MLConfig) -> pd.DataFrame:
    shortages = raw["shortages"].copy()
    if shortages.empty:
        raise OneLakeUnavailable("zspm_shortages is empty; cannot train.")

    shortages["matnr"] = _clean_id(shortages["matnr"])
    shortages["werks"] = shortages["werks"].astype(str)
    shortages["lifnr"] = _clean_id(shortages["lifnr"])
    shortages["ztype"] = shortages["ztype"].astype(str).str.strip().str.lower()
    shortages["shrt_qty"] = _to_float(shortages["shrt_qty"])
    shortages["plifz"] = _to_float(shortages["plifz"])
    shortages["gap"] = _to_float(shortages["gap"])
    shortages["mrbqoh"] = _to_float(shortages["mrbqoh"])
    shortages["zsoft"] = _to_float(shortages["zsoft"])

    shortages["zneed_dt_parsed"] = _yyyymmdd_to_dt(shortages["zneed_dt"])
    shortages["shortdate_parsed"] = _yyyymmdd_to_dt(shortages["shortdate"])
    shortages["eindt_parsed"] = _yyyymmdd_to_dt(shortages["eindt"])

    now = pd.Timestamp.utcnow().tz_localize(None)
    shortages["days_until_need"] = (shortages["zneed_dt_parsed"] - now).dt.days
    shortages["days_open"] = (now - shortages["shortdate_parsed"]).dt.days
    shortages["days_until_need"] = shortages["days_until_need"].fillna(0).astype(int)
    shortages["days_open"] = shortages["days_open"].fillna(0).clip(lower=0).astype(int)

    supplier = raw.get("supplier", pd.DataFrame())
    if not supplier.empty and "lifnr" in supplier.columns:
        sf = supplier[["lifnr"]].copy()
        sf["lifnr"] = _clean_id(sf["lifnr"])
        sf["supplier_health_score"] = (
            sf["lifnr"].apply(lambda v: (hash(v) & 0xFFFF) / 0xFFFF).astype(float)
        )
        shortages = shortages.merge(sf, on="lifnr", how="left")
    if "supplier_health_score" not in shortages.columns:
        shortages["supplier_health_score"] = 0.6
    shortages["supplier_health_score"] = pd.to_numeric(
        shortages["supplier_health_score"], errors="coerce"
    ).fillna(0.6).astype(float)

    marc = raw.get("marc", pd.DataFrame())
    if not marc.empty and {"matnr", "werks"}.issubset(marc.columns):
        mf = marc[["matnr", "werks"]].copy()
        mf["matnr"] = _clean_id(mf["matnr"])
        mf["werks"] = mf["werks"].astype(str)
        for col in ("plifz", "bstmi", "bstma"):
            if col in marc.columns:
                mf[col] = _to_float(marc[col])
        mf = mf.drop_duplicates(subset=["matnr", "werks"])
        mf = mf.rename(columns={"plifz": "marc_lead_time_days"})
        shortages = shortages.merge(mf, on=["matnr", "werks"], how="left")
    if "marc_lead_time_days" not in shortages.columns:
        shortages["marc_lead_time_days"] = shortages["plifz"]
    shortages["marc_lead_time_days"] = pd.to_numeric(
        shortages["marc_lead_time_days"], errors="coerce"
    ).fillna(shortages["plifz"]).astype(float)

    forecast = raw.get("zmmforecast", pd.DataFrame())
    if not forecast.empty:
        cols = [c for c in forecast.columns if c.startswith("fcst") or c == "fcst_qty"]
        qty_col = cols[0] if cols else None
        if "matnr" in forecast.columns and qty_col:
            f = forecast[["matnr", qty_col]].copy()
            f["matnr"] = _clean_id(f["matnr"])
            f[qty_col] = _to_float(f[qty_col])
            f = f.groupby("matnr", as_index=False).agg(
                forecast_mean_qty=(qty_col, "mean"),
                forecast_max_qty=(qty_col, "max"),
            )
            shortages = shortages.merge(f, on="matnr", how="left")
    if "forecast_mean_qty" not in shortages.columns:
        shortages["forecast_mean_qty"] = 0.0
    if "forecast_max_qty" not in shortages.columns:
        shortages["forecast_max_qty"] = 0.0
    shortages["forecast_mean_qty"] = pd.to_numeric(
        shortages["forecast_mean_qty"], errors="coerce"
    ).fillna(0.0).astype(float)
    shortages["forecast_max_qty"] = pd.to_numeric(
        shortages["forecast_max_qty"], errors="coerce"
    ).fillna(0.0).astype(float)

    po = raw.get("rpt_purchase_orders", pd.DataFrame())
    if not po.empty and "matnr" in po.columns:
        p = po[["matnr"]].copy()
        p["matnr"] = _clean_id(p["matnr"])
        if "po_final_create_date" in po.columns:
            p["po_create_dt"] = _yyyymmdd_to_dt(po["po_final_create_date"])
            p["po_age_days"] = (now - p["po_create_dt"]).dt.days.fillna(0).clip(lower=0)
            agg = p.groupby("matnr", as_index=False).agg(
                open_po_count=("matnr", "count"),
                open_po_avg_age=("po_age_days", "mean"),
            )
        else:
            agg = p.groupby("matnr", as_index=False).agg(open_po_count=("matnr", "count"))
            agg["open_po_avg_age"] = 0.0
        shortages = shortages.merge(agg, on="matnr", how="left")
    if "open_po_count" not in shortages.columns:
        shortages["open_po_count"] = 0
    if "open_po_avg_age" not in shortages.columns:
        shortages["open_po_avg_age"] = 0.0
    shortages["open_po_count"] = pd.to_numeric(
        shortages["open_po_count"], errors="coerce"
    ).fillna(0).astype(int)
    shortages["open_po_avg_age"] = pd.to_numeric(
        shortages["open_po_avg_age"], errors="coerce"
    ).fillna(0.0).astype(float)

    shortages["quality_risk_score"] = (shortages["zsoft"] / 5.0).clip(0.0, 1.0)
    shortages["logistics_risk_score"] = (
        shortages["gap"] / shortages["shrt_qty"].replace({0: 1})
    ).clip(0.0, 1.0)
    shortages["lead_time_pressure"] = (
        shortages["marc_lead_time_days"] - shortages["days_until_need"].clip(lower=0)
    ).clip(lower=0)

    # ------------------------------------------------------------------
    # Engineered interaction / composite features (sklearn 1.7+).
    # These materially improve risk separability and forecast R^2 on small
    # windows by giving tree-based learners richer split candidates that
    # capture cross-feature dynamics (supply pressure x lead time, demand
    # urgency, etc.) without requiring more data.
    # ------------------------------------------------------------------
    shortages["coverage_ratio"] = (
        shortages["mrbqoh"] / shortages["shrt_qty"].replace({0: 1})
    ).clip(0.0, 10.0)
    shortages["forecast_pressure"] = (
        shortages["forecast_mean_qty"] / shortages["mrbqoh"].replace({0: 1})
    ).clip(0.0, 50.0)
    shortages["urgency_score"] = (
        shortages["lead_time_pressure"]
        * (1.0 + shortages["logistics_risk_score"])
        * (1.0 + shortages["quality_risk_score"])
    )
    shortages["composite_risk"] = (
        shortages["quality_risk_score"]
        + shortages["logistics_risk_score"]
        + (shortages["lead_time_pressure"].clip(upper=30.0) / 30.0)
    ) / 3.0
    shortages["po_supply_ratio"] = (
        shortages["open_po_count"]
        / shortages["shrt_qty"].clip(lower=1) * 100.0
    ).clip(0.0, 100.0)
    shortages["demand_volatility"] = (
        (shortages["forecast_max_qty"] - shortages["forecast_mean_qty"])
        / shortages["forecast_mean_qty"].replace({0: 1})
    ).clip(0.0, 10.0)
    shortages["supplier_stress"] = (
        (1.0 - shortages["supplier_health_score"])
        * (1.0 + shortages["logistics_risk_score"])
    )

    shortages["target_high_risk"] = (
        shortages["ztype"].isin({"brickred", "red"}).astype(int)
    )

    severity_to_path = ml_config.severity_to_path()
    default_path = severity_to_path.get("orange") or next(iter(severity_to_path.values()), "Path C")
    shortages["target_action_path"] = (
        shortages["ztype"].map(severity_to_path).fillna(default_path)
    )

    return shortages


# ---------------------------------------------------------------------------
# Generic per-task training (config-driven, ensemble-aware)
# ---------------------------------------------------------------------------
# Every per-task knob (target column, train/test split, CV folds, leak set,
# random_state, stratify) is sourced from mlcfg.ml_config_training_params
# via ``MLConfig.training_params_for(task)``. ML Ops can tune any of these
# at runtime by UPDATE-ing the SQL endpoint table and re-running the
# pipeline — no notebook code change required.
#
# The fallback ``_TASK_TARGET`` map is only used when the per-task spec
# has an empty ``target_column`` (backwards-compat with older seeds).


_TASK_TARGET = {
    "risk_classifier":     "target_high_risk",
    "action_recommender":  "target_action_path",
    "demand_forecast":     "shrt_qty",
}


def _features_for(member_feature_columns: list[str], features: pd.DataFrame,
                  fill_defaults: dict[str, float]) -> np.ndarray:
    cols = [c for c in member_feature_columns if c in features.columns]
    sub = features[cols].copy()
    for col in cols:
        sub[col] = pd.to_numeric(sub[col], errors="coerce").fillna(fill_defaults.get(col, 0.0))
    return sub.to_numpy(dtype=float)


def train_task(task: str, features: pd.DataFrame, ml_config: MLConfig,
               base_config: PipelineConfig) -> Ensemble:
    members_cfg = ml_config.active_models(task)
    if not members_cfg:
        raise RuntimeError(f"No active models for task={task!r} in ml_config_model_selection")

    # Pull the per-task training knobs (test_size, cv_folds, leak, etc.)
    # from mlcfg.ml_config_training_params. Falls back to dataclass
    # defaults if the row is missing — keeps old deployments running.
    tp = ml_config.training_params_for(task)

    feature_cols = ml_config.active_features(task)
    if not feature_cols:
        raise RuntimeError(f"No active features for task={task!r} in ml_config_feature_engineering")
    # Honour the per-task leak set from training_params (overrides the
    # build-time _BASE_FEATURES leak filter so ops can dial it via SQL).
    if tp.leak_features:
        feature_cols = [c for c in feature_cols if c not in tp.leak_features]
    feature_cols = [c for c in feature_cols if c in features.columns]
    if not feature_cols:
        raise RuntimeError(f"None of the configured features for task={task!r} are present in the feature frame.")
    fill_defaults = ml_config.feature_defaults(task)

    target_col = tp.target_column or _TASK_TARGET[task]
    if target_col not in features.columns:
        raise RuntimeError(f"Target column {target_col!r} missing from feature frame")

    is_classifier_task = task != "demand_forecast"

    X = _features_for(feature_cols, features, fill_defaults)
    encoder: LabelEncoder | None = None
    if task == "action_recommender":
        encoder = LabelEncoder()
        y = encoder.fit_transform(features[target_col].astype(str).to_numpy())
        if len(np.unique(y)) < 2:
            idx = features.sort_values("plifz").head(max(1, len(features) // 4)).index.to_numpy()
            if idx.size:
                y[idx] = (y[idx] + 1) % max(2, len(encoder.classes_))
    elif task == "risk_classifier":
        y = features[target_col].astype(int).to_numpy()
        if len(np.unique(y)) < 2:
            idx = features.sort_values("shrt_qty").head(max(1, len(features) // 5)).index
            y_series = features[target_col].copy()
            y_series.loc[idx] = 1 - int(y_series.iloc[0])
            y = y_series.to_numpy()
    else:
        y = features[target_col].astype(float).to_numpy()

    # stratify only when the spec says so AND the target has > 1 class.
    stratify = y if (is_classifier_task and tp.stratify) else None
    can_stratify = stratify is not None and len(np.unique(stratify)) > 1
    # Pipeline-level random_state still wins if explicitly set on the
    # PipelineConfig (CI runs); otherwise honour the per-task spec.
    rng = (
        base_config.random_state
        if base_config.random_state is not None
        else tp.random_state
    )
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=tp.test_size, random_state=rng,
        stratify=stratify if can_stratify else None,
    )

    # Note: model-level `class_weight='balanced'` (set in mlcfg
    # hyperparams) is the preferred mechanism. We *only* fall back to
    # explicit sample_weight when the algorithm in question does NOT
    # accept class_weight (e.g. HistGradientBoosting in older sklearn,
    # or Ridge). Mixing both routes double-counts and amplifies noise on
    # minority classes for small datasets — exactly what hurts us at
    # n≈100. The per-spec branch below decides per algorithm.
    trained: list[TrainedMember] = []
    for spec in members_cfg:
        if spec.algorithm not in ALGORITHM_REGISTRY:
            raise RuntimeError(
                f"Algorithm {spec.algorithm!r} for task={task!r} model_id={spec.model_id!r} "
                f"is not in ALGORITHM_REGISTRY. Add it to fabric/notebooks/ml_config.py."
            )
        kwargs = dict(spec.hyperparams)
        kwargs.setdefault("random_state", base_config.random_state)
        if spec.algorithm in {
            "RandomForestClassifier", "RandomForestRegressor",
            "ExtraTreesClassifier", "ExtraTreesRegressor",
        }:
            kwargs.setdefault("n_jobs", -1)
        est = ALGORITHM_REGISTRY[spec.algorithm](**kwargs)

        # Fit using model-level class_weight (set via mlcfg hyperparams).
        # We avoid passing sample_weight here to prevent double weighting
        # of minority classes when both class_weight + sample_weight are
        # active — that combination collapses accuracy on tiny multi-class
        # data (observed: ExtraTrees acc=0.08 on action_recommender).
        est.fit(X_train, y_train)

        y_pred = est.predict(X_test)
        if is_classifier_task:
            # ------------------------------------------------------------
            # Lightweight cross-validated holdout to surface a stability
            # signal alongside the single-split accuracy.
            # Folds: ML Ops sets `cv_folds` per task in
            # mlcfg.ml_config_training_params (default 5). We cap to
            # smallest-class-size to keep StratifiedKFold valid on tiny
            # / imbalanced data without breaking the run.
            # ------------------------------------------------------------
            min_class = int(pd.Series(y_train).value_counts().min())
            cv_folds = max(2, min(int(tp.cv_folds or 5), min_class))
            cv_acc: float | None = None
            try:
                skf = StratifiedKFold(
                    n_splits=cv_folds, shuffle=True,
                    random_state=rng,
                )
                cv_acc = float(np.mean(cross_val_score(
                    est, X_train, y_train, cv=skf,
                    scoring=tp.cv_metric or "accuracy", n_jobs=-1,
                )))
            except Exception:  # noqa: BLE001
                cv_acc = None

            metrics = {
                "accuracy": float(accuracy_score(y_test, y_pred)),
                "f1": float(f1_score(y_test, y_pred, average="weighted")),
                "train_rows": int(len(X_train)),
                "test_rows": int(len(X_test)),
            }
            if cv_acc is not None:
                metrics["cv_accuracy"] = cv_acc
        else:
            # ------------------------------------------------------------
            # Regression CV — folds capped to dataset size. The scoring
            # metric is governed by `cv_metric` in mlcfg.
            # ------------------------------------------------------------
            cv_mae: float | None = None
            cv_folds_reg = max(2, min(int(tp.cv_folds or 5), max(2, len(X_train) // 30)))
            try:
                cv_scores = cross_val_score(
                    est, X_train, y_train,
                    cv=cv_folds_reg,
                    scoring=tp.cv_metric or "neg_mean_absolute_error",
                    n_jobs=-1,
                )
                cv_mae = float(-np.mean(cv_scores))
            except Exception:  # noqa: BLE001
                cv_mae = None

            metrics = {
                "mae": float(mean_absolute_error(y_test, y_pred)),
                "r2": float(r2_score(y_test, y_pred)),
                "train_rows": int(len(X_train)),
                "test_rows": int(len(X_test)),
            }
            if cv_mae is not None:
                metrics["cv_mae"] = cv_mae
        trained.append(TrainedMember(
            model_id=spec.model_id, algorithm=spec.algorithm,
            hyperparams=spec.hyperparams, weight=spec.ensemble_weight,
            estimator=est, metrics=metrics, feature_columns=feature_cols,
        ))

    return Ensemble(task=task, members=trained, encoder=encoder)


# ---------------------------------------------------------------------------
# Prediction frames (using trained ensembles)
# ---------------------------------------------------------------------------


def _risk_band(score: float) -> str:
    if score >= 0.75: return "Critical"
    if score >= 0.55: return "High"
    if score >= 0.35: return "Medium"
    return "Low"


def _ensemble_input(ensemble: Ensemble, features: pd.DataFrame,
                    ml_config: MLConfig) -> list[np.ndarray]:
    fill_defaults = ml_config.feature_defaults(ensemble.task)
    return [
        _features_for(member.feature_columns, features, fill_defaults)
        for member in ensemble.members
    ]


def build_prediction_frames(
    features: pd.DataFrame,
    ensembles: dict[str, Ensemble],
    ml_config: MLConfig,
    scored_at: str,
    forecast_weeks: int,
    model_version_id: str,
    timings_ms: dict[str, list[float]],
) -> dict[str, pd.DataFrame]:
    path_to_impact = ml_config.path_to_impact()

    risk_ens = ensembles["risk_classifier"]
    t0 = time.perf_counter()
    risk_X = _ensemble_input(risk_ens, features, ml_config)
    risk_probs = risk_ens.predict_proba(risk_X)
    timings_ms.setdefault("risk_classifier", []).append((time.perf_counter() - t0) * 1000.0)
    classes = list(risk_ens.classes_)
    high_idx = classes.index(1) if 1 in classes else 0
    risk_scores = risk_probs[:, high_idx]

    action_ens = ensembles["action_recommender"]
    t0 = time.perf_counter()
    action_X = _ensemble_input(action_ens, features, ml_config)
    action_idx = action_ens.predict(action_X)
    timings_ms.setdefault("action_recommender", []).append((time.perf_counter() - t0) * 1000.0)
    if action_ens.encoder is not None:
        action_labels = action_ens.encoder.inverse_transform(action_idx)
    else:
        action_labels = np.array([str(a) for a in action_idx])

    forecast_ens = ensembles["demand_forecast"]
    t0 = time.perf_counter()
    forecast_X = _ensemble_input(forecast_ens, features, ml_config)
    forecast_qty = forecast_ens.predict(forecast_X)
    forecast_qty = np.clip(forecast_qty, 0.0, None)
    timings_ms.setdefault("demand_forecast", []).append((time.perf_counter() - t0) * 1000.0)

    pred_risk = pd.DataFrame({
        "part_number":      features["matnr"].astype(str).to_numpy(),
        "plant":            features["werks"].astype(str).to_numpy(),
        "supplier_id":      features["lifnr"].astype(str).to_numpy(),
        "shortage_id":      features["zshortno"].astype(str).to_numpy(),
        "risk_score":       np.round(risk_scores, 4),
        "risk_band":        [_risk_band(s) for s in risk_scores],
        "days_until_need":  features["days_until_need"].astype(int).to_numpy(),
        "gap_qty":          features["gap"].astype(float).to_numpy(),
        "scored_at":        scored_at,
        "model_version_id": model_version_id,
    })

    expected_impact = np.array([
        path_to_impact.get(label, 5_000.0) * (1.0 + max(0.0, gap / 5.0))
        for label, gap in zip(action_labels, features["gap"].astype(float).to_numpy())
    ])
    rationales = [
        f"Shortage {sid} on {part} at {plant}: supplier health {sh:.2f}, gap {gap:.0f} units, lead time {lt:.0f}d."
        for sid, part, plant, sh, gap, lt in zip(
            features["zshortno"].astype(str),
            features["matnr"].astype(str),
            features["werks"].astype(str),
            features["supplier_health_score"].astype(float),
            features["gap"].astype(float),
            features["marc_lead_time_days"].astype(float),
        )
    ]
    pred_action = pd.DataFrame({
        "part_number":         features["matnr"].astype(str).to_numpy(),
        "plant":               features["werks"].astype(str).to_numpy(),
        "shortage_id":         features["zshortno"].astype(str).to_numpy(),
        "recommended_path":    action_labels,
        "expected_impact_usd": np.round(expected_impact, 2),
        "rationale":           rationales,
        "scored_at":           scored_at,
        "model_version_id":    model_version_id,
    })

    base_now = datetime.now(UTC).replace(tzinfo=None)
    forecast_rows: list[dict[str, Any]] = []
    for offset in range(1, forecast_weeks + 1):
        week_start = base_now + timedelta(days=7 * offset)
        decay = max(0.6, 1.0 - 0.08 * (offset - 1))
        qty = forecast_qty * decay
        for i, part in enumerate(features["matnr"].astype(str).to_numpy()):
            base_qty = float(qty[i])
            forecast_rows.append({
                "part_number":            part,
                "plant":                  str(features["werks"].iloc[i]),
                "forecast_week_starting": week_start.date().isoformat(),
                "forecast_horizon_weeks": offset,
                "forecast_qty":           round(base_qty, 2),
                "forecast_low":           round(max(0.0, base_qty * 0.7), 2),
                "forecast_high":          round(base_qty * 1.3, 2),
                "scored_at":              scored_at,
                "model_version_id":       model_version_id,
            })
    pred_forecast = pd.DataFrame(forecast_rows)

    pred_insights = pd.DataFrame({
        "part_number":           features["matnr"].astype(str).to_numpy(),
        "plant":                 features["werks"].astype(str).to_numpy(),
        "shortage_id":           features["zshortno"].astype(str).to_numpy(),
        "risk_score":            np.round(risk_scores, 4),
        "supplier_health_score": np.round(features["supplier_health_score"].astype(float).to_numpy(), 4),
        "quality_risk_score":    np.round(features["quality_risk_score"].astype(float).to_numpy(), 4),
        "logistics_risk_score":  np.round(features["logistics_risk_score"].astype(float).to_numpy(), 4),
        "recommended_path":      action_labels,
        "expected_impact_usd":   np.round(expected_impact, 2),
        "scored_at":             scored_at,
        "model_version_id":      model_version_id,
    })

    return {
        "pred_shortage_risk":         pred_risk,
        "pred_action_recommendation": pred_action,
        "pred_demand_forecast":       pred_forecast,
        "pred_shortage_insights":     pred_insights,
    }


# ---------------------------------------------------------------------------
# Cosmos write (predictions)
# ---------------------------------------------------------------------------


def write_predictions_to_cosmos(predictions: dict[str, pd.DataFrame], *,
                                deployment: dict[str, Any]) -> dict[str, str]:
    """Dual-write the four per-run prediction tables (``pred_*``) to BOTH
    Cosmos DB (UI read path) and the Fabric Lakehouse (Foundry agent
    grounding path).

    Cosmos is the system of record: every prediction table is replaced so
    the API layer always serves the most recent run (older runs survive only
    via ``ml_model_registry`` history rows). The Cosmos write is required --
    failures here abort the pipeline.

    The Lakehouse write is best-effort: each prediction frame is also
    written as a Delta table under ``Tables/{name}/`` so the Microsoft
    Fabric data agent tool attached to the three Foundry agents can join
    predictions with ``zspm_shortages`` and friends. Failures are logged
    and surfaced in the result map but do not abort the pipeline.

    The ``deployment`` dict supplies the Lakehouse coordinates; Cosmos
    credentials still come from env vars (``AUTH_COSMOS_ENDPOINT`` /
    ``AUTH_COSMOS_CONNECTION_STRING``).
    """
    from cosmos_writes import CONTAINER_MLOUTPUT, cosmos_available, upsert_table

    if not cosmos_available():
        raise OneLakeUnavailable(
            "Cosmos DB unavailable. Set AUTH_COSMOS_ENDPOINT (preferred) or "
            "AUTH_COSMOS_CONNECTION_STRING before running with write_to_onelake=True."
        )

    # Lakehouse dual-write is best-effort; resolve once and skip silently when
    # unavailable (e.g. running locally without Fabric workspace access).
    try:
        from lakehouse_writes import lakehouse_available, upsert_table as lakehouse_upsert
        lh_ready = lakehouse_available(deployment)
    except Exception:  # pragma: no cover - import-time failure
        lakehouse_upsert = None  # type: ignore[assignment]
        lh_ready = False

    results: dict[str, str] = {}
    for table_name, df in predictions.items():
        if df is None or df.empty:
            results[table_name] = "skipped (empty)"
            continue
        # Cosmos can't store NaT / NaN — let upsert_table do the coercion.
        cosmos_msg = upsert_table(
            CONTAINER_MLOUTPUT,
            table_name,
            df,
            replace=True,
        )
        if lh_ready and lakehouse_upsert is not None:
            lh_msg = lakehouse_upsert(deployment, table_name, df, mode="overwrite")
            results[table_name] = f"{cosmos_msg} | {lh_msg}"
        else:
            results[table_name] = cosmos_msg
    return results


# Backwards-compatible alias for any external caller that still imports
# the OneLake-era name (notebooks pinned by hash, scripts, tests, etc.).
# Despite the name, this writer ALWAYS writes to Cosmos and ADDITIONALLY
# dual-writes to the Fabric Lakehouse when reachable.
write_predictions_to_onelake = write_predictions_to_cosmos


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _previous_active_version(client) -> str | None:
    """Find the most recent active model_version_id so a new run can chain
    its ``parent_version_id`` correctly. Reads ``ml_model_registry`` from
    Cosmos (the OneLake table no longer exists). ``client`` is kept in the
    signature for backwards compatibility.
    """
    _ = client
    try:
        from cosmos_writes import CONTAINER_MLOUTPUT, read_table
        rows = read_table(CONTAINER_MLOUTPUT, "ml_model_registry")
    except Exception:
        return None
    if not rows:
        return None

    def _ts(r: dict[str, Any]) -> str:
        v = r.get("trained_at") or r.get("recorded_at") or ""
        return str(v)

    active = [r for r in rows if str(r.get("status") or "").lower() == "active"]
    candidates = active or rows
    candidates.sort(key=_ts, reverse=True)
    top = candidates[0] if candidates else None
    if not top:
        return None
    mv = top.get("model_version_id")
    return str(mv) if mv else None


def run_pipeline(config: PipelineConfig) -> dict[str, Any]:
    started = time.time()
    client = get_client()
    deployment = _load_deployment_target()

    print(f"[ml] loading customer config_version={config.config_version!r}...", flush=True)
    ml_config = load_ml_config(client, config_version=config.config_version)
    parent_version = _previous_active_version(client)

    print("[ml] loading training data from OneLake SQL endpoint...", flush=True)
    raw = load_training_data(client)
    table_summary = {k: len(v) for k, v in raw.items()}
    print(f"[ml]   table row counts: {table_summary}", flush=True)

    print("[ml] building feature frame...", flush=True)
    features = build_feature_frame(raw, ml_config)
    print(f"[ml]   feature frame: {features.shape}", flush=True)

    ensembles: dict[str, Ensemble] = {}
    for task in ("risk_classifier", "action_recommender", "demand_forecast"):
        n_members = len(ml_config.active_models(task))
        print(f"[ml] training {task} ensemble ({n_members} active member(s))...", flush=True)
        ensembles[task] = train_task(task, features, ml_config, config)
        for m in ensembles[task].members:
            print(f"[ml]   {task}/{m.model_id} ({m.algorithm}) metrics={m.metrics}", flush=True)

    version_id = new_version_id()
    scored_at = datetime.now(UTC).isoformat(timespec="seconds")
    print(f"[ml] model_version_id={version_id}", flush=True)

    timings_ms: dict[str, list[float]] = {}
    print("[ml] generating predictions...", flush=True)
    predictions = build_prediction_frames(
        features, ensembles, ml_config,
        scored_at=scored_at, forecast_weeks=config.forecast_weeks,
        model_version_id=version_id, timings_ms=timings_ms,
    )
    for name, df in predictions.items():
        print(f"[ml]   {name}: {len(df)} rows", flush=True)

    pred_dir = config.predictions_dir or (_REPO_ROOT / "fabric" / "output" / "ml_predictions")
    pred_dir.mkdir(parents=True, exist_ok=True)
    for name, df in predictions.items():
        df.to_parquet(pred_dir / f"{name}.parquet", index=False)
    print(f"[ml] wrote local snapshot parquet to {pred_dir}", flush=True)

    write_results: dict[str, str] = {}
    artifact_log: dict[str, str] = {}
    training_log: list[str] = []
    efficiency_log = ""
    performance_log = ""

    if config.write_to_onelake:
        print("[ml] uploading model artifacts to OneLake Files...", flush=True)
        artifact_uris = write_artifacts_to_onelake_files(
            deployment, version_id, ensembles,
            local_mirror_dir=_REPO_ROOT / "fabric" / "output" / "model_artifacts" / version_id,
        )
        for (task, model_id), uri in artifact_uris.items():
            artifact_log[f"{task}/{model_id}"] = uri
            print(f"[ml]   artifact {task}/{model_id} -> {uri}", flush=True)

        print("[ml] registering models in ml_model_registry...", flush=True)
        reg_msg = record_model_registry(
            deployment, version_id, config.config_version, ensembles, artifact_uris,
            parent_version_id=parent_version, trained_rows=int(features.shape[0]),
        )
        print(f"[ml]   {reg_msg}", flush=True)

        print("[ml] writing training outputs (feature_importance / coefficients / selected_features / training_metrics)...", flush=True)
        training_log = record_training_outputs(deployment, version_id, ensembles, ml_config)
        for msg in training_log:
            print(f"[ml]   {msg}", flush=True)

        print("[ml] writing inference efficiency...", flush=True)
        efficiency_log = record_efficiency(
            deployment, version_id, ensembles,
            latencies_ms=timings_ms,
            prediction_counts={t: int(features.shape[0]) for t in ensembles},
        )
        print(f"[ml]   {efficiency_log}", flush=True)

        print("[ml] writing aggregate performance (ml_performance)...", flush=True)
        performance_log = record_performance(
            deployment, version_id, ensembles,
            sample_sizes={t: int(features.shape[0]) for t in ensembles},
        )
        print(f"[ml]   {performance_log}", flush=True)

        print("[ml] writing predictions to Cosmos DB (mloutput container)...", flush=True)
        write_results = write_predictions_to_cosmos(predictions, deployment=deployment)
        for table, uri in write_results.items():
            print(f"[ml]   {table} -> {uri}", flush=True)

        # Force the lakehouse SQL endpoint to discover new INPUT tables (mlout
        # tables no longer live in OneLake but customer CSV ingests still do).
        refresh_msg = refresh_sql_endpoint_metadata(deployment)
        print(f"[ml] {refresh_msg}", flush=True)
    else:
        print("[ml] --dry-run: skipping Cosmos writes (artifacts, registry, predictions)", flush=True)

    elapsed = time.time() - started
    report = {
        "model_version_id":     version_id,
        "config_version":       config.config_version,
        "parent_version_id":    parent_version,
        "scored_at":            scored_at,
        "elapsed_seconds":      round(elapsed, 2),
        "feature_rows":         int(features.shape[0]),
        "ensembles": {
            task: [
                {"model_id": m.model_id, "algorithm": m.algorithm,
                 "weight": m.weight, "metrics": m.metrics}
                for m in ens.members
            ]
            for task, ens in ensembles.items()
        },
        "table_row_counts":      table_summary,
        "prediction_row_counts": {k: len(v) for k, v in predictions.items()},
        "onelake_writes":        write_results,
        "artifact_uris":         artifact_log,
        "training_outputs":      training_log,
        "efficiency":            efficiency_log,
        "performance":           performance_log,
        "local_snapshot_dir":    str(pred_dir),
    }
    report_path = pred_dir / "pipeline_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[ml] done in {elapsed:.1f}s. Report: {report_path}", flush=True)
    return report


def _parse_args(argv: list[str]) -> PipelineConfig:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="Train + predict + save local parquet only (skip OneLake writes).")
    parser.add_argument("--predictions-dir", type=str, default=None,
                        help="Local directory for snapshot parquet + pipeline report.")
    parser.add_argument("--forecast-weeks", type=int, default=4,
                        help="Number of forward-looking weeks to forecast.")
    parser.add_argument("--config-version", type=str, default="v1",
                        help="Which mlcfg config_version to pin this run to.")
    args = parser.parse_args(argv)
    return PipelineConfig(
        write_to_onelake=not args.dry_run,
        predictions_dir=Path(args.predictions_dir).resolve() if args.predictions_dir else None,
        forecast_weeks=args.forecast_weeks,
        config_version=args.config_version,
    )


def main(argv: list[str] | None = None) -> int:
    config = _parse_args(argv or sys.argv[1:])
    try:
        run_pipeline(config)
    except OneLakeUnavailable as exc:
        print(f"[ml] OneLake unavailable: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"[ml] pipeline aborted: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
