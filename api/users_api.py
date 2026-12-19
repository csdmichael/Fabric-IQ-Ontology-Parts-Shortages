"""FastAPI router for user directory management and role lookup.

Endpoints
---------
``GET    /users``             — app-owner only — list all users.
``POST   /users``             — app-owner only — create a user.
``PUT    /users/{email}``     — app-owner only — update a user.
``DELETE /users/{email}``     — app-owner only — delete a user.
``POST   /users/seed``        — app-owner only — re-run idempotent seed.
``GET    /users/me``          — any authenticated — current caller's directory
                                record (or a derived record if not yet in the
                                directory). The ``role`` field on the response
                                drives the UI's role-based access control.

Role assignment rules
---------------------
- ``app_owner``     — full access to every section of the website and Users maintenance.
- ``admin``         — full access to every section except Users maintenance.
- ``business_user`` — business operations (cockpit, BI, agents) only.
- ``it_user``       — documentation + IT/admin operations (no business pages).
- ``read_only``     — guest read-only access across business/docs/admin views
                       (never Cosmos DB browser or any admin-gated API route).

When the caller's email is NOT in the directory:
- internal users (Entra ID) get a derived ``business_user`` role.
- external users (email OTP) get a derived ``business_user`` role.
The UI surfaces a 'Limited access' indicator until an app owner assigns the user
a role via the Admin → Users page.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import UTC, datetime
from pathlib import Path as SysPath
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, EmailStr, Field

from auth import AuthUser, get_current_user
from users_store import (
    ALLOWED_ROLES,
    create_user,
    delete_user,
    ensure_seed_users,
    get_user_by_email,
    last_cosmos_error,
    list_users,
    storage_backend,
    update_user,
)

logger = logging.getLogger("fabriciq.users.api")

router = APIRouter(prefix="/users", tags=["users"])


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    provider: str
    createdAt: str
    updatedAt: str


class UserCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    email: EmailStr
    role: str = Field(..., description="One of: app_owner, admin, business_user, it_user, read_only")
    provider: str = Field(default="entra-id")


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    role: str | None = None
    provider: str | None = None


class UserMeResponse(BaseModel):
    email: str
    name: str
    role: str
    provider: str
    isInternal: bool
    inDirectory: bool
    sections: list[str]


class SeedSummary(BaseModel):
    backend: str
    createdCount: int
    skippedCount: int
    resetCount: int = 0
    promotedCount: int = 0
    errorCount: int
    created: list[str]
    skipped: list[str]
    reset: list[str] = []
    promoted: list[str] = []
    errors: list[dict[str, str]]
    timestamp: str


class RoleMigrationRequest(BaseModel):
    targetRole: str = Field(..., description="Target role: app_owner or admin")
    reason: str | None = Field(default=None, max_length=400)


class RoleMigrationResponse(BaseModel):
    email: str
    previousRole: str
    newRole: str
    auditId: str
    changedBy: str
    changedAtUtc: str


class RoleAuditEntry(BaseModel):
    auditId: str
    email: str
    name: str
    previousRole: str
    newRole: str
    reason: str
    changedBy: str
    changedAtUtc: str


# ---------------------------------------------------------------------------
# Role helpers
# ---------------------------------------------------------------------------


# Section catalog used by the UI. The API publishes this so the UI can derive
# allowed routes from the role without duplicating logic on both sides.
#
# Sections:
#   business     - Business & Operations dashboards.
#   docs         - System Design & Documentation portal.
#   admin        - IT/Admin Operations portal (everything except user maint.
#                  and Cosmos DB direct table browser).
#   users_admin  - User directory maintenance (app_owner only).
#   cosmos_admin - Direct Cosmos DB table browser (app_owner + admin only).
SECTIONS_BY_ROLE: dict[str, list[str]] = {
    "app_owner": ["business", "docs", "admin", "users_admin", "cosmos_admin"],
    "admin": ["business", "docs", "admin", "cosmos_admin"],
    "business_user": ["business"],
    "it_user": ["docs", "admin"],
    "read_only": ["business", "docs", "admin"],
}


def role_sections(role: str) -> list[str]:
    return list(SECTIONS_BY_ROLE.get(role, []))


_ROLE_AUDIT_LOCK = threading.Lock()


def _resolve_repo_root() -> SysPath:
    here = SysPath(__file__).resolve()
    env_root = os.getenv("FABRICIQ_DATA_ROOT", "").strip()
    if env_root:
        return SysPath(env_root).resolve()
    if here.parent.name == "api":
        return here.parents[1]
    return here.parent


def _role_audit_store_path() -> SysPath:
    return _resolve_repo_root() / "api" / "data" / "users-role-audit-log.json"


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _read_role_audit() -> list[dict[str, Any]]:
    path = _role_audit_store_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
    except (OSError, json.JSONDecodeError):
        return []
    return []


def _write_role_audit(entries: list[dict[str, Any]]) -> None:
    path = _role_audit_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def _is_guest(user: AuthUser) -> bool:
    """The shared public guest identity must never satisfy a privileged gate."""
    return user.provider == "guest" or user.sub.startswith("guest:")


def _require_admin(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    """Dependency that allows admin and app-owner callers.

    App Owner is the highest role and implicitly satisfies every admin-gated
    operation in the site (ML Configuration, agent status, Cosmos browser,
    etc.). Bootstrap exception: when the directory is empty, any authenticated
    non-guest caller is allowed so the first admin/app-owner can be seeded.
    """
    if _is_guest(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator role is required for this operation.",
        )

    directory_empty = not list_users()
    if directory_empty:
        return user

    record = get_user_by_email(user.email)
    role = (record or {}).get("role", "")
    if role in ("admin", "app_owner"):
        return user

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Administrator role is required for this operation.",
    )


def _require_app_owner(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    """Dependency that allows only app-owner callers for user maintenance."""
    if _is_guest(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="App Owner role is required for user maintenance operations.",
        )

    directory_empty = not list_users()
    if directory_empty:
        return user

    record = get_user_by_email(user.email)
    role = (record or {}).get("role", "")
    if role == "app_owner":
        return user

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="App Owner role is required for user maintenance operations.",
    )


def require_admin(user: AuthUser = Depends(_require_admin)) -> AuthUser:
    """Public alias so other routers can re-export the admin dependency."""
    return user


def require_app_owner(user: AuthUser = Depends(_require_app_owner)) -> AuthUser:
    """Public alias so other routers can re-export the app-owner dependency."""
    return user


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/roles", response_model=list[str])
def list_roles() -> list[str]:
    """Public list of allowed role identifiers. Used by the UI role picker."""
    return list(ALLOWED_ROLES)


@router.get("/me", response_model=UserMeResponse)
def get_me(user: AuthUser = Depends(get_current_user)) -> UserMeResponse:
    """Return the caller's directory record (or a derived stub).

    Policy: any user whose email domain matches the SSO tenant's internal
    domains (``internalDomains`` in ``auth.config.json``) is treated as an
    App Owner regardless of what the directory says. This ensures that
    everyone signing in via Entra SSO from the configured tenant has full
    site access, even if Cosmos has not been re-seeded yet.
    """
    record = get_user_by_email(user.email)
    effective_role = (record or {}).get("role") if record else None
    if user.isInternal:
        effective_role = "app_owner"
    if record is not None:
        role = effective_role or record["role"]
        return UserMeResponse(
            email=record["email"],
            name=record.get("name") or user.name,
            role=role,
            provider=record.get("provider") or user.provider,
            isInternal=user.isInternal,
            inDirectory=True,
            sections=role_sections(role),
        )
    # No directory record yet. Internal SSO users default to app_owner; all
    # other (external / OTP) callers default to admin until an app owner
    # explicitly assigns them a narrower role via the Users admin page.
    default_role = effective_role or "admin"
    return UserMeResponse(
        email=user.email,
        name=user.name or user.email,
        role=default_role,
        provider=user.provider,
        isInternal=user.isInternal,
        inDirectory=False,
        sections=role_sections(default_role),
    )


@router.get("", response_model=list[UserResponse])
def get_users(_owner: AuthUser = Depends(_require_app_owner)) -> list[UserResponse]:
    records = list_users()
    return [UserResponse(**_coerce_record(r)) for r in records]


@router.get("/storage-info")
def get_storage_info(_owner: AuthUser = Depends(_require_app_owner)) -> dict[str, Any]:
    """Diagnostic endpoint that reports which backend is active."""
    return {
        "backend": storage_backend(),
        "cosmosError": last_cosmos_error(),
        "userCount": len(list_users()),
    }


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def post_user(body: UserCreate, _owner: AuthUser = Depends(_require_app_owner)) -> UserResponse:
    try:
        record = create_user(
            name=body.name,
            email=body.email,
            role=body.role,
            provider=body.provider,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except Exception as exc:
        # Cosmos may raise CosmosResourceExistsError, etc.
        if exc.__class__.__name__ == "CosmosResourceExistsError":
            raise HTTPException(status.HTTP_409_CONFLICT, "User already exists.") from exc
        logger.exception("create_user failed: %s", exc)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to create user.") from exc
    return UserResponse(**_coerce_record(record))


@router.put("/{email}", response_model=UserResponse)
def put_user(
    body: UserUpdate,
    email: str = Path(..., min_length=3),
    _owner: AuthUser = Depends(_require_app_owner),
) -> UserResponse:
    try:
        record = update_user(
            email=email,
            name=body.name,
            role=body.role,
            provider=body.provider,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    return UserResponse(**_coerce_record(record))


# NOTE: No `-> None` return annotation here. With `from __future__ import
# annotations`, FastAPI 0.115+ resolves `-> None` to the truthy `NoneType`
# class and treats it as a response_model, which then trips the
# `is_body_allowed_for_status_code` assertion for status 204 and crashes the
# entire ASGI worker on import (exit code 3, container 503 on App Service).
@router.delete("/{email}", status_code=status.HTTP_204_NO_CONTENT)
def remove_user(
    email: str = Path(..., min_length=3),
    _owner: AuthUser = Depends(_require_app_owner),
):
    removed = delete_user(email)
    if not removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")


@router.post("/seed", response_model=SeedSummary)
def seed_users(_owner: AuthUser = Depends(_require_app_owner)) -> SeedSummary:
    summary = ensure_seed_users()
    return SeedSummary(**summary)


@router.post("/{email}/migrate-role", response_model=RoleMigrationResponse)
def migrate_role(
    body: RoleMigrationRequest,
    email: str = Path(..., min_length=3),
    owner: AuthUser = Depends(_require_app_owner),
) -> RoleMigrationResponse:
    target = body.targetRole.strip().lower().replace("-", "_")
    if target not in {"app_owner", "admin"}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "targetRole must be 'app_owner' or 'admin'.")

    existing = get_user_by_email(email)
    if existing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")

    current_role = str(existing.get("role", "")).strip().lower()
    if current_role not in {"app_owner", "admin"}:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Role migration is only supported between app_owner and admin.",
        )
    if current_role == target:
        raise HTTPException(status.HTTP_409_CONFLICT, f"User is already '{target}'.")

    if current_role == "app_owner" and target == "admin":
        app_owner_count = sum(
            1 for item in list_users() if str(item.get("role", "")).strip().lower() == "app_owner"
        )
        if app_owner_count <= 1:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Cannot demote the last remaining app owner.",
            )

    updated = update_user(email=email, role=target)
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")

    changed_at = _utc_now_iso()
    audit_row = {
        "auditId": uuid4().hex,
        "email": str(updated.get("email", "")).lower(),
        "name": str(updated.get("name", "")),
        "previousRole": current_role,
        "newRole": target,
        "reason": (body.reason or f"One-click migration by {owner.email}").strip(),
        "changedBy": owner.email,
        "changedAtUtc": changed_at,
    }
    with _ROLE_AUDIT_LOCK:
        entries = _read_role_audit()
        entries.insert(0, audit_row)
        if len(entries) > 5000:
            entries = entries[:5000]
        _write_role_audit(entries)

    return RoleMigrationResponse(
        email=audit_row["email"],
        previousRole=audit_row["previousRole"],
        newRole=audit_row["newRole"],
        auditId=audit_row["auditId"],
        changedBy=audit_row["changedBy"],
        changedAtUtc=audit_row["changedAtUtc"],
    )


@router.get("/role-audit", response_model=list[RoleAuditEntry])
def get_role_audit(
    limit: int = 100,
    _owner: AuthUser = Depends(_require_app_owner),
) -> list[RoleAuditEntry]:
    safe_limit = min(500, max(1, limit))
    entries = _read_role_audit()[:safe_limit]
    return [RoleAuditEntry(**entry) for entry in entries]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _coerce_record(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(record.get("id", "")),
        "email": str(record.get("email", "")),
        "name": str(record.get("name", "")),
        "role": str(record.get("role", "business_user")),
        "provider": str(record.get("provider", "unknown")),
        "createdAt": str(record.get("createdAt", "")),
        "updatedAt": str(record.get("updatedAt", "")),
    }
