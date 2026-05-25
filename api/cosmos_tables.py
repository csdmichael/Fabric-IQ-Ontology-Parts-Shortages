"""Shared Azure Cosmos DB client and generic "tabular" helpers.

This module is the single place every other API module reaches into when it
wants to read or write a Cosmos document. It owns:

* The lazy Cosmos ``DatabaseClient`` (one connection per worker, MSI-first
  with connection-string fallback for local dev).
* Get-or-create wrappers for the five containers Fabric IQ uses:

  ============  ==========  ====================================================
  Container     Partition   Holds
  ============  ==========  ====================================================
  ``users``     ``/email``  User directory rows (one doc per user).
  ``audit``     ``/email``  Login audit events (one doc per event).
  ``mlconfig``  ``/table``  ML config rows (model_selection / feature_engineering
                            / action_paths) discriminated by ``/table`` field.
  ``mloutput``  ``/table``  ML prediction + registry/metrics rows discriminated
                            by ``/table`` field (pred_*, ml_*).
  ``agentchat`` ``/tool``   Agent chat turns (one doc per prompt/response with
                            API-side accuracy score + user feedback patched
                            in-place). Partition = agent tool name.
  ============  ==========  ====================================================

* Generic helpers used by ``audit_store``, ``ml_config_store`` and the new
  ``/cosmos/tables`` admin endpoints to read/write the discriminated
  containers as if they were many small "tables":

    - :func:`list_distinct_tables`  -> ``[{tableName, rowCount}, ...]``
    - :func:`list_table_rows`       -> all rows for one logical ``table``
    - :func:`replace_table_rows`    -> overwrite a logical table (txn-ish)
    - :func:`append_table_rows`     -> upsert one or more rows
    - :func:`delete_table_rows`     -> drop a logical table

Configuration (env vars, all optional locally)
----------------------------------------------
``AUTH_COSMOS_ENDPOINT``           e.g. ``https://cosmos-fabriciq-demo-01.documents.azure.com:443/``
``AUTH_COSMOS_DATABASE``           default ``fabriciq``
``AUTH_COSMOS_CONNECTION_STRING``  full account connection string (alt. to MSI)

When neither MSI nor connection string is configured, every helper returns an
empty / no-op result so the API can still boot in dev mode without a Cosmos
account. Callers must tolerate ``cosmos_available() == False`` and degrade
gracefully (e.g. ``audit_store`` falls back to in-memory only).
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Iterable

logger = logging.getLogger("fabriciq.cosmos")

DEFAULT_DATABASE = "fabriciq"

# Container catalog -- single source of truth for partition keys.
# IMPORTANT: keep these in sync with deployments/config/azure.config.json and
# scripts/deploy/01_provision_infra.ps1.
CONTAINER_USERS = "users"
CONTAINER_AUDIT = "audit"
CONTAINER_MLCONFIG = "mlconfig"
CONTAINER_MLOUTPUT = "mloutput"
CONTAINER_AGENTCHAT = "agentchat"

CONTAINER_PARTITION_KEYS: dict[str, str] = {
    CONTAINER_USERS: "/email",
    CONTAINER_AUDIT: "/email",
    CONTAINER_MLCONFIG: "/table",
    CONTAINER_MLOUTPUT: "/table",
    CONTAINER_AGENTCHAT: "/tool",
}

# Logical "tables" that live inside each discriminated container. The Admin
# Operations > Cosmos DB Tables page renders them in this order.
MLCONFIG_TABLES: tuple[str, ...] = (
    "ml_config_model_selection",
    "ml_config_feature_engineering",
    "ml_config_action_paths",
    "ml_config_training_params",
)

MLOUTPUT_TABLES: tuple[str, ...] = (
    "pred_shortage_risk",
    "pred_action_recommendation",
    "pred_demand_forecast",
    "pred_shortage_insights",
    "ml_model_registry",
    "ml_feature_importance",
    "ml_coefficient_matrix",
    "ml_selected_features",
    "ml_training_metrics",
    "ml_performance",
    "ml_efficiency",
)

AUDIT_TABLES: tuple[str, ...] = ("login_audit_log",)
USERS_TABLES: tuple[str, ...] = ("users",)
AGENTCHAT_TABLES: tuple[str, ...] = ("agent_chat_log",)


# ---------------------------------------------------------------------------
# Lazy client
# ---------------------------------------------------------------------------

_DATABASE: Any | None = None
_CONTAINERS: dict[str, Any] = {}
_LOCK = threading.Lock()
_LAST_ERROR: str | None = None


def _build_database() -> Any | None:
    global _LAST_ERROR

    endpoint = os.getenv("AUTH_COSMOS_ENDPOINT", "").strip()
    conn_str = os.getenv("AUTH_COSMOS_CONNECTION_STRING", "").strip()
    if not endpoint and not conn_str:
        _LAST_ERROR = "Cosmos not configured (AUTH_COSMOS_ENDPOINT / AUTH_COSMOS_CONNECTION_STRING)"
        return None

    try:
        from azure.cosmos import CosmosClient  # type: ignore[import-not-found]
    except ImportError as exc:
        _LAST_ERROR = f"azure-cosmos not installed: {exc}"
        logger.warning(_LAST_ERROR)
        return None

    database_name = os.getenv("AUTH_COSMOS_DATABASE", DEFAULT_DATABASE).strip() or DEFAULT_DATABASE
    try:
        if conn_str:
            client = CosmosClient.from_connection_string(conn_str)
        else:
            from azure.identity import DefaultAzureCredential  # type: ignore[import-not-found]

            credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
            client = CosmosClient(endpoint, credential=credential)
        database = client.create_database_if_not_exists(id=database_name)
        _LAST_ERROR = None
        logger.info("Connected to Cosmos DB database: %s", database_name)
        return database
    except Exception as exc:  # pragma: no cover - network / auth failure
        _LAST_ERROR = f"Cosmos init failed: {exc}"
        logger.warning("%s -- falling back to in-memory mode.", _LAST_ERROR)
        return None


def _get_database() -> Any | None:
    global _DATABASE
    if _DATABASE is not None:
        return _DATABASE
    with _LOCK:
        if _DATABASE is None:
            _DATABASE = _build_database()
        return _DATABASE


def get_container(name: str) -> Any | None:
    """Return a Cosmos container client (lazy creation) or ``None`` when unavailable.

    Containers are created on first access with the partition key configured
    in :data:`CONTAINER_PARTITION_KEYS`. Throughput is left at the database /
    account default (the provisioning script sets 400 RU/s per container).
    """
    if name not in CONTAINER_PARTITION_KEYS:
        raise ValueError(
            f"Unknown Cosmos container '{name}'. Allowed: {sorted(CONTAINER_PARTITION_KEYS)}"
        )
    if name in _CONTAINERS:
        return _CONTAINERS[name]
    database = _get_database()
    if database is None:
        return None
    with _LOCK:
        if name in _CONTAINERS:
            return _CONTAINERS[name]
        try:
            from azure.cosmos import PartitionKey  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover
            logger.warning("azure-cosmos missing PartitionKey: %s", exc)
            return None
        partition_key_path = CONTAINER_PARTITION_KEYS[name]
        try:
            container = database.create_container_if_not_exists(
                id=name,
                partition_key=PartitionKey(path=partition_key_path),
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Cosmos container '%s' init failed: %s", name, exc)
            return None
        _CONTAINERS[name] = container
        return container


def cosmos_available() -> bool:
    return _get_database() is not None


def last_error() -> str | None:
    return _LAST_ERROR


# ---------------------------------------------------------------------------
# Discriminated-table helpers (PK = ``/table``)
# ---------------------------------------------------------------------------


def _strip_cosmos_meta(item: dict[str, Any]) -> dict[str, Any]:
    """Remove Cosmos-internal fields (``_rid``, ``_self``, ``_ts``, ...)."""
    return {k: v for k, v in item.items() if not k.startswith("_")}


def list_distinct_tables(container_name: str) -> list[dict[str, Any]]:
    """Return ``[{tableName, rowCount}, ...]`` summarising a discriminated container.

    For convenience the user/audit containers are also surfaced: ``users`` is
    treated as a single logical table named "users"; ``audit`` is treated as a
    single logical table "login_audit_log" (the audit container is
    discriminated by event ``email`` partition key, not by ``/table``).
    """
    container = get_container(container_name)
    if container is None:
        return []
    # Users / audit / agentchat have a hard-coded single logical table.
    if container_name == CONTAINER_USERS:
        return [{"tableName": "users", "rowCount": _safe_count(container, table=None)}]
    if container_name == CONTAINER_AUDIT:
        return [
            {
                "tableName": "login_audit_log",
                "rowCount": _safe_count(container, table=None),
            }
        ]
    if container_name == CONTAINER_AGENTCHAT:
        return [
            {
                "tableName": "agent_chat_log",
                "rowCount": _safe_count(container, table=None),
            }
        ]
    # Discriminated (mlconfig / mloutput): aggregate by the `table` field.
    try:
        rows = list(
            container.query_items(
                query="SELECT c.table AS tableName, COUNT(1) AS rowCount FROM c GROUP BY c.table",
                enable_cross_partition_query=True,
            )
        )
    except Exception as exc:  # pragma: no cover
        logger.warning("Cosmos GROUP BY failed for %s: %s", container_name, exc)
        return []
    return [
        {"tableName": str(r.get("tableName") or ""), "rowCount": int(r.get("rowCount") or 0)}
        for r in rows
        if r.get("tableName")
    ]


def _safe_count(container: Any, *, table: str | None) -> int:
    try:
        if table is None:
            rows = list(
                container.query_items(
                    query="SELECT VALUE COUNT(1) FROM c",
                    enable_cross_partition_query=True,
                )
            )
        else:
            rows = list(
                container.query_items(
                    query="SELECT VALUE COUNT(1) FROM c WHERE c.table = @t",
                    parameters=[{"name": "@t", "value": table}],
                    partition_key=table,
                )
            )
        if not rows:
            return 0
        return int(rows[0] or 0)
    except Exception:  # pragma: no cover
        return 0


def list_table_rows(container_name: str, table: str, *, limit: int = 1000) -> list[dict[str, Any]]:
    """Return all rows for a logical ``table`` inside ``container_name``.

    ``users`` and ``audit`` containers ignore the ``table`` filter and return
    all documents.
    """
    container = get_container(container_name)
    if container is None:
        return []
    safe_limit = max(1, min(10_000, int(limit or 1000)))
    try:
        if container_name in (CONTAINER_USERS, CONTAINER_AUDIT, CONTAINER_AGENTCHAT):
            items = list(
                container.query_items(
                    query=f"SELECT TOP {safe_limit} * FROM c",
                    enable_cross_partition_query=True,
                )
            )
        else:
            items = list(
                container.query_items(
                    query=f"SELECT TOP {safe_limit} * FROM c WHERE c.table = @t",
                    parameters=[{"name": "@t", "value": table}],
                    partition_key=table,
                )
            )
    except Exception as exc:  # pragma: no cover
        logger.warning("Cosmos read failed (%s.%s): %s", container_name, table, exc)
        return []
    return [_strip_cosmos_meta(item) for item in items]


def append_table_rows(
    container_name: str,
    table: str,
    rows: Iterable[dict[str, Any]],
    *,
    id_field: str = "id",
) -> int:
    """Upsert a batch of rows into the discriminated container.

    Each row is stamped with ``table = <table>`` (the partition-key field) and
    gets a generated ``id`` when the ``id_field`` is missing. Returns the
    number of rows written; 0 when Cosmos is unavailable.
    """
    container = get_container(container_name)
    if container is None:
        return 0
    from uuid import uuid4

    written = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        doc = dict(row)
        doc["table"] = table
        if not doc.get(id_field):
            doc[id_field] = uuid4().hex
        try:
            container.upsert_item(body=doc)
            written += 1
        except Exception as exc:  # pragma: no cover
            logger.warning("Cosmos upsert failed (%s.%s id=%s): %s", container_name, table, doc.get("id"), exc)
    return written


def replace_table_rows(
    container_name: str,
    table: str,
    rows: list[dict[str, Any]],
) -> int:
    """Overwrite all rows for a logical ``table`` (best-effort)."""
    delete_table_rows(container_name, table)
    return append_table_rows(container_name, table, rows)


def delete_table_rows(container_name: str, table: str) -> int:
    """Delete all rows for a logical ``table``. Returns count deleted."""
    container = get_container(container_name)
    if container is None:
        return 0
    try:
        items = list(
            container.query_items(
                query="SELECT c.id FROM c WHERE c.table = @t",
                parameters=[{"name": "@t", "value": table}],
                partition_key=table,
            )
        )
    except Exception as exc:  # pragma: no cover
        logger.warning("Cosmos pre-delete query failed (%s.%s): %s", container_name, table, exc)
        return 0
    deleted = 0
    for item in items:
        try:
            container.delete_item(item=item["id"], partition_key=table)
            deleted += 1
        except Exception as exc:  # pragma: no cover
            logger.warning("Cosmos delete failed (%s.%s id=%s): %s", container_name, table, item.get("id"), exc)
    return deleted


# ---------------------------------------------------------------------------
# Reset helper (for tests)
# ---------------------------------------------------------------------------


def _reset_for_testing() -> None:  # pragma: no cover - test helper
    """Drop in-process client caches. Used by unit tests; never call in prod."""
    global _DATABASE, _LAST_ERROR
    _DATABASE = None
    _LAST_ERROR = None
    _CONTAINERS.clear()
