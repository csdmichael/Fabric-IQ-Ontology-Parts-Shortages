"""Admin REST surface for the login audit log.

All endpoints are gated by ``require_app_owner`` — only the App Owner role
sees the audit list and dashboard. Mounted under ``/audit`` by ``main.py``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from auth import AuthUser
from users_api import require_app_owner

import audit_store

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/login")
def get_login_audit(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    eventType: str | None = Query(default=None),
    success: bool | None = Query(default=None),
    email: str | None = Query(default=None),
    sinceIso: str | None = Query(default=None),
    _owner: AuthUser = Depends(require_app_owner),
) -> dict[str, Any]:
    """Paginated, filtered list of login audit events. App Owner only."""
    return audit_store.list_events(
        limit=limit,
        offset=offset,
        event_type=eventType,
        success=success,
        email_contains=email,
        since_iso=sinceIso,
    )


@router.get("/login/summary")
def get_login_audit_summary(
    days: int = Query(default=14, ge=1, le=90),
    _owner: AuthUser = Depends(require_app_owner),
) -> dict[str, Any]:
    """Aggregate summary for the Site Visits dashboard."""
    return audit_store.summarize_events(days=days)


@router.post("/login/flush")
def post_flush_audit(_owner: AuthUser = Depends(require_app_owner)) -> dict[str, Any]:
    """Report the Cosmos audit backend status and the in-memory buffer depth."""
    return audit_store.flush_memory_buffer()
