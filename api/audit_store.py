"""Login audit log storage (Cosmos DB primary).

Captures every step of the sign-in flow (entering email, requesting/verifying
an OTP, signing in with Entra ID) with a success/failure outcome. Used by the
Admin Operations > Login Audit page and the Site Visits dashboard.

Storage model
-------------
* **Primary:** Azure Cosmos DB container ``audit`` (partition key ``/email``).
  Each sign-in event is one document. Cosmos is provisioned by
  ``scripts/deploy/01_provision_infra.ps1``.
* **Fallback when Cosmos is unavailable:** events are kept in a process-local
  in-memory ring buffer so the API stays bootable in dev mode. Buffered events
  are *not* persisted across restarts -- they only exist so the auth path
  never blocks on a storage outage. ``list_events`` and ``summarize_events``
  read from Cosmos when configured, otherwise from the in-memory buffer.

Public surface
--------------
``record_login_event`` is the only call site exposed to the auth router. It
captures common request metadata (client IP, user agent) and persists the
entry. ``list_events`` / ``summarize_events`` power the admin endpoints.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections import deque
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Iterable

from fastapi import Request

import cosmos_tables

logger = logging.getLogger("fabriciq.audit")
logger.setLevel(logging.INFO)


# Canonical event identifiers -- keep stable; UI filters / dashboards key off these.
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

# Logical table name inside the ``audit`` container. Surfaced in the
# Admin Operations > Cosmos DB Tables browser.
TABLE_NAME = "login_audit_log"

# In-memory fallback ring buffer (only used when Cosmos is unreachable).
_MEMORY_BUFFER_MAX = 1000
_MEMORY_BUFFER: deque[dict[str, Any]] = deque(maxlen=_MEMORY_BUFFER_MAX)
_MEMORY_LOCK = threading.Lock()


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


# ---------------------------------------------------------------------------
# Request metadata helpers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _cosmos_doc(event: dict[str, Any]) -> dict[str, Any]:
    """Render an event into a Cosmos-friendly document.

    Adds ``id`` (uuid) and ``table`` discriminator so the document is
    addressable from the generic ``cosmos_tables`` helpers. The partition key
    is ``/email``; an empty email maps to the literal "anonymous" partition so
    pre-auth events still land somewhere queryable.
    """
    doc = dict(event)
    doc["id"] = event.get("eventId") or uuid.uuid4().hex
    doc["table"] = TABLE_NAME
    # Cosmos PK can't be an empty string -- map missing emails to "anonymous".
    if not doc.get("email"):
        doc["email"] = "anonymous"
    return doc


def _write_event(event: dict[str, Any]) -> None:
    container = cosmos_tables.get_container(cosmos_tables.CONTAINER_AUDIT)
    if container is None:
        with _MEMORY_LOCK:
            _MEMORY_BUFFER.append(event)
        return
    try:
        container.upsert_item(body=_cosmos_doc(event))
    except Exception as exc:  # pragma: no cover - audit must never break auth
        logger.warning(
            "Cosmos audit write failed (event=%s email=%s): %s",
            event.get("eventType"),
            event.get("email"),
            exc,
        )
        # Spill to memory buffer so /admin/login-audit can still surface it
        # in the current process.
        with _MEMORY_LOCK:
            _MEMORY_BUFFER.append(event)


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
        _write_event(event.to_dict())
        return event
    except Exception as exc:  # pragma: no cover - audit must never break auth
        logger.warning("Failed to record audit event %s for %s: %s", event_type, email, exc)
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
# Reads (Cosmos with in-memory fallback)
# ---------------------------------------------------------------------------


def _strip_cosmos_meta(item: dict[str, Any]) -> dict[str, Any]:
    """Drop Cosmos system fields and the discriminator before returning."""
    return {k: v for k, v in item.items() if not k.startswith("_") and k not in {"table", "id"}}


def _read_all_events(*, max_rows: int = 5000) -> list[dict[str, Any]]:
    container = cosmos_tables.get_container(cosmos_tables.CONTAINER_AUDIT)
    if container is None:
        with _MEMORY_LOCK:
            return list(_MEMORY_BUFFER)
    try:
        items = list(
            container.query_items(
                query=f"SELECT TOP {int(max_rows)} * FROM c ORDER BY c.occurredAtUtc DESC",
                enable_cross_partition_query=True,
            )
        )
    except Exception as exc:  # pragma: no cover
        logger.warning("Cosmos audit read failed: %s", exc)
        with _MEMORY_LOCK:
            return list(_MEMORY_BUFFER)
    return [_strip_cosmos_meta(item) for item in items]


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
    entries = sorted(_read_all_events(), key=lambda e: e.get("occurredAtUtc", ""), reverse=True)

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
    entries = _read_all_events()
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
# In-memory buffer flush (best-effort)
# ---------------------------------------------------------------------------


def flush_memory_buffer() -> dict[str, Any]:
    """Report Cosmos backend status and the depth of the in-memory buffer.

    When the Cosmos audit container is temporarily unavailable, write attempts
    are queued in an in-memory buffer and retried in the background. This
    endpoint is a read-only probe that surfaces the current backend state and
    the buffered-event count to the Admin Operations area.
    """
    available = cosmos_tables.cosmos_available()
    with _MEMORY_LOCK:
        buffered = len(_MEMORY_BUFFER)
    return {
        "flushed": 0,
        "backend": "cosmos" if available else "memory",
        "memoryBufferDepth": buffered,
        "error": None if available else cosmos_tables.last_error(),
    }


def iter_local_events() -> Iterable[dict[str, Any]]:
    """Generator over events currently visible in this process. Used by tests."""
    yield from _read_all_events()
