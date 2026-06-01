"""MLOps redesign runner.

Walks a ``JobRecord`` through the design phases. Reads the current
configuration from OneLake, derives the next ``config_version`` from
heuristics over the model registry + recent performance, and stages the
new row sets into ``api/data/ml-config-pending.json`` so the 01-03
design notebooks under ``fabric/notebooks/`` commit them
back into the Cosmos ``mlconfig`` container on their next scheduled run.

Design vs. execution split:
    * This module is **design**: it picks model algorithms, feature flags,
      and stages them as ``config_version = v<N+1>``.
    * The **prediction-only** notebooks (04_ml_prediction_risk_classifier,
      05_ml_prediction_action_recommender, 06_ml_prediction_demand_forecast
      under ``fabric/notebooks/``) load the current active model_version_id
      from the registry and only score into ``pred_*`` tables -- no
      training. They run on a frequent schedule (06 MUST run last because
      it rebuilds ``ml.pred_shortage_insights`` by joining the other two
      ``pred_*`` tables).
    * The **design notebooks** (01_ml_design_risk_classifier,
      02_ml_design_action_recommender, 03_ml_design_demand_forecast under
      ``fabric/notebooks/``) run when this redesign job stages a new
      config_version (or on demand via the MLOps UI) and produce the new
      model_version_id artifacts.

We deliberately avoid running any ML training in the API container; the
container should not pin Spark / SynapseML / MLflow. The MLOps backend's
job is to make decisions about *which* algorithms/features to try and
produce that recipe as configuration rows. The actual fit happens inside
Fabric on a Spark pool (`pyspark.ml` + SynapseML `LightGBMClassifier` /
`LightGBMRegressor`, CrossValidator-tuned).
"""

from __future__ import annotations

import json
import statistics
from datetime import UTC, datetime
from typing import Any

import ml_config_store
import mlops_store
import onelake_queries
from mlops_store import (
    JobRecord,
    _save_job,
    _next_version_string,
    fail_phase,
    finish_phase,
    start_phase,
)
from onelake_sql import OneLakeUnavailable, get_client


# Algorithm catalogue per task. Each design notebook under
# ``fabric/notebooks/`` (01_ml_design_risk_classifier,
# 02_ml_design_action_recommender, 03_ml_design_demand_forecast)
# trains a single SynapseML LightGBM model for its task at distributed
# Spark scale (30M+ shortage rows), CrossValidator-tuned over a
# ParamGridBuilder grid. The alternatives listed here are PySpark MLlib /
# SynapseML learners ranked by historical performance; the redesign loop
# picks the top one as the primary and stages the rest as `is_active=False`
# benchmark candidates the design notebooks can promote if CV proves them
# better.
#
# Keep this catalogue in sync with the algorithm strings written into
# ``ml_model_registry`` by the design notebooks
# (e.g. ``LightGBMClassifier(Spark)``, ``LightGBMRegressor(Spark)``).
ALGORITHM_CATALOGUE: dict[str, list[str]] = {
    "risk_classifier": [
        "LightGBMClassifier(Spark)",
        "GBTClassifier(SparkML)",
        "RandomForestClassifier(SparkML)",
        "LogisticRegression(SparkML)",
    ],
    "action_recommender": [
        "LightGBMClassifier(Spark,multiclass)",
        "RandomForestClassifier(SparkML,multiclass)",
        "LogisticRegression(SparkML,multinomial)",
    ],
    "demand_forecast": [
        "LightGBMRegressor(Spark)",
        "GBTRegressor(SparkML)",
        "RandomForestRegressor(SparkML)",
        "LinearRegression(SparkML)",
    ],
}

# Hyperparameter defaults per algorithm — used as a seed when no prior row
# exists. Real tuning happens inside the design notebook on Fabric via
# ``CrossValidator`` + ``ParamGridBuilder``. Parameter names match the
# Spark / SynapseML estimator APIs.
DEFAULT_HYPERPARAMS: dict[str, dict[str, Any]] = {
    "LightGBMClassifier(Spark)": {
        "numLeaves": 63, "maxDepth": -1, "learningRate": 0.05,
        "numIterations": 400, "featureFraction": 0.9, "baggingFraction": 0.9,
        "baggingFreq": 5, "objective": "binary", "isUnbalance": True,
    },
    "LightGBMClassifier(Spark,multiclass)": {
        "numLeaves": 63, "maxDepth": -1, "learningRate": 0.05,
        "numIterations": 400, "featureFraction": 0.9, "baggingFraction": 0.9,
        "baggingFreq": 5, "objective": "multiclass",
    },
    "LightGBMRegressor(Spark)": {
        "numLeaves": 63, "maxDepth": -1, "learningRate": 0.05,
        "numIterations": 400, "featureFraction": 0.9, "baggingFraction": 0.9,
        "baggingFreq": 5, "objective": "regression",
    },
    "GBTClassifier(SparkML)":     {"maxIter": 100, "maxDepth": 6, "stepSize": 0.1},
    "GBTRegressor(SparkML)":      {"maxIter": 100, "maxDepth": 6, "stepSize": 0.1},
    "RandomForestClassifier(SparkML)":           {"numTrees": 200, "maxDepth": 12, "featureSubsetStrategy": "sqrt"},
    "RandomForestClassifier(SparkML,multiclass)":{"numTrees": 200, "maxDepth": 12, "featureSubsetStrategy": "sqrt"},
    "RandomForestRegressor(SparkML)":            {"numTrees": 250, "maxDepth": 14, "featureSubsetStrategy": "onethird"},
    "LogisticRegression(SparkML)":             {"regParam": 0.01, "elasticNetParam": 0.0, "maxIter": 200},
    "LogisticRegression(SparkML,multinomial)": {"regParam": 0.01, "elasticNetParam": 0.0, "maxIter": 200, "family": "multinomial"},
    "LinearRegression(SparkML)":               {"regParam": 0.1,  "elasticNetParam": 0.0, "maxIter": 200},
}

# Drift thresholds: when ``primary_metric`` falls below ``min_value`` (or
# above ``max_value`` for lower-is-better metrics) we flag drift.
DRIFT_THRESHOLDS: dict[str, dict[str, float]] = {
    "risk_classifier":    {"metric": "f1",       "min_value": 0.55, "warn_below": 0.65},
    "action_recommender": {"metric": "accuracy", "min_value": 0.45, "warn_below": 0.60},
    "demand_forecast":    {"metric": "mae",      "max_value": 1.50, "warn_above": 1.20},
}


# ---------------------------------------------------------------------------
# Drift detection (used by the /mlops/drift-status endpoint and the runner)
# ---------------------------------------------------------------------------


def evaluate_drift() -> dict[str, Any]:
    """Compare the active model's latest performance against drift thresholds.

    Returns a structure the UI banner can render directly:

    .. code-block:: json

        {
          "checkedAt": "...",
          "driftDetected": true,
          "warningOnly": false,
          "tasks": [
            { "task": "risk_classifier", "metric": "f1", "value": 0.42,
              "threshold": 0.55, "status": "drift", "lowerIsBetter": false },
            ...
          ],
          "activeModelVersionId": "20260521T...",
          "lastRedesignJobId": "mlops-..."
        }
    """
    out: dict[str, Any] = {
        "checkedAt": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "driftDetected": False,
        "warningOnly": False,
        "tasks": [],
        "activeModelVersionId": None,
        "lastRedesignJobId": None,
        "error": None,
    }
    latest = mlops_store.load_latest()
    if latest is not None:
        out["lastRedesignJobId"] = latest.job_id
    try:
        perf_rows = onelake_queries.get_ml_performance_v2()
    except OneLakeUnavailable as exc:
        out["error"] = f"OneLake unavailable: {exc}"
        return out
    if not perf_rows:
        return out
    for row in perf_rows:
        task = str(row.get("task") or "")
        thresh = DRIFT_THRESHOLDS.get(task)
        primary = row.get("primaryMetric") or {}
        metric_name = str(primary.get("name") or "").lower()
        value = float(primary.get("value") or 0)
        lower_is_better = bool(primary.get("lowerIsBetter"))
        if not thresh or metric_name != str(thresh.get("metric") or "").lower():
            continue
        status = "ok"
        if lower_is_better:
            limit = float(thresh.get("max_value") or 0)
            warn = float(thresh.get("warn_above") or limit)
            if value > limit:
                status = "drift"
                out["driftDetected"] = True
            elif value > warn:
                status = "warn"
            threshold_value = limit
        else:
            limit = float(thresh.get("min_value") or 0)
            warn = float(thresh.get("warn_below") or limit)
            if value < limit:
                status = "drift"
                out["driftDetected"] = True
            elif value < warn:
                status = "warn"
            threshold_value = limit
        out["tasks"].append({
            "task": task,
            "metric": metric_name,
            "value": round(value, 4),
            "threshold": round(threshold_value, 4),
            "status": status,
            "lowerIsBetter": lower_is_better,
        })
    out["warningOnly"] = (
        not out["driftDetected"]
        and any(t["status"] == "warn" for t in out["tasks"])
    )
    return out


# ---------------------------------------------------------------------------
# Helpers used during job execution
# ---------------------------------------------------------------------------


def _pick_models_for_task(task: str, registry_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Choose model rows for ``task`` based on registry history.

    The Fabric design notebook trains a single SynapseML LightGBM model
    per task. We stage that LightGBM row as the primary
    (``ensemble_weight=1.0``, ``is_active=True``) and the remaining
    catalogue entries as inactive Spark MLlib benchmark candidates
    (``ensemble_weight=0.0``, ``is_active=False``) — admins can flip one
    active in `/admin/ml-config` and the design notebook will train it as
    the new primary on the next redesign.
    """
    catalogue = ALGORITHM_CATALOGUE.get(task) or []
    # Rank algorithms in the catalogue by best historical metrics_json score.
    scored: list[tuple[str, float]] = []
    for algo in catalogue:
        best = -1.0
        for r in registry_rows:
            if str(r.get("task")) != task or str(r.get("algorithm")) != algo:
                continue
            try:
                metrics = json.loads(r.get("metricsJson") or "{}")
            except (TypeError, ValueError):
                metrics = {}
            score = float(
                metrics.get("f1")
                or metrics.get("accuracy")
                or metrics.get("r2")
                or metrics.get("test_auc")
                or metrics.get("test_f1")
                or 0.0
            )
            best = max(best, score)
        scored.append((algo, best))
    scored.sort(key=lambda x: (x[1] >= 0, x[1]), reverse=True)
    ordered = [s[0] for s in scored] or list(catalogue)
    rows: list[dict[str, Any]] = []
    today = datetime.now(UTC).date().isoformat()
    for idx, algo in enumerate(ordered):
        is_primary = idx == 0
        rows.append({
            "task": task,
            "model_id": "lgbm_spark" if algo.startswith("LightGBM") and is_primary
                          else f"{task}_candidate_{idx}",
            "algorithm": algo,
            "hyperparams_json": json.dumps(DEFAULT_HYPERPARAMS.get(algo, {})),
            "ensemble_weight": 1.0 if is_primary else 0.0,
            "is_active": is_primary,
            "notes": (
                f"Auto-staged by MLOps redesign ({today}) - "
                + ("primary (trained by Fabric design notebook)" if is_primary
                   else "Spark MLlib benchmark candidate; flip is_active=True to promote")
            ),
        })
    return rows


def _stamp(rows: list[dict[str, Any]], config_version: str, user: str) -> list[dict[str, Any]]:
    stamped: list[dict[str, Any]] = []
    now = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    for r in rows:
        item = dict(r)
        item.setdefault("config_version", config_version)
        item.setdefault("created_at", now)
        item.setdefault("updated_by", user)
        stamped.append(item)
    return stamped


# ---------------------------------------------------------------------------
# Phases
# ---------------------------------------------------------------------------


def _phase_snapshot(job: JobRecord) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    start_phase(job, "snapshot_config")
    client = get_client()
    try:
        models = onelake_queries.get_ml_config_model_selection()
        features = onelake_queries.get_ml_config_feature_engineering()
        actions = onelake_queries.get_ml_config_action_paths()
    except OneLakeUnavailable as exc:
        fail_phase(job, "snapshot_config", f"OneLake unavailable: {exc}")
        raise
    current_version = ""
    for r in models:
        cv = str(r.get("configVersion") or "")
        if cv and cv > current_version:
            current_version = cv
    job.parent_config_version = current_version or "v1"
    # Snapshot last active model version too, so the runner can record a
    # parent_version_id for traceability.
    try:
        registry = onelake_queries.get_model_registry(limit=10)
        for r in registry:
            if str(r.get("status") or "").lower() == "active":
                job.parent_model_version_id = str(r.get("modelVersionId") or "") or None
                break
    except OneLakeUnavailable:
        pass
    finish_phase(
        job, "snapshot_config",
        detail=(
            f"current config_version={job.parent_config_version!r}, "
            f"models={len(models)}, features={len(features)}, action_paths={len(actions)}"
        ),
    )
    return current_version, models, features, actions


def _phase_feature_scan(job: JobRecord, features_committed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    start_phase(job, "feature_scan")
    # The simple heuristic: keep every existing feature, but explicitly mark
    # the leak set inactive. In future iterations this can pull live
    # feature-importance data and prune low-signal features.
    leak_columns = {"shrt_qty", "open_qty", "shortage_flag"}
    rows: list[dict[str, Any]] = []
    for f in features_committed:
        name = str(f.get("featureName") or "")
        rows.append({
            "task": str(f.get("task") or ""),
            "feature_name": name,
            "source_table": str(f.get("sourceTable") or ""),
            "transform_expr": str(f.get("transformExpr") or ""),
            "include_in_model": bool(f.get("includeInModel")) and name not in leak_columns,
            "fill_default": float(f.get("fillDefault") or 0.0),
            "is_active": bool(f.get("isActive")) and name not in leak_columns,
        })
    finish_phase(job, "feature_scan", detail=f"reviewed {len(rows)} features, leak set pruned")
    return rows


def _phase_model_selection(job: JobRecord) -> list[dict[str, Any]]:
    start_phase(job, "model_selection")
    try:
        registry = onelake_queries.get_model_registry(limit=200)
    except OneLakeUnavailable:
        registry = []
    rows: list[dict[str, Any]] = []
    for task in ALGORITHM_CATALOGUE:
        rows.extend(_pick_models_for_task(task, registry))
    finish_phase(
        job, "model_selection",
        detail=f"staged {len(rows)} model rows across {len(ALGORITHM_CATALOGUE)} tasks",
    )
    return rows


def _phase_ensemble_assembly(job: JobRecord, model_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    start_phase(job, "ensemble_assembly")
    # The Spark design notebook trains a single LightGBM model per task
    # (single-active invariant). Enforce that: exactly one row per task
    # has ensemble_weight=1.0 / is_active=True; everything else is
    # ensemble_weight=0.0 / is_active=False (benchmark candidate).
    by_task: dict[str, list[dict[str, Any]]] = {}
    for r in model_rows:
        by_task.setdefault(r["task"], []).append(r)
    for task, rows in by_task.items():
        primary_idx = 0
        for i, r in enumerate(rows):
            if bool(r.get("is_active")) and float(r.get("ensemble_weight") or 0) > 0:
                primary_idx = i
                break
        for i, r in enumerate(rows):
            if i == primary_idx:
                r["ensemble_weight"] = 1.0
                r["is_active"] = True
            else:
                r["ensemble_weight"] = 0.0
                r["is_active"] = False
    finish_phase(
        job, "ensemble_assembly",
        detail=(
            f"enforced single-active invariant across {len(by_task)} task(s) "
            "(Spark LightGBM primary + inactive benchmark candidates)"
        ),
    )
    return model_rows


def _phase_stage_new_version(
    job: JobRecord,
    model_rows: list[dict[str, Any]],
    feature_rows: list[dict[str, Any]],
    action_rows: list[dict[str, Any]],
) -> str:
    start_phase(job, "stage_new_version")
    new_version = _next_version_string(job.parent_config_version)
    job.new_config_version = new_version
    user = job.triggered_by or "mlops"
    ml_config_store.set_pending_kind(
        "model_selection",
        _stamp(model_rows, new_version, user),
        user_email=user,
    )
    ml_config_store.set_pending_kind(
        "feature_engineering",
        _stamp(feature_rows, new_version, user),
        user_email=user,
    )
    ml_config_store.set_pending_kind(
        "action_paths",
        _stamp(action_rows, new_version, user),
        user_email=user,
    )
    finish_phase(
        job, "stage_new_version",
        detail=(
            f"staged config_version={new_version!r} into "
            f"ml-config-pending.json (model={len(model_rows)}, "
            f"features={len(feature_rows)}, actions={len(action_rows)})"
        ),
    )
    return new_version


def _phase_stage_active_pointer(job: JobRecord) -> None:
    start_phase(job, "stage_active_pointer")
    # We cannot stage a *model_version_id* until the design notebook runs and
    # produces one — so we record the config_version pointer in the job
    # record and leave the actual ``activate_model`` slot for the notebook to
    # flip once it knows the new ID.
    pointer = job.new_config_version or ""
    job.new_model_version_pointer = pointer
    finish_phase(
        job, "stage_active_pointer",
        detail=(
            f"new config_version={pointer!r} ready for the 01-03 design notebooks; "
            "active model_version_id will be set after the design notebooks run"
        ),
    )


def _phase_done(job: JobRecord) -> None:
    start_phase(job, "done")
    # Materialise a tidy summary the UI's final progress card reads.
    job.summary = {
        "parentConfigVersion": job.parent_config_version,
        "newConfigVersion": job.new_config_version,
        "parentModelVersionId": job.parent_model_version_id,
        "nextStep": (
            "Run the 01-03 design notebooks under fabric/notebooks/ "
            "(triggers training + writes new model_version_id)."
        ),
    }
    finish_phase(job, "done", detail="redesign staged successfully")


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------


def execute(job: JobRecord) -> None:
    """Top-level runner invoked by ``mlops_store.run_job``."""
    # Snapshot drift signal so the job record shows what triggered the run.
    job.drift_snapshot = evaluate_drift()
    _save_job(job)

    _current_version, _models, features, actions = _phase_snapshot(job)
    feature_rows = _phase_feature_scan(job, features)
    # Carry forward existing action paths as-is — the redesign loop does
    # not currently re-derive USD impact estimates.
    action_rows = [
        {
            "severity": str(a.get("severity") or "").lower(),
            "path_code": str(a.get("pathCode") or ""),
            "path_label": str(a.get("pathLabel") or ""),
            "expected_impact_usd": float(a.get("expectedImpactUsd") or 0.0),
            "is_active": bool(a.get("isActive")),
        }
        for a in actions
    ]
    model_rows = _phase_model_selection(job)
    model_rows = _phase_ensemble_assembly(job, model_rows)
    _phase_stage_new_version(job, model_rows, feature_rows, action_rows)
    _phase_stage_active_pointer(job)
    _phase_done(job)
