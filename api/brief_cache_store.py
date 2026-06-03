"""Daily Brief cache (Fabric Lakehouse Delta table).

Persists each day's generated Daily Brief payload (executive summary, KPIs,
top-at-risk parts, severity rows, plant rollup, etc.) keyed by
``brief_date`` so the UI can load a previously-generated brief instantly
instead of re-asking the Fabric Data Agent on every page load.

Storage
-------
* **Primary:** Delta table ``cache.daily_brief`` under the Fabric Lakehouse
  configured in ``deployments/config/deployment.target.json``. Writes go
  directly to the OneLake ``abfss://`` URI via ``deltalake.write_deltalake``
  with bearer-token storage options, mirroring the pattern used by
  ``scripts/ensure_ml_output_tables.py``.
* **Reads:** issued against the Fabric SQL endpoint via the shared
  ``OneLakeClient`` so the same connection pool / token cache as every
  other warehouse read is reused. Each read is filtered by ``brief_date``
  so the page only retrieves a single row.

Schema (one row per date)
-------------------------
``brief_date``       STRING  -- YYYY-MM-DD (primary lookup key)
``generated_at_utc`` STRING  -- ISO-8601 UTC timestamp of the cache write
``agent_source``     STRING  -- ``agent`` | ``fallback`` | ``api`` (echoed by UI)
``summary``          STRING  -- raw Markdown body produced by the agent
``payload_json``     STRING  -- JSON-encoded blob with KPIs/severity/parts/etc.
``generated_by``     STRING  -- email of the operator that triggered the write

Concurrency / idempotency
-------------------------
Every save calls ``write_deltalake`` with
``mode='overwrite' partition_filters=[('brief_date', '=', date)]`` so a
re-generation for the same date atomically replaces the previous row
without touching other partitions. On first write the table is created
with the typed pyarrow schema.

Fallbacks
---------
If OneLake / Fabric is not configured (typical dev box without
``FABRIC_WORKSPACE_ID`` + ``FABRIC_LAKEHOUSE_ID``), the cache silently
no-ops: ``get_brief`` returns ``None`` and ``save_brief`` returns ``False``.
The UI degrades to always-regenerate behaviour in that case.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from onelake_sql import OneLakeClient, OneLakeUnavailable, _load_deployment_target, get_client

logger = logging.getLogger("fabriciq.brief_cache")
logger.setLevel(logging.INFO)


# ---------------------------------------------------------------------------
# Configuration / table identifiers
# ---------------------------------------------------------------------------

CACHE_SCHEMA = "cache"
CACHE_TABLE = "daily_brief"
SQL_TABLE_IDENT = f"[{CACHE_SCHEMA}].[{CACHE_TABLE}]"

# Pyarrow schema used both for the empty-table bootstrap and for every
# append/overwrite. Order matters for the Delta partition layout.
_PA_SCHEMA = None  # lazily constructed (pyarrow import is heavy)


def _pyarrow_schema() -> Any:
    """Return the cached pyarrow schema (created lazily to avoid the import
    cost on processes that never touch the cache)."""
    global _PA_SCHEMA
    if _PA_SCHEMA is not None:
        return _PA_SCHEMA
    import pyarrow as pa  # type: ignore[import-not-found]

    _PA_SCHEMA = pa.schema(
        [
            pa.field("brief_date", pa.string(), nullable=False),
            pa.field("generated_at_utc", pa.string(), nullable=False),
            pa.field("agent_source", pa.string()),
            pa.field("summary", pa.string()),
            pa.field("payload_json", pa.string()),
            pa.field("generated_by", pa.string()),
        ]
    )
    return _PA_SCHEMA


_BRIEF_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _normalize_date(value: str | None) -> str | None:
    if not value:
        return None
    raw = str(value).strip()
    if _BRIEF_DATE_RE.match(raw):
        return raw
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def today_iso() -> str:
    """Return today's UTC date in YYYY-MM-DD."""
    return datetime.now(UTC).date().isoformat()


# ---------------------------------------------------------------------------
# OneLake / Delta plumbing
# ---------------------------------------------------------------------------


_TARGET_LOCK = threading.Lock()
_RESOLVED_TARGET: dict[str, str] | None = None


def _resolve_lakehouse_target() -> dict[str, str] | None:
    """Resolve workspace / lakehouse identifiers used to build the abfss URI.

    Pulls from env first (``FABRIC_WORKSPACE_ID``, ``FABRIC_LAKEHOUSE_ID``,
    ``FABRIC_LAKEHOUSE_NAME``) and falls back to
    ``deployments/config/deployment.target.json``. Returns ``None`` when
    nothing is configured (caller treats this as cache-disabled).
    """
    global _RESOLVED_TARGET
    if _RESOLVED_TARGET is not None:
        return _RESOLVED_TARGET
    with _TARGET_LOCK:
        if _RESOLVED_TARGET is not None:
            return _RESOLVED_TARGET

        workspace_id = (os.getenv("FABRIC_WORKSPACE_ID") or "").strip()
        lakehouse_id = (os.getenv("FABRIC_LAKEHOUSE_ID") or "").strip()
        lakehouse_name = (os.getenv("FABRIC_LAKEHOUSE_NAME") or "").strip()

        if not (workspace_id and (lakehouse_id or lakehouse_name)):
            target = _load_deployment_target()
            if isinstance(target, dict):
                fabric = target.get("fabricItems") or {}
                workspace_id = workspace_id or str(target.get("workspaceId") or "").strip()
                lakehouse_id = lakehouse_id or str(fabric.get("lakehouseId") or "").strip()
                lakehouse_name = (
                    lakehouse_name
                    or str(fabric.get("lakehouseName") or "").strip()
                    or str(fabric.get("lakehouse") or "").strip()
                )

        if not workspace_id or not (lakehouse_id or lakehouse_name):
            logger.info(
                "Daily brief cache disabled: FABRIC_WORKSPACE_ID / FABRIC_LAKEHOUSE_ID not configured"
            )
            return None

        _RESOLVED_TARGET = {
            "workspaceId": workspace_id,
            "lakehouseId": lakehouse_id,
            "lakehouseName": lakehouse_name,
        }
        return _RESOLVED_TARGET


def _abfss_uri() -> str | None:
    target = _resolve_lakehouse_target()
    if target is None:
        return None
    lakehouse_ref = target["lakehouseId"] or target["lakehouseName"]
    if len(lakehouse_ref) == 36 and lakehouse_ref.count("-") == 4:
        item = lakehouse_ref
    else:
        item = f"{lakehouse_ref}.Lakehouse"
    return (
        f"abfss://{target['workspaceId']}@onelake.dfs.fabric.microsoft.com/"
        f"{item}/Tables/{CACHE_SCHEMA}/{CACHE_TABLE}"
    )


def _storage_options() -> dict[str, str]:
    """Bearer-token storage options for the deltalake Rust client."""
    from azure.identity import DefaultAzureCredential  # type: ignore[import-not-found]

    cred = DefaultAzureCredential(exclude_interactive_browser_credential=True)
    token = cred.get_token("https://storage.azure.com/.default").token
    return {"bearer_token": token, "use_fabric_endpoint": "true"}


def cache_enabled() -> bool:
    """True iff a lakehouse target is configured."""
    return _resolve_lakehouse_target() is not None


# ---------------------------------------------------------------------------
# Reads (SQL endpoint)
# ---------------------------------------------------------------------------


def _client_or_none() -> OneLakeClient | None:
    try:
        return get_client()
    except OneLakeUnavailable:
        return None


def get_brief(brief_date: str) -> dict[str, Any] | None:
    """Return the cached brief for ``brief_date`` or ``None`` when missing.

    The lookup is filtered to a single row via the partition key so the
    SQL endpoint scan is bounded.
    """
    iso_date = _normalize_date(brief_date)
    if iso_date is None:
        return None

    client = _client_or_none()
    if client is None:
        return None

    sql = (
        f"SELECT TOP 1 brief_date, generated_at_utc, agent_source, "
        f"summary, payload_json, generated_by "
        f"FROM {SQL_TABLE_IDENT} "
        "WHERE brief_date = ? "
        "ORDER BY generated_at_utc DESC"
    )
    try:
        row = client.query_one(sql, [iso_date], ttl=0)
    except OneLakeUnavailable as exc:
        # Table missing on first run -> swallow; the next save will create it.
        message = str(exc).lower()
        if "invalid object name" in message or "could not be found" in message:
            return None
        logger.warning("brief cache read failed for %s: %s", iso_date, exc)
        return None

    if not row:
        return None

    payload_raw = row.get("payload_json")
    payload: dict[str, Any] = {}
    if payload_raw:
        try:
            payload = json.loads(payload_raw) or {}
        except (TypeError, ValueError):
            logger.warning("brief cache row for %s has invalid payload_json; ignoring", iso_date)
            payload = {}

    return {
        "briefDate": row.get("brief_date"),
        "generatedAtUtc": row.get("generated_at_utc"),
        "agentSource": row.get("agent_source") or "",
        "summary": row.get("summary") or "",
        "generatedBy": row.get("generated_by") or "",
        "payload": payload,
    }


# ---------------------------------------------------------------------------
# Writes (Delta partition overwrite)
# ---------------------------------------------------------------------------


def save_brief(
    *,
    brief_date: str,
    summary: str,
    payload: dict[str, Any] | None,
    agent_source: str = "",
    generated_by: str = "",
) -> bool:
    """Upsert the brief for ``brief_date``. Returns True on success.

    Implementation detail: deltalake ``mode='overwrite'`` plus a
    ``partition_filters=[('brief_date','=', date)]`` predicate atomically
    replaces just the rows for that date. On first call the table is
    auto-created from the typed pyarrow schema.
    """
    iso_date = _normalize_date(brief_date)
    if iso_date is None:
        logger.warning("brief cache save skipped: invalid brief_date %r", brief_date)
        return False

    uri = _abfss_uri()
    if uri is None:
        return False

    payload_json = ""
    if payload is not None:
        try:
            payload_json = json.dumps(payload, ensure_ascii=False, default=str)
        except (TypeError, ValueError) as exc:
            logger.warning("brief cache save: payload not JSON-serializable: %s", exc)
            payload_json = "{}"

    try:
        import pyarrow as pa  # type: ignore[import-not-found]
        from deltalake import write_deltalake  # type: ignore[import-not-found]
    except ImportError as exc:
        logger.warning("brief cache save: deltalake/pyarrow not available (%s)", exc)
        return False

    table = pa.Table.from_pylist(
        [
            {
                "brief_date": iso_date,
                "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                "agent_source": (agent_source or "")[:32],
                "summary": (summary or "")[:65_000],
                "payload_json": payload_json,
                "generated_by": (generated_by or "")[:256],
            }
        ],
        schema=_pyarrow_schema(),
    )

    storage_options = _storage_options()

    # First-write bootstrap: try the partition-replace overwrite, but if the
    # table does not exist yet, fall back to a plain create-and-append.
    #
    # delta-rs 1.x uses ``predicate`` (a SQL string) to scope an overwrite
    # to a subset of partitions -- equivalent to Databricks' replaceWhere.
    try:
        write_deltalake(
            table_or_uri=uri,
            data=table,
            mode="overwrite",
            partition_by=["brief_date"],
            predicate=f"brief_date = '{iso_date}'",
            storage_options=storage_options,
            schema_mode="merge",
        )
        return True
    except Exception as exc:
        msg = str(exc).lower()
        if (
            "delta table does not exist" in msg
            or "not a delta table" in msg
            or "no such file" in msg
            or "path does not exist" in msg
            or "table not found" in msg
        ):
            try:
                write_deltalake(
                    table_or_uri=uri,
                    data=table,
                    mode="append",
                    partition_by=["brief_date"],
                    storage_options=storage_options,
                )
                return True
            except Exception as exc2:  # pragma: no cover - best-effort
                logger.warning(
                    "brief cache bootstrap-write failed for %s: %s", iso_date, exc2
                )
                return False
        logger.warning("brief cache save failed for %s: %s", iso_date, exc)
        return False


def delete_brief(brief_date: str) -> bool:
    """Remove the cached row for ``brief_date`` (used by force-regenerate).

    Best-effort: a missing row is treated as success. If the SQL endpoint
    isn't reachable we still return ``True`` so the caller can proceed with
    a fresh generation -- the stale row will be replaced on the next save.
    """
    iso_date = _normalize_date(brief_date)
    if iso_date is None:
        return False

    uri = _abfss_uri()
    if uri is None:
        return True

    try:
        from deltalake import DeltaTable  # type: ignore[import-not-found]
    except ImportError:
        return True

    try:
        dt = DeltaTable(uri, storage_options=_storage_options())
    except Exception:
        # Table doesn't exist yet -- nothing to delete.
        return True

    try:
        dt.delete(f"brief_date = '{iso_date}'")
        return True
    except Exception as exc:
        logger.warning("brief cache delete failed for %s: %s", iso_date, exc)
        return False


# Used by an admin / smoke endpoint if we ever expose one.
__all__ = [
    "CACHE_SCHEMA",
    "CACHE_TABLE",
    "cache_enabled",
    "delete_brief",
    "get_brief",
    "save_brief",
    "today_iso",
]
