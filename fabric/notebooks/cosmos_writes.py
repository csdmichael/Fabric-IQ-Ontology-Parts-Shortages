"""Cosmos DB bulk-upsert helpers for the Fabric ML pipeline notebooks.

Every ML output (`pred_*`, `ml_model_registry`, `ml_feature_importance`,
`ml_coefficient_matrix`, `ml_selected_features`, `ml_training_metrics`, `ml_efficiency`,
`ml_performance`) and every ML config table (`ml_config_model_selection`,
`ml_config_feature_engineering`, `ml_config_action_paths`,
`ml_config_training_params`) lives in Cosmos DB. The pipeline writes to the
Cosmos `mloutput` and `mlconfig` containers directly so the customer-editable
config and the model-output rows are immediately queryable by the API.

This module provides a tiny, self-contained set of functions so the pipeline
does not have to import the API-side `cosmos_tables` module (different deploy
target, different sys.path on a Fabric runner).

Required environment variables:
    AUTH_COSMOS_ENDPOINT     e.g. https://cosmos-fabriciq-demo-01.documents.azure.com:443/
    AUTH_COSMOS_DATABASE     e.g. fabriciq

Optional:
    AUTH_COSMOS_CONNECTION_STRING  full primary connection string (used when MI
                                   is unavailable, e.g. local laptop runs)

Authentication uses DefaultAzureCredential (which works for both the Fabric
managed identity and a developer's `az login` session). The database must
already exist with containers ``mloutput`` (partition key ``/table``) and
``mlconfig`` (partition key ``/table``) as provisioned by
``scripts/deploy/01_provision_infra.ps1``.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import date, datetime
from typing import Any, Iterable

import pandas as pd

logger = logging.getLogger(__name__)

CONTAINER_MLOUTPUT = "mloutput"
CONTAINER_MLCONFIG = "mlconfig"

# Partition-key field name (NOT the document property path). Both containers
# discriminate logical tables via a single ``table`` field.
_PARTITION_KEY_FIELD = "table"

_CACHED_CLIENT: Any = None
_CACHED_DATABASE: Any = None
_CACHED_CONTAINERS: dict[str, Any] = {}


def _get_database() -> Any:
    """Lazy Cosmos client + database resolver.

    Raises ``RuntimeError`` when neither connection string nor endpoint is
    configured — the caller (pipeline `run_pipeline`) treats this as fatal
    when ``--write-to-onelake`` (now ``write-to-cosmos``) is set.
    """
    global _CACHED_CLIENT, _CACHED_DATABASE
    if _CACHED_DATABASE is not None:
        return _CACHED_DATABASE

    try:
        from azure.cosmos import CosmosClient
    except ImportError as exc:  # pragma: no cover - environment misconfig
        raise RuntimeError(
            "azure-cosmos is required for ML pipeline writes; "
            "install it with `pip install azure-cosmos`."
        ) from exc

    conn_str = os.getenv("AUTH_COSMOS_CONNECTION_STRING", "").strip()
    endpoint = os.getenv("AUTH_COSMOS_ENDPOINT", "").strip()
    database = os.getenv("AUTH_COSMOS_DATABASE", "fabriciq").strip() or "fabriciq"

    if conn_str:
        _CACHED_CLIENT = CosmosClient.from_connection_string(conn_str)
    elif endpoint:
        from azure.identity import DefaultAzureCredential

        cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
        _CACHED_CLIENT = CosmosClient(url=endpoint, credential=cred)
    else:
        raise RuntimeError(
            "Cosmos DB not configured. Set AUTH_COSMOS_ENDPOINT (preferred, "
            "uses DefaultAzureCredential) or AUTH_COSMOS_CONNECTION_STRING."
        )

    _CACHED_DATABASE = _CACHED_CLIENT.get_database_client(database)
    return _CACHED_DATABASE


def _get_container(container_name: str) -> Any:
    if container_name in _CACHED_CONTAINERS:
        return _CACHED_CONTAINERS[container_name]
    container = _get_database().get_container_client(container_name)
    _CACHED_CONTAINERS[container_name] = container
    return container


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _json_safe(value: Any) -> Any:
    """Coerce a single cell value into a Cosmos-compatible JSON primitive."""
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        # NaN / Inf would round-trip incorrectly; Cosmos rejects them silently.
        if isinstance(value, float) and (pd.isna(value) or value != value):
            return None
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:  # pragma: no cover
            return str(value)
    # numpy / pandas scalars
    try:
        import numpy as np  # local import; pandas already imports numpy
        if isinstance(value, np.generic):
            scalar = value.item()
            if isinstance(scalar, float) and (pd.isna(scalar) or scalar != scalar):
                return None
            return scalar
    except Exception:  # pragma: no cover
        pass
    if pd.isna(value):
        return None
    return str(value)


def _df_to_docs(df: pd.DataFrame, table: str) -> list[dict[str, Any]]:
    """Convert a DataFrame to a list of Cosmos documents.

    Each document is stamped with ``table = <table>`` (the partition-key
    value) and an ``id`` derived deterministically from the row's columns
    when possible. Falls back to a fresh UUID otherwise.
    """
    if df.empty:
        return []
    docs: list[dict[str, Any]] = []
    cols = list(df.columns)
    for _, row in df.iterrows():
        doc: dict[str, Any] = {col: _json_safe(row[col]) for col in cols}
        doc[_PARTITION_KEY_FIELD] = table
        if not doc.get("id"):
            doc["id"] = _build_id(doc, table)
        docs.append(doc)
    return docs


def _build_id(doc: dict[str, Any], table: str) -> str:
    """Build a stable Cosmos ``id`` for a doc.

    Strategy:
      * If the doc has a ``model_version_id`` and one of the well-known
        per-table dimension keys, concatenate them (so re-runs of the
        same model version are idempotent).
      * Otherwise generate a fresh UUID4 hex.

    Dimension keys per table:
      ml_model_registry              -> task, model_id
      ml_feature_importance          -> task, model_id, feature_name, rank
      ml_coefficient_matrix          -> task, model_id, feature_name, target_class
      ml_selected_features           -> task, feature_name
      ml_training_metrics            -> task, model_id, metric_name, split
      ml_efficiency                  -> task, evaluation_date
      ml_performance                 -> task, evaluation_date, metric_name
      pred_shortage_risk             -> shortage_id (fallback: matnr|werks|model_version_id)
      pred_action_recommendation     -> shortage_id (fallback: matnr|werks|model_version_id)
      pred_shortage_insights         -> shortage_id (fallback: matnr|werks|model_version_id)
      pred_demand_forecast           -> matnr, werks, forecast_week, model_version_id
      ml_config_*                    -> config_version + table-specific natural key
    """
    mvid = doc.get("model_version_id")
    if table == "ml_model_registry" and mvid:
        return f"{mvid}::{doc.get('task','')}::{doc.get('model_id','')}"
    if table == "ml_feature_importance" and mvid:
        return f"{mvid}::{doc.get('task','')}::{doc.get('model_id','')}::{doc.get('feature_name','')}::{doc.get('rank','')}"
    if table == "ml_coefficient_matrix" and mvid:
        return f"{mvid}::{doc.get('task','')}::{doc.get('model_id','')}::{doc.get('feature_name','')}::{doc.get('target_class','')}"
    if table == "ml_selected_features" and mvid:
        return f"{mvid}::{doc.get('task','')}::{doc.get('feature_name','')}"
    if table == "ml_training_metrics" and mvid:
        return f"{mvid}::{doc.get('task','')}::{doc.get('model_id','')}::{doc.get('metric_name','')}::{doc.get('split','')}"
    if table == "ml_efficiency" and mvid:
        return f"{mvid}::{doc.get('task','')}::{doc.get('evaluation_date','')}"
    if table == "ml_performance" and mvid:
        return f"{mvid}::{doc.get('task','')}::{doc.get('evaluation_date','')}::{doc.get('metric_name','')}"
    if table in ("pred_shortage_risk", "pred_action_recommendation", "pred_shortage_insights"):
        sid = doc.get("shortage_id")
        if sid:
            return f"{table}::{sid}"
        return f"{table}::{doc.get('matnr','')}::{doc.get('werks','')}::{mvid or uuid.uuid4().hex}"
    if table == "pred_demand_forecast":
        return f"{doc.get('matnr','')}::{doc.get('werks','')}::{doc.get('forecast_week','')}::{mvid or uuid.uuid4().hex}"
    if table.startswith("ml_config_"):
        cv = doc.get("config_version", "v1")
        if table == "ml_config_model_selection":
            return f"{cv}::{doc.get('task','')}::{doc.get('model_id','')}"
        if table == "ml_config_feature_engineering":
            return f"{cv}::{doc.get('task','')}::{doc.get('feature_name','')}"
        if table == "ml_config_action_paths":
            return f"{cv}::{doc.get('severity','')}::{doc.get('path_code','')}"
        if table == "ml_config_training_params":
            return f"{cv}::{doc.get('task','')}"
    return uuid.uuid4().hex


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def cosmos_available() -> bool:
    """Best-effort check used by the pipeline to short-circuit when Cosmos
    is unreachable (so dry-run mode keeps working without credentials)."""
    try:
        _get_database()
        return True
    except Exception as exc:
        logger.debug("Cosmos not available: %s", exc)
        return False


def upsert_table(
    container_name: str,
    table: str,
    df: pd.DataFrame,
    *,
    replace: bool = False,
) -> str:
    """Upsert every row of ``df`` into the discriminated container.

    Parameters
    ----------
    container_name
        Either ``mloutput`` or ``mlconfig``.
    table
        Logical table name (``ml_model_registry``, ``pred_shortage_risk``, ...).
        Stored verbatim in the ``table`` field of every document (the
        partition key).
    df
        Pandas DataFrame to write. Each row becomes one document. Empty
        DataFrames are skipped.
    replace
        When True the existing partition is wiped first (delete every doc
        with ``table = <table>``) before upserting the new batch. Used for
        prediction tables that should always reflect the most recent run.

    Returns
    -------
    str
        Human-readable progress line for the pipeline log.
    """
    if df is None or df.empty:
        return f"{table}: skipped (empty)"

    container = _get_container(container_name)
    docs = _df_to_docs(df, table)
    if not docs:
        return f"{table}: skipped (no rows after serialization)"

    if replace:
        _delete_partition(container, table)

    written = 0
    failed = 0
    for doc in docs:
        try:
            container.upsert_item(body=doc)
            written += 1
        except Exception as exc:  # pragma: no cover - network/auth fault
            failed += 1
            logger.warning("Cosmos upsert failed (%s.%s id=%s): %s",
                           container_name, table, doc.get("id"), exc)

    suffix = f", {failed} failed" if failed else ""
    return f"{table}: {'replaced' if replace else 'upserted'} {written}{suffix} rows -> cosmos/{container_name}"


def _delete_partition(container: Any, table: str) -> int:
    """Delete every document with ``table = <table>`` (single partition)."""
    try:
        ids = [
            r["id"]
            for r in container.query_items(
                query="SELECT c.id FROM c WHERE c.table = @t",
                parameters=[{"name": "@t", "value": table}],
                partition_key=table,
            )
        ]
    except Exception as exc:  # pragma: no cover
        logger.warning("Cosmos partition scan failed (%s): %s", table, exc)
        return 0

    deleted = 0
    for doc_id in ids:
        try:
            container.delete_item(item=doc_id, partition_key=table)
            deleted += 1
        except Exception as exc:  # pragma: no cover
            logger.warning("Cosmos delete failed (table=%s id=%s): %s", table, doc_id, exc)
    return deleted


def read_table(container_name: str, table: str, *, limit: int = 5000) -> list[dict[str, Any]]:
    """Fetch every row from a single partition (used by ``load_ml_config``)."""
    container = _get_container(container_name)
    safe_limit = max(1, min(50_000, int(limit)))
    try:
        return list(
            container.query_items(
                query=f"SELECT TOP {safe_limit} * FROM c WHERE c.table = @t",
                parameters=[{"name": "@t", "value": table}],
                partition_key=table,
            )
        )
    except Exception as exc:  # pragma: no cover
        logger.warning("Cosmos read failed (%s.%s): %s", container_name, table, exc)
        return []
