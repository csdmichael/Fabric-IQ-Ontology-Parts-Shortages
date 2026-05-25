"""ML configuration store (Cosmos DB direct write-through).

Holds the three editable ML configuration tables that Admin Operations >
ML Configuration writes to, plus the "currently active model" pointer. Each
table is one logical group of rows discriminated by ``c.table`` inside the
``mlconfig`` Cosmos container (partition key ``/table``).

Tables
------
``ml_config_model_selection``        Per-target enabled-model rows.
``ml_config_feature_engineering``    Feature flags + hyperparameters.
``ml_config_action_paths``           Severity / action routing rows.
``ml_config_active_model``           One row {id, modelVersionId, ...}.

Public surface
--------------
``get_table_rows(kind)``     -> ``list[dict]`` for one logical table.
``replace_table_rows(kind, rows, user_email)`` -> overwrite a table.
``get_active_model()``       -> ``str | None`` active modelVersionId.
``set_active_model(id, user_email)`` -> set / clear the active pointer.
``load_pending()``           -> backward-compat shape used by /admin/model-registry.
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import Any, Literal

import cosmos_tables

logger = logging.getLogger("fabriciq.mlconfig")

ConfigKind = Literal["model_selection", "feature_engineering", "action_paths"]

_KIND_TO_TABLE: dict[ConfigKind, str] = {
    "model_selection": "ml_config_model_selection",
    "feature_engineering": "ml_config_feature_engineering",
    "action_paths": "ml_config_action_paths",
}

# Single-row "table" used to store the active-model pointer.
ACTIVE_MODEL_TABLE = "ml_config_active_model"
ACTIVE_MODEL_DOC_ID = "active"

_VALID_KINDS: tuple[ConfigKind, ...] = tuple(_KIND_TO_TABLE.keys())  # type: ignore[assignment]

_LOCK = threading.Lock()


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Editable config tables (write-through)
# ---------------------------------------------------------------------------


def get_table_rows(kind: ConfigKind) -> list[dict[str, Any]]:
    """Return all rows for a logical ml-config table, newest first when timestamped."""
    if kind not in _VALID_KINDS:
        raise ValueError(f"unknown ml-config kind: {kind}")
    table = _KIND_TO_TABLE[kind]
    return cosmos_tables.list_table_rows(cosmos_tables.CONTAINER_MLCONFIG, table)


def replace_table_rows(
    kind: ConfigKind,
    rows: list[dict[str, Any]] | None,
    user_email: str,
) -> list[dict[str, Any]]:
    """Overwrite all rows for ``kind`` with ``rows`` (pass ``None`` to clear)."""
    if kind not in _VALID_KINDS:
        raise ValueError(f"unknown ml-config kind: {kind}")
    table = _KIND_TO_TABLE[kind]
    now = _utc_now_iso()
    payload: list[dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        enriched = dict(row)
        enriched["lastEditedAt"] = now
        enriched["lastEditedBy"] = user_email
        payload.append(enriched)
    with _LOCK:
        cosmos_tables.replace_table_rows(cosmos_tables.CONTAINER_MLCONFIG, table, payload)
    return payload


# ---------------------------------------------------------------------------
# Active-model pointer
# ---------------------------------------------------------------------------


def _active_doc() -> dict[str, Any] | None:
    rows = cosmos_tables.list_table_rows(cosmos_tables.CONTAINER_MLCONFIG, ACTIVE_MODEL_TABLE)
    return rows[0] if rows else None


def get_active_model() -> str | None:
    doc = _active_doc()
    if not doc:
        return None
    value = doc.get("modelVersionId")
    return str(value) if value else None


def set_active_model(model_version_id: str | None, user_email: str) -> dict[str, Any]:
    """Set (or clear with ``None``) the active model pointer.

    The pointer is stored as a single document in the ``mlconfig`` container
    so the same generic /cosmos/tables browser can inspect / edit it.
    """
    with _LOCK:
        # Always delete first so an active_model of None really clears.
        cosmos_tables.delete_table_rows(cosmos_tables.CONTAINER_MLCONFIG, ACTIVE_MODEL_TABLE)
        if model_version_id:
            cosmos_tables.append_table_rows(
                cosmos_tables.CONTAINER_MLCONFIG,
                ACTIVE_MODEL_TABLE,
                [
                    {
                        "id": ACTIVE_MODEL_DOC_ID,
                        "modelVersionId": model_version_id,
                        "lastEditedAt": _utc_now_iso(),
                        "lastEditedBy": user_email,
                    }
                ],
            )
    return load_pending()


# ---------------------------------------------------------------------------
# Backward-compat shim
# ---------------------------------------------------------------------------


def load_pending() -> dict[str, Any]:
    """Return the same shape the old JSON-staged store exposed.

    Several API endpoints (``/admin/ml-config/{kind}``, ``/admin/model-registry``)
    rely on ``lastEditedAt`` / ``lastEditedBy`` from this payload to render the
    "last change by X at Y" banner. With Cosmos write-through there is no
    longer a *pending* concept -- edits are committed immediately -- but we
    keep the field names stable so the front-end doesn't have to change.
    """
    doc = _active_doc() or {}
    return {
        "model_selection": None,   # write-through -> nothing is "pending"
        "feature_engineering": None,
        "action_paths": None,
        "activate_model": doc.get("modelVersionId"),
        "lastEditedAt": doc.get("lastEditedAt"),
        "lastEditedBy": doc.get("lastEditedBy"),
    }


def pending_for_kind(kind: ConfigKind) -> list[dict[str, Any]] | None:
    """Always ``None`` under the Cosmos write-through model.

    The /admin/ml-config endpoints treat ``pending`` and ``committed`` the
    same way now -- ``committed`` is what's in Cosmos. Kept so legacy callers
    don't crash.
    """
    _ = kind
    return None


def pending_active_model() -> str | None:
    return get_active_model()


# ---------------------------------------------------------------------------
# Legacy aliases (callers using the old verb)
# ---------------------------------------------------------------------------


def set_pending_kind(kind: ConfigKind, rows: list[dict[str, Any]] | None, user_email: str) -> dict[str, Any]:
    replace_table_rows(kind, rows, user_email)
    return load_pending()


def set_pending_active_model(model_version_id: str | None, user_email: str) -> dict[str, Any]:
    return set_active_model(model_version_id, user_email)
