"""Login audit log storage.

Captures every step of the sign-in flow (entering email, requesting/verifying
an OTP, signing in with Entra ID) with a success/failure outcome. Used by the
Admin Operations > Login Audit page and the Site Visits dashboard.

Storage strategy
----------------
* Primary store: append-only JSON ring buffer at
  ``api/data/login-audit-log.json``. Bounded to ``_MAX_LOCAL_ENTRIES`` so the
  file never grows without limit. Acceptable for a single-instance App Service
  deployment (already used by the OTP store).
* Mirror to OneLake Delta table ``audit.login_audit_log`` when the env vars
  ``FABRIC_AUDIT_ONELAKE_ENABLED=1`` plus ``FABRIC_AUDIT_WORKSPACE_ID`` and
  ``FABRIC_AUDIT_LAKEHOUSE_ID`` are set. Writes are best-effort: failures are
  logged and never break the auth path. Run ``scripts/ensure_audit_table.py``
  once per workspace to pre-create the Delta table so it appears in the
  Data Sources → OneLake Tables page ("System" filter) even before the
  first sign-in event.

Public surface
--------------
``record_login_event`` is the only call site exposed to the auth router. It
captures common request metadata (client IP, user agent) and persists the
entry. ``list_events`` / ``summarize_events`` power the admin endpoints.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from fastapi import Request

logger = logging.getLogger("fabriciq.audit")
logger.setLevel(logging.INFO)


_MAX_LOCAL_ENTRIES = 5000
_STORE_LOCK = threading.Lock()
_ONELAKE_BUFFER_LOCK = threading.Lock()
_ONELAKE_BUFFER: list[dict[str, Any]] = []
_ONELAKE_FLUSH_THRESHOLD = 25


# Canonical event identifiers — keep stable; UI filters / dashboards key off these.
EVENT_EMAIL_ENTERED = "email_entered"
EVENT_OTP_REQUESTED = "otp_requested"
EVENT_OTP_VERIFIED = "otp_verified"
EVENT_ENTRA_SIGNIN = "entra_signin"
EVENT_ALLOWLIST_DENIED = "allowlist_denied"
EVENT_SIGNIN_FAILED = "signin_failed"

ALL_EVENT_TYPES: tuple[str, ...] = (
    EVENT_EMAIL_ENTERED,
    EVENT_OTP_REQUESTED,
    EVENT_OTP_VERIFIED,
    EVENT_ENTRA_SIGNIN,
    EVENT_ALLOWLIST_DENIED,
    EVENT_SIGNIN_FAILED,
)


def _resolve_repo_root() -> Path:
    here = Path(__file__).resolve()
    env_root = os.getenv("FABRICIQ_DATA_ROOT", "").strip()
    if env_root:
        return Path(env_root).resolve()
    if here.parent.name == "api":
        return here.parents[1]
    return here.parent


def _store_path() -> Path:
    return _resolve_repo_root() / "api" / "data" / "login-audit-log.json"


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class AuditEvent:
    eventId: str
    eventType: str
    occurredAtUtc: str
    email: str
    provider: str
    success: bool
    message: str
    clientIp: str
    userAgent: str
    sessionHint: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _client_ip(request: Request | None) -> str:
    if request is None:
        return ""
    forwarded = request.headers.get("x-forwarded-for", "") if request else ""
    if forwarded:
        # First entry is the original client per RFC 7239.
        return forwarded.split(",")[0].strip()
    client = request.client
    return client.host if client else ""


def _user_agent(request: Request | None) -> str:
    if request is None:
        return ""
    return (request.headers.get("user-agent", "") or "")[:256]


def _session_hint(email: str, request: Request | None) -> str:
    """Stable per-(email, day, ip) hint to help bucket repeat events."""
    day = datetime.now(UTC).strftime("%Y%m%d")
    ip = _client_ip(request)
    return f"{(email or '').lower()}|{day}|{ip}"


def _read_local() -> list[dict[str, Any]]:
    path = _store_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [e for e in data if isinstance(e, dict)]
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to read login audit log %s: %s", path, exc)
    return []


def _write_local(entries: list[dict[str, Any]]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(entries[-_MAX_LOCAL_ENTRIES:], indent=2), encoding="utf-8")
    tmp.replace(path)


def record_login_event(
    *,
    event_type: str,
    email: str,
    provider: str,
    success: bool,
    message: str = "",
    request: Request | None = None,
) -> AuditEvent:
    """Persist a single audit event. Never raises."""
    try:
        event = AuditEvent(
            eventId=str(uuid.uuid4()),
            eventType=event_type,
            occurredAtUtc=_utc_now_iso(),
            email=(email or "").strip().lower(),
            provider=(provider or "").strip().lower() or "unknown",
            success=bool(success),
            message=(message or "")[:512],
            clientIp=_client_ip(request),
            userAgent=_user_agent(request),
            sessionHint=_session_hint(email, request),
        )
        with _STORE_LOCK:
            entries = _read_local()
            entries.append(event.to_dict())
            _write_local(entries)
        # Best-effort mirror to OneLake (buffered).
        _enqueue_for_onelake(event.to_dict())
        return event
    except Exception as exc:  # pragma: no cover - audit must never break auth
        logger.warning("Failed to record audit event %s for %s: %s", event_type, email, exc)
        # Fallback empty event so callers can chain freely.
        return AuditEvent(
            eventId="",
            eventType=event_type,
            occurredAtUtc=_utc_now_iso(),
            email=email,
            provider=provider,
            success=success,
            message=message,
            clientIp="",
            userAgent="",
            sessionHint="",
        )


# ---------------------------------------------------------------------------
# Listing / summarisation for the admin UI
# ---------------------------------------------------------------------------


def list_events(
    *,
    limit: int = 100,
    offset: int = 0,
    event_type: str | None = None,
    success: bool | None = None,
    email_contains: str | None = None,
    since_iso: str | None = None,
) -> dict[str, Any]:
    """Return a paginated, filtered slice of audit events (newest first)."""
    entries = sorted(_read_local(), key=lambda e: e.get("occurredAtUtc", ""), reverse=True)

    needle = (email_contains or "").strip().lower()
    since_dt: datetime | None = None
    if since_iso:
        try:
            since_dt = datetime.fromisoformat(since_iso.replace("Z", "+00:00"))
        except ValueError:
            since_dt = None

    def _matches(entry: dict[str, Any]) -> bool:
        if event_type and entry.get("eventType") != event_type:
            return False
        if success is not None and bool(entry.get("success")) != success:
            return False
        if needle and needle not in (entry.get("email") or "").lower():
            return False
        if since_dt is not None:
            try:
                ts = datetime.fromisoformat(
                    (entry.get("occurredAtUtc") or "").replace("Z", "+00:00")
                )
            except ValueError:
                return False
            if ts < since_dt:
                return False
        return True

    filtered = [e for e in entries if _matches(e)]
    total = len(filtered)
    safe_limit = max(1, min(500, int(limit or 100)))
    safe_offset = max(0, int(offset or 0))
    page = filtered[safe_offset : safe_offset + safe_limit]
    return {
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "items": page,
    }


def summarize_events(*, days: int = 14) -> dict[str, Any]:
    """Aggregate the last ``days`` days of events for the dashboard."""
    entries = _read_local()
    horizon = datetime.now(UTC) - timedelta(days=max(1, min(90, int(days or 14))))

    def _parse_ts(value: str) -> datetime | None:
        try:
            return datetime.fromisoformat((value or "").replace("Z", "+00:00"))
        except ValueError:
            return None

    recent = []
    for e in entries:
        ts = _parse_ts(e.get("occurredAtUtc", ""))
        if ts and ts >= horizon:
            recent.append((ts, e))

    by_day: dict[str, dict[str, int]] = {}
    by_event: dict[str, dict[str, int]] = {}
    by_provider: dict[str, dict[str, int]] = {}
    unique_emails: set[str] = set()
    success_total = 0
    failure_total = 0

    for ts, entry in recent:
        day_key = ts.strftime("%Y-%m-%d")
        outcome = "success" if entry.get("success") else "failure"
        bucket = by_day.setdefault(day_key, {"success": 0, "failure": 0})
        bucket[outcome] += 1
        ev = by_event.setdefault(
            entry.get("eventType", "unknown"), {"success": 0, "failure": 0}
        )
        ev[outcome] += 1
        pv = by_provider.setdefault(
            entry.get("provider", "unknown"), {"success": 0, "failure": 0}
        )
        pv[outcome] += 1
        if entry.get("email"):
            unique_emails.add(entry["email"])
        if entry.get("success"):
            success_total += 1
        else:
            failure_total += 1

    daily = [
        {"day": day, "success": data["success"], "failure": data["failure"]}
        for day, data in sorted(by_day.items())
    ]

    return {
        "windowDays": max(1, min(90, int(days or 14))),
        "successTotal": success_total,
        "failureTotal": failure_total,
        "uniqueEmails": len(unique_emails),
        "totalEvents": success_total + failure_total,
        "daily": daily,
        "byEventType": [
            {"eventType": k, "success": v["success"], "failure": v["failure"]}
            for k, v in sorted(by_event.items())
        ],
        "byProvider": [
            {"provider": k, "success": v["success"], "failure": v["failure"]}
            for k, v in sorted(by_provider.items())
        ],
    }


# ---------------------------------------------------------------------------
# Best-effort OneLake mirror (Delta table audit.login_audit_log)
# ---------------------------------------------------------------------------


def _onelake_enabled() -> bool:
    return os.getenv("FABRIC_AUDIT_ONELAKE_ENABLED", "0").strip() == "1"


def _enqueue_for_onelake(entry: dict[str, Any]) -> None:
    if not _onelake_enabled():
        return
    with _ONELAKE_BUFFER_LOCK:
        _ONELAKE_BUFFER.append(entry)
        size = len(_ONELAKE_BUFFER)
    if size >= _ONELAKE_FLUSH_THRESHOLD:
        # Flush on a background thread so the auth path never blocks on a
        # remote storage call.
        threading.Thread(target=flush_onelake_buffer, name="audit-onelake-flush", daemon=True).start()


def flush_onelake_buffer() -> dict[str, Any]:
    """Append the in-memory audit buffer to the OneLake Delta table.

    Returns a small status dict ``{flushed: int, error: str|None}``. Safe to
    call from any thread; never raises.
    """
    if not _onelake_enabled():
        return {"flushed": 0, "error": "disabled"}
    with _ONELAKE_BUFFER_LOCK:
        if not _ONELAKE_BUFFER:
            return {"flushed": 0, "error": None}
        pending = list(_ONELAKE_BUFFER)
        _ONELAKE_BUFFER.clear()

    workspace_id = os.getenv("FABRIC_AUDIT_WORKSPACE_ID", "").strip()
    lakehouse_id = os.getenv("FABRIC_AUDIT_LAKEHOUSE_ID", "").strip()
    # Physical table is namespaced ``audit.login_audit_log`` (matches the
    # mlcfg.* / mlout.* convention used elsewhere in the lakehouse). The
    # OneLake Tables admin page surfaces it under the new "System" category.
    table_name = os.getenv("FABRIC_AUDIT_TABLE_NAME", "audit.login_audit_log").strip()
    if not workspace_id or not lakehouse_id:
        logger.warning(
            "OneLake audit mirror enabled but FABRIC_AUDIT_WORKSPACE_ID / "
            "FABRIC_AUDIT_LAKEHOUSE_ID not set. Dropping %d buffered events.",
            len(pending),
        )
        return {"flushed": 0, "error": "missing workspace/lakehouse id"}

    try:
        from azure.identity import DefaultAzureCredential
        from deltalake import write_deltalake
        import pyarrow as pa
    except ImportError as exc:
        logger.warning(
            "deltalake/pyarrow not installed; cannot mirror %d audit events. %s",
            len(pending),
            exc,
        )
        return {"flushed": 0, "error": "deltalake not installed"}

    try:
        cred = DefaultAzureCredential()
        token = cred.get_token("https://storage.azure.com/.default").token
        uri = (
            f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/"
            f"{lakehouse_id}/Tables/{table_name}"
        )
        storage_options = {
            "bearer_token": token,
            "use_fabric_endpoint": "true",
        }
        arrow_table = pa.Table.from_pylist(pending)
        write_deltalake(uri, arrow_table, mode="append", storage_options=storage_options)
        logger.info("Flushed %d audit events to OneLake table %s.", len(pending), table_name)
        return {"flushed": len(pending), "error": None}
    except Exception as exc:  # pragma: no cover - remote failure mode
        logger.warning("OneLake audit flush failed (%d events dropped): %s", len(pending), exc)
        return {"flushed": 0, "error": str(exc)}


def iter_local_events() -> Iterable[dict[str, Any]]:
    """Generator over local audit entries — used by tests / debug tooling."""
    yield from _read_local()
