"""Staged ML-config edits store.

The OneLake Lakehouse SQL endpoint we read from is read-only, so admin edits
to ``mlcfg.ml_config_model_selection``, ``mlcfg.ml_config_feature_engineering``,
``mlcfg.ml_config_action_paths`` and the active-model selector cannot be
written back synchronously. Instead the API stages the desired state in a
local JSON file. A Fabric notebook (``fabric/notebooks/ml_config.py``) is
expected to pick up the pending payload on its next scheduled run, merge it
into the Delta tables, and then clear the pending entry it consumed.

The file format is intentionally simple so the notebook side can read it with
``json.load``:

.. code-block:: json

    {
      "model_selection":     [ { ...row... }, ... ] | null,
      "feature_engineering": [ { ...row... }, ... ] | null,
      "action_paths":        [ { ...row... }, ... ] | null,
      "activate_model":      "20260521T231556Z-..." | null,
      "lastEditedAt":        "2026-05-21T22:00:00Z",
      "lastEditedBy":        "user@example.com"
    }

``null`` (or a missing key) means "no pending change for this kind".
"""

from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

PendingKind = Literal["model_selection", "feature_engineering", "action_paths"]

_VALID_KINDS: tuple[PendingKind, ...] = (
    "model_selection",
    "feature_engineering",
    "action_paths",
)

_HERE = Path(__file__).resolve()
_ENV_ROOT = os.getenv("FABRICIQ_DATA_ROOT", "").strip()
if _ENV_ROOT:
    _ROOT = Path(_ENV_ROOT).resolve()
elif _HERE.parent.name == "api":
    _ROOT = _HERE.parents[1]
else:
    _ROOT = _HERE.parent

PENDING_FILE = _ROOT / "api" / "data" / "ml-config-pending.json"

_LOCK = threading.Lock()


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _empty_payload() -> dict[str, Any]:
    return {
        "model_selection": None,
        "feature_engineering": None,
        "action_paths": None,
        "activate_model": None,
        "lastEditedAt": None,
        "lastEditedBy": None,
    }


def load_pending() -> dict[str, Any]:
    """Return the current pending payload (empty skeleton when missing/corrupt)."""
    if not PENDING_FILE.exists():
        return _empty_payload()
    try:
        raw = json.loads(PENDING_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_payload()
    if not isinstance(raw, dict):
        return _empty_payload()
    payload = _empty_payload()
    payload.update({k: raw.get(k) for k in payload.keys() if k in raw})
    return payload


def _atomic_write(payload: dict[str, Any]) -> None:
    PENDING_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PENDING_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(PENDING_FILE)


def set_pending_kind(kind: PendingKind, rows: list[dict[str, Any]] | None, user_email: str) -> dict[str, Any]:
    """Replace the pending row set for ``kind``. Pass ``None`` to clear."""
    if kind not in _VALID_KINDS:
        raise ValueError(f"unknown ml-config kind: {kind}")
    with _LOCK:
        payload = load_pending()
        payload[kind] = list(rows) if rows is not None else None
        payload["lastEditedAt"] = _utc_now_iso()
        payload["lastEditedBy"] = user_email
        _atomic_write(payload)
        return payload


def set_pending_active_model(model_version_id: str | None, user_email: str) -> dict[str, Any]:
    """Stage a new active-model selection. Pass ``None`` to clear."""
    with _LOCK:
        payload = load_pending()
        payload["activate_model"] = model_version_id
        payload["lastEditedAt"] = _utc_now_iso()
        payload["lastEditedBy"] = user_email
        _atomic_write(payload)
        return payload


def pending_for_kind(kind: PendingKind) -> list[dict[str, Any]] | None:
    if kind not in _VALID_KINDS:
        return None
    payload = load_pending()
    value = payload.get(kind)
    if value is None:
        return None
    if isinstance(value, list):
        return list(value)
    return None


def pending_active_model() -> str | None:
    value = load_pending().get("activate_model")
    return str(value) if value else None
