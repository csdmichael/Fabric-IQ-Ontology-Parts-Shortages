"""Customer-editable ML configuration + ensembling layer.

All model selection, feature engineering inclusion, and action-path mapping
is driven by rows in three OneLake tables:

  * mlcfg.ml_config_model_selection       (algorithm + hyperparams + ensemble_weight)
  * mlcfg.ml_config_feature_engineering   (per-task feature inclusion + fill defaults)
  * mlcfg.ml_config_action_paths          (severity -> path + expected USD impact)

This module provides:

  * ``load_ml_config(client, config_version)``  -> ``MLConfig`` snapshot
  * ``ALGORITHM_REGISTRY``                       -> whitelisted estimator factories
  * ``Ensemble``                                 -> blended classifier / regressor
  * ``write_artifacts_to_onelake_files(...)``    -> upload joblibs to OneLake Files
  * ``record_model_registry(...)``               -> append rows to mlout.ml_model_registry
  * ``record_training_outputs(...)``             -> append feature_importance,
                                                    coefficient_matrix, selected_features,
                                                    training_metrics rows

Everything in this module is import-safe (no top-level OneLake calls).
"""

from __future__ import annotations

import io
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

import joblib
import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Algorithm registry — every algorithm the customer is allowed to select must
# appear here. Adding a new entry is the only code change needed to expose it
# in the Admin UI.
# ---------------------------------------------------------------------------

from sklearn.ensemble import (
    GradientBoostingClassifier,
    GradientBoostingRegressor,
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
    ExtraTreesClassifier,
    ExtraTreesRegressor,
)
from sklearn.linear_model import LogisticRegression, Ridge


_CLASSIFIERS = {
    "RandomForestClassifier":         RandomForestClassifier,
    "GradientBoostingClassifier":     GradientBoostingClassifier,
    "HistGradientBoostingClassifier": HistGradientBoostingClassifier,
    "ExtraTreesClassifier":           ExtraTreesClassifier,
    "LogisticRegression":             LogisticRegression,
}
_REGRESSORS = {
    "GradientBoostingRegressor":     GradientBoostingRegressor,
    "RandomForestRegressor":         RandomForestRegressor,
    "HistGradientBoostingRegressor": HistGradientBoostingRegressor,
    "ExtraTreesRegressor":           ExtraTreesRegressor,
    "Ridge":                         Ridge,
}
ALGORITHM_REGISTRY: dict[str, type] = {**_CLASSIFIERS, **_REGRESSORS}


def _is_classifier(algorithm: str) -> bool:
    return algorithm in _CLASSIFIERS


# ---------------------------------------------------------------------------
# Config snapshot
# ---------------------------------------------------------------------------


@dataclass
class ModelSpec:
    task: str
    model_id: str
    algorithm: str
    hyperparams: dict[str, Any]
    ensemble_weight: float
    is_active: bool


@dataclass
class FeatureSpec:
    task: str
    feature_name: str
    include_in_model: bool
    fill_default: float
    is_active: bool


@dataclass
class ActionPathSpec:
    severity: str
    path_code: str
    path_label: str
    expected_impact_usd: float
    is_active: bool


@dataclass
class TrainingParamSpec:
    """Per-task training knobs. All ML Ops-tunable via SQL UPDATEs on
    ``dbo.ml_config_training_params`` — no code changes required.

    Falls back to dataclass defaults below when a task row is missing
    (backwards-compat with deployments where the table hasn't been
    seeded yet).
    """
    task: str
    target_column: str = ""
    test_size: float = 0.25
    random_state: int = 42
    stratify: bool = True
    cv_folds: int = 5
    cv_metric: str = "accuracy"
    leak_features: frozenset[str] = field(default_factory=frozenset)
    is_active: bool = True


@dataclass
class MLConfig:
    config_version: str
    models: list[ModelSpec] = field(default_factory=list)
    features: list[FeatureSpec] = field(default_factory=list)
    action_paths: list[ActionPathSpec] = field(default_factory=list)
    training_params: list[TrainingParamSpec] = field(default_factory=list)

    def active_models(self, task: str) -> list[ModelSpec]:
        # Sort by ensemble_weight DESC so the heaviest (primary) member is
        # always at index 0. Downstream Ensemble code reads `classes_` from
        # `members[0]`, so the primary must come first regardless of the
        # mlcfg row order returned by the SQL endpoint. Ties broken by
        # model_id for determinism.
        active = [m for m in self.models if m.task == task and m.is_active]
        return sorted(active, key=lambda m: (-float(m.ensemble_weight or 0.0), m.model_id))

    def active_features(self, task: str) -> list[str]:
        return [
            f.feature_name for f in self.features
            if f.task == task and f.is_active and f.include_in_model
        ]

    def feature_defaults(self, task: str) -> dict[str, float]:
        return {
            f.feature_name: float(f.fill_default or 0.0)
            for f in self.features
            if f.task == task and f.is_active
        }

    def severity_to_path(self) -> dict[str, str]:
        return {a.severity: a.path_label for a in self.action_paths if a.is_active}

    def path_to_impact(self) -> dict[str, float]:
        return {a.path_label: float(a.expected_impact_usd) for a in self.action_paths if a.is_active}

    def training_params_for(self, task: str) -> TrainingParamSpec:
        """Return the active TrainingParamSpec for *task*, or a default
        TrainingParamSpec if no row was seeded. This keeps the pipeline
        running on older deployments while still letting ML Ops override
        every knob via the live config table."""
        for tp in self.training_params:
            if tp.task == task and tp.is_active:
                return tp
        return TrainingParamSpec(task=task)


# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------


def _query_safe(client, sql: str) -> list[dict[str, Any]]:
    try:
        return client.query(sql, ttl=0) or []
    except Exception:
        # Caller decides whether missing tables are fatal.
        raise


def load_ml_config(client, config_version: str = "v1") -> MLConfig:
    """Load the customer's active configuration snapshot from OneLake.

    Raises if any of the three mlcfg tables are unreachable — the pipeline
    refuses to run on stale hardcoded defaults.
    """
    cv = config_version.replace("'", "''")

    models_raw = _query_safe(
        client,
        f"SELECT task, model_id, algorithm, hyperparams_json, ensemble_weight, is_active "
        f"FROM dbo.ml_config_model_selection WHERE config_version = '{cv}'",
    )
    features_raw = _query_safe(
        client,
        f"SELECT task, feature_name, include_in_model, fill_default, is_active "
        f"FROM dbo.ml_config_feature_engineering WHERE config_version = '{cv}'",
    )
    paths_raw = _query_safe(
        client,
        f"SELECT severity, path_code, path_label, expected_impact_usd, is_active "
        f"FROM dbo.ml_config_action_paths WHERE config_version = '{cv}'",
    )

    # Backwards-compat: ml_config_training_params is OPTIONAL. Older
    # deployments may not have seeded it yet — train_task() will fall
    # back to TrainingParamSpec dataclass defaults if the list is empty.
    try:
        params_raw = _query_safe(
            client,
            f"SELECT task, target_column, test_size, random_state, stratify, "
            f"cv_folds, cv_metric, leak_features_csv, is_active "
            f"FROM dbo.ml_config_training_params WHERE config_version = '{cv}'",
        )
    except Exception:
        params_raw = []

    def _b(v: Any) -> bool:
        if isinstance(v, bool):
            return v
        return str(v).strip().lower() in {"1", "true", "t", "yes"}

    def _f(v: Any, default: float = 0.0) -> float:
        try:
            return float(v) if v is not None else default
        except (TypeError, ValueError):
            return default

    models = [
        ModelSpec(
            task=str(r["task"]),
            model_id=str(r["model_id"]),
            algorithm=str(r["algorithm"]),
            hyperparams=json.loads(r.get("hyperparams_json") or "{}"),
            ensemble_weight=_f(r.get("ensemble_weight"), 1.0),
            is_active=_b(r.get("is_active")),
        )
        for r in models_raw
    ]
    features = [
        FeatureSpec(
            task=str(r["task"]),
            feature_name=str(r["feature_name"]),
            include_in_model=_b(r.get("include_in_model")),
            fill_default=_f(r.get("fill_default"), 0.0),
            is_active=_b(r.get("is_active")),
        )
        for r in features_raw
    ]
    action_paths = [
        ActionPathSpec(
            severity=str(r["severity"]).lower(),
            path_code=str(r.get("path_code") or ""),
            path_label=str(r["path_label"]),
            expected_impact_usd=_f(r.get("expected_impact_usd"), 0.0),
            is_active=_b(r.get("is_active")),
        )
        for r in paths_raw
    ]
    training_params = [
        TrainingParamSpec(
            task=str(r["task"]),
            target_column=str(r.get("target_column") or ""),
            test_size=_f(r.get("test_size"), 0.25),
            random_state=int(_f(r.get("random_state"), 42)),
            stratify=_b(r.get("stratify")),
            cv_folds=int(_f(r.get("cv_folds"), 5)),
            cv_metric=str(r.get("cv_metric") or "accuracy"),
            leak_features=frozenset(
                f.strip() for f in str(r.get("leak_features_csv") or "").split(",")
                if f.strip()
            ),
            is_active=_b(r.get("is_active")),
        )
        for r in params_raw
    ]

    if not models or not features or not action_paths:
        raise RuntimeError(
            "ml_config tables are empty for config_version="
            f"{config_version!r}. Run scripts/seed_ml_config_tables.py first."
        )
    return MLConfig(config_version=config_version, models=models, features=features,
                    action_paths=action_paths, training_params=training_params)


# ---------------------------------------------------------------------------
# Ensemble
# ---------------------------------------------------------------------------


@dataclass
class TrainedMember:
    model_id: str
    algorithm: str
    hyperparams: dict[str, Any]
    weight: float
    estimator: Any
    metrics: dict[str, float]
    feature_columns: list[str]


class Ensemble:
    """Holds one or more trained members for a task and blends predictions
    using ensemble_weight (normalised so weights sum to 1)."""

    def __init__(self, task: str, members: list[TrainedMember], encoder: Any = None):
        if not members:
            raise ValueError(f"Ensemble for task={task!r} has no members")
        self.task = task
        self.members = members
        self.encoder = encoder
        total = sum(max(m.weight, 0.0) for m in members) or 1.0
        self._weights = np.array([max(m.weight, 0.0) / total for m in members], dtype=float)

    @property
    def is_classifier(self) -> bool:
        return _is_classifier(self.members[0].algorithm)

    def predict(self, X_per_member: list[np.ndarray]) -> np.ndarray:
        """Inputs are aligned per-member (each member may use a different
        feature subset). Returns:
          * classifier: weighted predict_proba aggregated then argmax
          * regressor:  weighted average of .predict outputs
        """
        if self.is_classifier:
            probs_blend = self.predict_proba(X_per_member)
            return np.argmax(probs_blend, axis=1)
        preds = [m.estimator.predict(X) for m, X in zip(self.members, X_per_member)]
        stacked = np.vstack(preds)
        return (stacked * self._weights[:, None]).sum(axis=0)

    def predict_proba(self, X_per_member: list[np.ndarray]) -> np.ndarray:
        if not self.is_classifier:
            raise RuntimeError(f"Ensemble for task={self.task} is not a classifier")
        probs = [m.estimator.predict_proba(X) for m, X in zip(self.members, X_per_member)]
        # All members trained on the same y so .classes_ alignment should hold.
        stacked = np.stack(probs, axis=0)  # (n_members, n_samples, n_classes)
        return (stacked * self._weights[:, None, None]).sum(axis=0)

    @property
    def classes_(self):
        if not self.is_classifier:
            return None
        return self.members[0].estimator.classes_


# ---------------------------------------------------------------------------
# OneLake Files upload (model artifacts)
# ---------------------------------------------------------------------------


def _artifact_path(workspace_id: str, lakehouse_ref: str, version_id: str,
                   task: str, model_id: str) -> tuple[str, str]:
    """Return (abfss_uri, dfs_relative_path) for a versioned joblib."""
    if len(lakehouse_ref) == 36 and lakehouse_ref.count("-") == 4:
        item = lakehouse_ref
    else:
        item = f"{lakehouse_ref}.Lakehouse"
    rel = f"{item}/Files/ml_artifacts/{version_id}/{task}__{model_id}.joblib"
    abfss = f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/{rel}"
    return abfss, rel


def write_artifacts_to_onelake_files(
    deployment: dict[str, Any],
    version_id: str,
    ensembles: dict[str, Ensemble],
    local_mirror_dir: Path | None = None,
) -> dict[tuple[str, str], str]:
    """Upload trained estimators as joblib blobs to OneLake Files.

    Returns ``{(task, model_id): abfss_uri}`` mapping. Also writes a local
    mirror under ``local_mirror_dir`` (defaults to ``fabric/output/model_artifacts/<version_id>/``)
    for offline inspection.
    """
    from azure.identity import DefaultAzureCredential
    from azure.storage.filedatalake import DataLakeServiceClient

    workspace_id = str(deployment.get("workspaceId", "")).strip()
    items = deployment.get("fabricItems") or {}
    lakehouse_ref = (
        str(items.get("lakehouseId", "")).strip()
        or str(items.get("lakehouse", "")).strip()
        or "lh_part_shortages"
    )
    if not workspace_id:
        raise RuntimeError("workspaceId missing from deployment.target.json")

    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    service = DataLakeServiceClient(
        account_url="https://onelake.dfs.fabric.microsoft.com",
        credential=cred,
    )
    file_system = service.get_file_system_client(workspace_id)

    if local_mirror_dir is None:
        local_mirror_dir = (
            Path(__file__).resolve().parents[1] / "output" / "model_artifacts" / version_id
        )
    local_mirror_dir.mkdir(parents=True, exist_ok=True)

    results: dict[tuple[str, str], str] = {}
    for task, ensemble in ensembles.items():
        for member in ensemble.members:
            buf = io.BytesIO()
            joblib.dump(
                {"estimator": member.estimator, "encoder": ensemble.encoder,
                 "feature_columns": member.feature_columns,
                 "algorithm": member.algorithm,
                 "hyperparams": member.hyperparams},
                buf,
            )
            data = buf.getvalue()

            # Local mirror
            local_path = local_mirror_dir / f"{task}__{member.model_id}.joblib"
            local_path.write_bytes(data)

            # OneLake Files upload
            abfss_uri, rel = _artifact_path(workspace_id, lakehouse_ref, version_id, task, member.model_id)
            # rel starts with "{item}/Files/..." but file_system_client is already scoped to workspace_id,
            # so the path within the filesystem is just rel itself.
            file_client = file_system.get_file_client(rel)
            file_client.upload_data(data, overwrite=True)
            results[(task, member.model_id)] = abfss_uri
    return results


# ---------------------------------------------------------------------------
# Delta-table writers for registry + training outputs
# ---------------------------------------------------------------------------


def _onelake_storage_options() -> dict[str, str]:
    from azure.identity import DefaultAzureCredential
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = cred.get_token("https://storage.azure.com/.default").token
    return {"bearer_token": token, "use_fabric_endpoint": "true"}


def _table_uri(workspace_id: str, lakehouse_ref: str, table: str) -> str:
    if len(lakehouse_ref) == 36 and lakehouse_ref.count("-") == 4:
        item = lakehouse_ref
    else:
        item = f"{lakehouse_ref}.Lakehouse"
    return f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/{item}/Tables/{table}"


def refresh_sql_endpoint_metadata(deployment: dict[str, Any]) -> str:
    """Force the lakehouse SQL analytics endpoint to discover newly-written
    Delta tables. Fabric otherwise can take many minutes (or never) to
    auto-sync new ``Tables/<name>/`` folders, which would break the API
    layer's reads of the freshly-written mlout.* tables.
    """
    import json as _json
    import urllib.request
    import urllib.error
    from azure.identity import DefaultAzureCredential

    workspace_id = str(deployment.get("workspaceId", "")).strip()
    items = deployment.get("fabricItems") or {}
    lakehouse_id = str(items.get("lakehouseId", "")).strip()
    if not workspace_id or not lakehouse_id:
        return "sql_refresh: skipped (missing workspaceId or lakehouseId)"

    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    tok = cred.get_token("https://api.fabric.microsoft.com/.default").token
    headers = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}

    def _call(url, method="GET", body=None):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", errors="replace")

    lh_url = (f"https://api.fabric.microsoft.com/v1/workspaces/{workspace_id}"
              f"/lakehouses/{lakehouse_id}")
    status, body = _call(lh_url)
    if status != 200:
        return f"sql_refresh: discover HTTP {status}"
    try:
        se_id = (_json.loads(body).get("properties", {})
                 .get("sqlEndpointProperties", {}).get("id"))
    except Exception:  # noqa: BLE001
        return "sql_refresh: parse error"
    if not se_id:
        return "sql_refresh: no sqlEndpointId on lakehouse"

    refresh_url = (f"https://api.fabric.microsoft.com/v1/workspaces/{workspace_id}"
                   f"/sqlEndpoints/{se_id}/refreshMetadata?preview=true")
    status, body = _call(refresh_url, method="POST", body=b"{}")
    if status == 200:
        try:
            entries = _json.loads(body)
            ml = [e for e in entries
                  if str(e.get("tableName", "")).startswith(("ml_", "pred_"))]
            return f"sql_refresh: HTTP 200 ({len(entries)} tables; {len(ml)} ml/pred)"
        except Exception:  # noqa: BLE001
            return "sql_refresh: HTTP 200"
    return f"sql_refresh: HTTP {status}: {body[:160]}"


def _append_or_overwrite(workspace_id: str, lakehouse_ref: str, table: str,
                         df: pd.DataFrame, mode: str = "append") -> str:
    from deltalake import write_deltalake
    import pyarrow as pa
    if df.empty:
        return f"{table}: skipped (empty)"
    for col in df.select_dtypes(include="object").columns:
        df[col] = df[col].astype(str).replace({"None": None})
    uri = _table_uri(workspace_id, lakehouse_ref, table)
    arrow_table = pa.Table.from_pandas(df, preserve_index=False)
    # Delta Lake rejects pa.null() column types (happens when a column is
    # all-None, e.g. nullable text columns in ml_model_registry /
    # ml_training_metrics). Recast any null-type column to nullable string
    # so write_deltalake can serialize it.
    new_fields = [
        pa.field(f.name, pa.string(), nullable=True) if pa.types.is_null(f.type) else f
        for f in arrow_table.schema
    ]
    arrow_table = arrow_table.cast(pa.schema(new_fields))
    # Use schema_mode="merge" on append so column adds are tolerated.
    kwargs: dict[str, Any] = {"mode": mode, "storage_options": _onelake_storage_options()}
    if mode == "overwrite":
        kwargs["schema_mode"] = "overwrite"
    else:
        kwargs["schema_mode"] = "merge"
    write_deltalake(uri, arrow_table, **kwargs)
    return f"{table}: {mode} {len(df)} rows -> {uri}"


def _resolve_lakehouse(deployment: dict[str, Any]) -> tuple[str, str]:
    workspace_id = str(deployment.get("workspaceId", "")).strip()
    items = deployment.get("fabricItems") or {}
    lakehouse_ref = (
        str(items.get("lakehouseId", "")).strip()
        or str(items.get("lakehouse", "")).strip()
        or "lh_part_shortages"
    )
    if not workspace_id:
        raise RuntimeError("workspaceId missing from deployment.target.json")
    return workspace_id, lakehouse_ref


def record_model_registry(
    deployment: dict[str, Any],
    version_id: str,
    config_version: str,
    ensembles: dict[str, Ensemble],
    artifact_uris: dict[tuple[str, str], str],
    parent_version_id: str | None,
    trained_rows: int,
) -> str:
    workspace_id, lakehouse_ref = _resolve_lakehouse(deployment)
    now = datetime.now(UTC).replace(tzinfo=None)
    rows: list[dict[str, Any]] = []
    for task, ensemble in ensembles.items():
        for member in ensemble.members:
            rows.append({
                "model_version_id": version_id,
                "task": task,
                "model_id": member.model_id,
                "algorithm": member.algorithm,
                "hyperparams_json": json.dumps(member.hyperparams),
                "ensemble_weight": float(member.weight),
                "artifact_path": artifact_uris.get((task, member.model_id), ""),
                "trained_at": now,
                "trained_rows": int(trained_rows),
                "config_version": config_version,
                "metrics_json": json.dumps(member.metrics),
                "status": "active",
                "parent_version_id": parent_version_id,
                "notes": None,
            })
    return _append_or_overwrite(workspace_id, lakehouse_ref, "ml_model_registry",
                                pd.DataFrame(rows), mode="append")


def record_training_outputs(
    deployment: dict[str, Any],
    version_id: str,
    ensembles: dict[str, Ensemble],
    ml_config: MLConfig,
    target_metric: dict[str, float] | None = None,
) -> list[str]:
    """Write feature_importance, coefficient_matrix, selected_features,
    training_metrics rows for the just-trained ensembles.
    """
    workspace_id, lakehouse_ref = _resolve_lakehouse(deployment)
    now = datetime.now(UTC).replace(tzinfo=None)
    target_metric = target_metric or {}

    fi_rows: list[dict[str, Any]] = []
    cm_rows: list[dict[str, Any]] = []
    sf_rows: list[dict[str, Any]] = []
    tm_rows: list[dict[str, Any]] = []

    for task, ensemble in ensembles.items():
        configured = [f.feature_name for f in ml_config.features
                      if f.task == task and f.is_active]
        retained_set: set[str] = set()
        for member in ensemble.members:
            retained_set.update(member.feature_columns)

            est = member.estimator
            # ----- feature importance -----
            importances: Iterable[tuple[str, float]] | None = None
            if hasattr(est, "feature_importances_"):
                importances = list(zip(member.feature_columns,
                                       est.feature_importances_.tolist()))
            elif hasattr(est, "coef_"):
                coefs = np.asarray(est.coef_)
                # average abs across classes for ranking
                if coefs.ndim == 2:
                    importances = list(zip(member.feature_columns,
                                           np.mean(np.abs(coefs), axis=0).tolist()))
                else:
                    importances = list(zip(member.feature_columns,
                                           np.abs(coefs).tolist()))
            if importances:
                ranked = sorted(importances, key=lambda kv: kv[1], reverse=True)
                for rank, (feat, score) in enumerate(ranked, start=1):
                    fi_rows.append({
                        "model_version_id": version_id, "task": task, "model_id": member.model_id,
                        "feature_name": feat, "importance_score": float(score),
                        "rank": int(rank), "recorded_at": now,
                    })

            # ----- coefficient matrix (linear models only) -----
            if hasattr(est, "coef_"):
                coefs = np.asarray(est.coef_)
                classes = getattr(est, "classes_", [None])
                if coefs.ndim == 1:
                    for feat, value in zip(member.feature_columns, coefs.tolist()):
                        cm_rows.append({
                            "model_version_id": version_id, "task": task, "model_id": member.model_id,
                            "feature_name": feat, "target_class": None,
                            "coefficient_value": float(value), "recorded_at": now,
                        })
                else:
                    # Binary LogisticRegression returns coef_ shape (1, n_features) but
                    # classes_ has length 2. Map the single row to the positive class
                    # (classes_[-1]) per scikit-learn convention. Multiclass (n_classes > 2)
                    # returns one row per class.
                    n_rows = coefs.shape[0]
                    class_list = list(classes)
                    if n_rows == 1 and len(class_list) == 2:
                        labels_for_rows = [class_list[-1]]
                    elif n_rows == len(class_list):
                        labels_for_rows = class_list
                    else:
                        labels_for_rows = (class_list + [None] * n_rows)[:n_rows]
                    for class_idx, class_label in enumerate(labels_for_rows):
                        for feat, value in zip(member.feature_columns, coefs[class_idx].tolist()):
                            cm_rows.append({
                                "model_version_id": version_id, "task": task, "model_id": member.model_id,
                                "feature_name": feat,
                                "target_class": None if class_label is None else str(class_label),
                                "coefficient_value": float(value), "recorded_at": now,
                            })

            # ----- training metrics -----
            for metric_name, observed in (member.metrics or {}).items():
                if not isinstance(observed, (int, float)):
                    continue
                tm_rows.append({
                    "model_version_id": version_id, "task": task, "model_id": member.model_id,
                    "metric_name": metric_name, "observed_value": float(observed),
                    "target_value": float(target_metric.get(metric_name, np.nan))
                        if metric_name in target_metric else None,
                    "split": "test",
                    "recorded_at": now,
                })

        # ----- selected features (per-task summary) -----
        for feat in configured:
            retained = feat in retained_set
            sf_rows.append({
                "model_version_id": version_id, "task": task, "feature_name": feat,
                "retained": bool(retained),
                "reason": None if retained else "include_in_model=False or excluded by task",
                "recorded_at": now,
            })

    msgs: list[str] = []
    msgs.append(_append_or_overwrite(workspace_id, lakehouse_ref, "ml_feature_importance",
                                     pd.DataFrame(fi_rows), mode="append"))
    msgs.append(_append_or_overwrite(workspace_id, lakehouse_ref, "ml_coefficient_matrix",
                                     pd.DataFrame(cm_rows), mode="append"))
    msgs.append(_append_or_overwrite(workspace_id, lakehouse_ref, "ml_selected_features",
                                     pd.DataFrame(sf_rows), mode="append"))
    msgs.append(_append_or_overwrite(workspace_id, lakehouse_ref, "ml_training_metrics",
                                     pd.DataFrame(tm_rows), mode="append"))
    return msgs


def record_efficiency(
    deployment: dict[str, Any],
    version_id: str,
    ensembles: dict[str, Ensemble],
    latencies_ms: dict[str, list[float]],
    prediction_counts: dict[str, int],
) -> str:
    workspace_id, lakehouse_ref = _resolve_lakehouse(deployment)
    now = datetime.now(UTC).replace(tzinfo=None)
    today = now.date()
    rows: list[dict[str, Any]] = []
    for task in ensembles:
        lats = latencies_ms.get(task) or []
        if lats:
            p50 = float(np.percentile(lats, 50))
            p95 = float(np.percentile(lats, 95))
            count = int(prediction_counts.get(task, 0))
            rows.append({
                "model_version_id": version_id, "task": task, "evaluation_date": today,
                "latency_p50_ms": p50, "latency_p95_ms": p95,
                "throughput_rps": (count / (sum(lats) / 1000.0)) if sum(lats) > 0 else None,
                "prediction_count": count, "recorded_at": now,
            })
    return _append_or_overwrite(workspace_id, lakehouse_ref, "ml_efficiency",
                                pd.DataFrame(rows), mode="append")


def record_performance(
    deployment: dict[str, Any],
    version_id: str,
    ensembles: dict[str, Ensemble],
    sample_sizes: dict[str, int] | None = None,
) -> str:
    """Write per-task aggregate performance metrics to ``mlout.ml_performance``.

    Each ensemble has one or more members, each with its own ``metrics`` dict
    (accuracy / f1 / mae / r2 / ...). We collapse them to one row per
    (task, metric_name) using the ensemble-weight-weighted mean so the
    Predictions & Recommendations dashboard has a stable per-task signal
    independent of how many members are in the ensemble.

    Schema (see fabric/sql/create_ml_output_tables.sql):
      model_version_id STRING NOT NULL
      task             STRING NOT NULL
      evaluation_date  DATE   NOT NULL
      metric_name      STRING NOT NULL
      value            DOUBLE NOT NULL
      sample_size      BIGINT
      recorded_at      TIMESTAMP NOT NULL
    """
    workspace_id, lakehouse_ref = _resolve_lakehouse(deployment)
    now = datetime.now(UTC).replace(tzinfo=None)
    today = now.date()
    sample_sizes = sample_sizes or {}
    rows: list[dict[str, Any]] = []

    for task, ensemble in ensembles.items():
        members = ensemble.members or []
        if not members:
            continue
        # Normalise weights (mirroring Ensemble.__init__) so a zero-weight
        # diagnostic baseline doesn't poison the weighted mean.
        weights = np.array([max(float(m.weight or 0.0), 0.0) for m in members], dtype=float)
        total = float(weights.sum()) or 1.0
        weights = weights / total

        # Union of metric names across members. Tree and linear models may
        # expose slightly different metric keys; we keep both.
        metric_names: set[str] = set()
        for m in members:
            for k, v in (m.metrics or {}).items():
                if isinstance(v, (int, float)) and not (isinstance(v, bool)):
                    metric_names.add(str(k))

        for name in sorted(metric_names):
            vals: list[float] = []
            ws:   list[float] = []
            for w, m in zip(weights, members):
                v = (m.metrics or {}).get(name)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    vals.append(float(v))
                    ws.append(float(w))
            if not vals:
                continue
            w_arr = np.array(ws, dtype=float)
            w_sum = float(w_arr.sum())
            if w_sum <= 0:
                # All contributing members had weight 0 (pure diagnostics).
                # Fall back to an unweighted mean so the metric still surfaces.
                blended = float(np.mean(vals))
            else:
                blended = float((np.array(vals, dtype=float) * w_arr).sum() / w_sum)
            rows.append({
                "model_version_id": version_id,
                "task":             task,
                "evaluation_date":  today,
                "metric_name":      name,
                "value":            blended,
                "sample_size":      int(sample_sizes.get(task, 0)) or None,
                "recorded_at":      now,
            })

    return _append_or_overwrite(workspace_id, lakehouse_ref, "ml_performance",
                                pd.DataFrame(rows), mode="append")


def new_version_id() -> str:
    """Generate a new model_version_id: ISO8601 + short uuid."""
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{ts}-{uuid.uuid4().hex[:8]}"
