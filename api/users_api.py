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

When the caller's email is NOT in the directory:
- internal users (Entra ID) get a derived ``business_user`` role.
- external users (email OTP) get a derived ``business_user`` role.
The UI surfaces a 'Limited access' indicator until an app owner assigns the user
a role via the Admin → Users page.
"""

from __future__ import annotations

import logging
from typing import Any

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
    role: str = Field(..., description="One of: app_owner, admin, business_user, it_user")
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
    errorCount: int
    created: list[str]
    skipped: list[str]
    errors: list[dict[str, str]]
    timestamp: str


# ---------------------------------------------------------------------------
# Role helpers
# ---------------------------------------------------------------------------


# Section catalog used by the UI. The API publishes this so the UI can derive
# allowed routes from the role without duplicating logic on both sides.
SECTIONS_BY_ROLE: dict[str, list[str]] = {
    "app_owner": ["business", "docs", "admin", "users_admin"],
    "admin": ["business", "docs", "admin"],
    "business_user": ["business"],
    "it_user": ["docs", "admin"],
}


def role_sections(role: str) -> list[str]:
    return list(SECTIONS_BY_ROLE.get(role, []))


def _require_admin(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    """Dependency that allows only admin callers."""
    # Look up the caller's directory record. Bootstrap exception: when the
    # directory is empty (no users at all) we allow any authenticated caller
    # to seed/populate so the first admin can be assigned without a chicken-
    # and-egg lockout. Once at least one user exists, admin role is required.
    directory_empty = not list_users()
    if directory_empty:
        return user

    record = get_user_by_email(user.email)
    role = (record or {}).get("role", "")
    if role == "admin":
        return user

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Administrator role is required for this operation.",
    )


def _require_app_owner(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    """Dependency that allows only app-owner callers for user maintenance."""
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
    """Return the caller's directory record (or a derived stub)."""
    record = get_user_by_email(user.email)
    if record is not None:
        return UserMeResponse(
            email=record["email"],
            name=record.get("name") or user.name,
            role=record["role"],
            provider=record.get("provider") or user.provider,
            isInternal=user.isInternal,
            inDirectory=True,
            sections=role_sections(record["role"]),
        )
    # No directory record yet — derive a baseline.
    default_role = "business_user"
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
