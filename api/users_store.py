"""User directory storage for Fabric IQ.

Stores user records with role assignments in Azure Cosmos DB (SQL API). Falls
back to a JSON file under api/data/users-store.json when Cosmos is not
configured (local dev / pre-provision state).

Roles
-----
- app_owner     : full access to all sections + users maintenance.
- admin         : full access to all sections except users maintenance.
- business_user : access to business operations only.
- it_user       : access to documentation + IT/admin operations (not business).
- read_only     : broad read-only visibility for guest/demo access.

Storage layout
--------------
Cosmos: database = ``fabriciq``, container = ``users``, partition key = ``/email``.
Each document carries: id (uuid), email (lowercase), name, role, provider,
createdAt (ISO-8601 UTC), updatedAt (ISO-8601 UTC).

Configuration (env vars)
------------------------
``AUTH_COSMOS_ENDPOINT``           e.g. ``https://cosmos-fabriciq-demo-01.documents.azure.com:443/``
``AUTH_COSMOS_DATABASE``           default ``fabriciq``
``AUTH_COSMOS_CONTAINER``          default ``users``
``AUTH_COSMOS_CONNECTION_STRING``  full account connection string (alternative to MSI)

When neither endpoint+MSI nor connection string is set the module operates in
file-backed mode for local development. This keeps the rest of the application
functional during bootstrap and tests.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

logger = logging.getLogger("fabriciq.users")

UserRole = Literal["app_owner", "admin", "business_user", "it_user", "read_only"]
ALLOWED_ROLES: tuple[UserRole, ...] = ("app_owner", "admin", "business_user", "it_user", "read_only")

DEFAULT_DATABASE = "fabriciq"
DEFAULT_CONTAINER = "users"
DEFAULT_PARTITION_KEY = "/email"

# Seed users requested at project bootstrap. ``ensure_seed_users()`` enforces
# the following invariant on every call:
#
#   * Seed users below are created if missing and *reset* back to the role
#     listed here if their stored role has drifted.
#   * Every other user in the directory is forced to role ``admin``.
SEED_USERS: tuple[dict[str, str], ...] = (
    {
        "name": "Admin (Demo Tenant)",
        "email": "admin@MngEnvMCAP829495.onmicrosoft.com",
        "role": "app_owner",
        "provider": "entra-id",
    },
    {
        "name": "Michael Yaacoub",
        "email": "myaacoub@microsoft.com",
        "role": "app_owner",
        "provider": "entra-id",
    },
    {
        "name": "Michael Yaacoub",
        "email": "myaacoub@MngEnvMCAP829495.onmicrosoft.com",
        "role": "app_owner",
        "provider": "entra-id",
    },
    {
        "name": "Kenny Bhatia (Lam Research)",
        "email": "Kenny.Bhatia@lamresearch.com",
        "role": "admin",
        "provider": "email-otp",
    },
    {
        "name": "Fabric IQ Guest",
        "email": "guest@fabriciq.local",
        "role": "read_only",
        "provider": "guest",
    },
)


def _load_internal_domains() -> set[str]:
    """Return the lowercased SSO tenant domains from ``auth.config.json``.

    Used by :func:`ensure_seed_users` to promote any directory user whose
    email lives in the configured Entra tenant to ``app_owner``. Falls back
    to the demo tenant if the config can't be read so an empty config never
    silently downgrades the policy.
    """
    try:
        # Deferred to avoid import cycles. Try the flat top-level layout
        # used on App Service first (wwwroot is on sys.path), then the
        # `api.` package layout used during local dev / pytest.
        try:
            import auth as _auth  # type: ignore[no-redef]
        except ImportError:
            from api import auth as _auth  # type: ignore[no-redef]
        cfg = _auth.load_auth_config()
        domains = cfg.get("internalDomains") or []
        cleaned = {str(d).strip().lower() for d in domains if str(d).strip()}
        if cleaned:
            return cleaned
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Could not load internalDomains from auth config: %s", exc)
    return {"mngenvmcap829495.onmicrosoft.com"}


# ---------------------------------------------------------------------------
# Cosmos client (lazy)
# ---------------------------------------------------------------------------


_COSMOS_CLIENT: Any | None = None
_COSMOS_CONTAINER: Any | None = None
_COSMOS_LOCK = threading.Lock()
_COSMOS_LAST_ERROR: str | None = None


def _resolve_repo_root() -> Path:
    here = Path(__file__).resolve()
    env_root = os.getenv("FABRICIQ_DATA_ROOT", "").strip()
    if env_root:
        return Path(env_root).resolve()
    if here.parent.name == "api":
        return here.parents[1]
    return here.parent


def _file_store_path() -> Path:
    override = os.getenv("AUTH_USERS_STORE_PATH", "").strip()
    if override:
        return Path(override).resolve()
    return _resolve_repo_root() / "api" / "data" / "users-store.json"


def _get_container() -> Any | None:
    """Return a Cosmos container client or ``None`` when not configured."""
    global _COSMOS_CLIENT, _COSMOS_CONTAINER, _COSMOS_LAST_ERROR

    if _COSMOS_CONTAINER is not None:
        return _COSMOS_CONTAINER

    endpoint = os.getenv("AUTH_COSMOS_ENDPOINT", "").strip()
    conn_str = os.getenv("AUTH_COSMOS_CONNECTION_STRING", "").strip()
    if not endpoint and not conn_str:
        return None

    with _COSMOS_LOCK:
        if _COSMOS_CONTAINER is not None:
            return _COSMOS_CONTAINER
        try:
            from azure.cosmos import CosmosClient, PartitionKey  # type: ignore[import-not-found]
            from azure.cosmos.exceptions import CosmosResourceExistsError  # type: ignore[import-not-found]
        except ImportError as exc:
            _COSMOS_LAST_ERROR = f"azure-cosmos not installed: {exc}"
            logger.warning("%s — falling back to file-backed user store.", _COSMOS_LAST_ERROR)
            return None

        database_name = os.getenv("AUTH_COSMOS_DATABASE", DEFAULT_DATABASE).strip() or DEFAULT_DATABASE
        container_name = os.getenv("AUTH_COSMOS_CONTAINER", DEFAULT_CONTAINER).strip() or DEFAULT_CONTAINER

        try:
            if conn_str:
                client = CosmosClient.from_connection_string(conn_str)
            else:
                from azure.identity import DefaultAzureCredential  # type: ignore[import-not-found]

                credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
                client = CosmosClient(endpoint, credential=credential)

            database = client.create_database_if_not_exists(id=database_name)
            container = database.create_container_if_not_exists(
                id=container_name,
                partition_key=PartitionKey(path=DEFAULT_PARTITION_KEY),
                offer_throughput=None,
            )
        except CosmosResourceExistsError:
            database = client.get_database_client(database_name)
            container = database.get_container_client(container_name)
        except Exception as exc:  # pragma: no cover - network / auth failure
            _COSMOS_LAST_ERROR = f"Cosmos init failed: {exc}"
            logger.warning("%s — falling back to file-backed user store.", _COSMOS_LAST_ERROR)
            return None

        _COSMOS_CLIENT = client
        _COSMOS_CONTAINER = container
        _COSMOS_LAST_ERROR = None
        logger.info(
            "Connected to Cosmos DB users container: %s/%s",
            database_name,
            container_name,
        )
        return _COSMOS_CONTAINER


def storage_backend() -> str:
    """Return ``"cosmos"`` or ``"file"`` to indicate the active backend."""
    return "cosmos" if _get_container() is not None else "file"


def last_cosmos_error() -> str | None:
    return _COSMOS_LAST_ERROR


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


_FILE_STORE_LOCK = threading.Lock()


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _validate_role(role: str) -> UserRole:
    normalized = role.strip().lower().replace("-", "_")
    if normalized not in ALLOWED_ROLES:
        raise ValueError(
            f"Invalid role '{role}'. Allowed: {', '.join(ALLOWED_ROLES)}"
        )
    return normalized  # type: ignore[return-value]


def _record(
    *,
    name: str,
    email: str,
    role: UserRole,
    provider: str,
    record_id: str | None = None,
    created_at: str | None = None,
    updated_at: str | None = None,
) -> dict[str, Any]:
    now = _utc_now_iso()
    return {
        "id": record_id or uuid4().hex,
        "email": _normalize_email(email),
        "name": name.strip() or _normalize_email(email),
        "role": role,
        "provider": provider.strip().lower() or "unknown",
        "createdAt": created_at or now,
        "updatedAt": updated_at or now,
    }


# ---------------------------------------------------------------------------
# File-backed implementation
# ---------------------------------------------------------------------------


def _read_file_store() -> list[dict[str, Any]]:
    path = _file_store_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [u for u in data if isinstance(u, dict)]
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to read user store %s: %s", path, exc)
    return []


def _write_file_store(records: list[dict[str, Any]]) -> None:
    path = _file_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(records, indent=2), encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def list_users() -> list[dict[str, Any]]:
    container = _get_container()
    if container is not None:
        try:
            items = list(
                container.query_items(
                    query="SELECT * FROM c",
                    enable_cross_partition_query=True,
                )
            )
            return [_strip_cosmos_meta(item) for item in items]
        except Exception as exc:  # pragma: no cover
            logger.error("Cosmos list_users failed: %s — falling back to file store.", exc)
    with _FILE_STORE_LOCK:
        return list(_read_file_store())


def get_user_by_email(email: str) -> dict[str, Any] | None:
    normalized = _normalize_email(email)
    if not normalized:
        return None
    container = _get_container()
    if container is not None:
        try:
            items = list(
                container.query_items(
                    query="SELECT * FROM c WHERE c.email = @email",
                    parameters=[{"name": "@email", "value": normalized}],
                    partition_key=normalized,
                )
            )
            if items:
                return _strip_cosmos_meta(items[0])
            return None
        except Exception as exc:  # pragma: no cover
            logger.error("Cosmos get_user failed for %s: %s", normalized, exc)
    with _FILE_STORE_LOCK:
        for u in _read_file_store():
            if u.get("email", "").lower() == normalized:
                return dict(u)
    return None


def create_user(
    *,
    name: str,
    email: str,
    role: str,
    provider: str = "entra-id",
) -> dict[str, Any]:
    role_v = _validate_role(role)
    record = _record(name=name, email=email, role=role_v, provider=provider)
    container = _get_container()
    if container is not None:
        try:
            container.create_item(body=record)
            return _strip_cosmos_meta(record)
        except Exception as exc:  # pragma: no cover
            # Cosmos may raise CosmosResourceExistsError on duplicate id; bubble up as 409 at the API layer.
            logger.error("Cosmos create_user failed for %s: %s", record["email"], exc)
            raise
    with _FILE_STORE_LOCK:
        records = _read_file_store()
        for u in records:
            if u.get("email", "").lower() == record["email"]:
                raise ValueError(f"User already exists: {record['email']}")
        records.append(record)
        _write_file_store(records)
    return record


def update_user(
    *,
    email: str,
    name: str | None = None,
    role: str | None = None,
    provider: str | None = None,
) -> dict[str, Any] | None:
    normalized = _normalize_email(email)
    role_v = _validate_role(role) if role else None
    container = _get_container()

    existing = get_user_by_email(normalized)
    if existing is None:
        return None
    updated = dict(existing)
    if name is not None:
        updated["name"] = name.strip() or updated["name"]
    if role_v is not None:
        updated["role"] = role_v
    if provider is not None:
        updated["provider"] = provider.strip().lower() or updated["provider"]
    updated["updatedAt"] = _utc_now_iso()

    if container is not None:
        try:
            # Upsert keeps id stable while overwriting mutable fields.
            container.upsert_item(body=updated)
            return _strip_cosmos_meta(updated)
        except Exception as exc:  # pragma: no cover
            logger.error("Cosmos update_user failed for %s: %s", normalized, exc)
            raise
    with _FILE_STORE_LOCK:
        records = _read_file_store()
        for idx, u in enumerate(records):
            if u.get("email", "").lower() == normalized:
                records[idx] = updated
                _write_file_store(records)
                return updated
    return None


def delete_user(email: str) -> bool:
    normalized = _normalize_email(email)
    existing = get_user_by_email(normalized)
    if existing is None:
        return False
    container = _get_container()
    if container is not None:
        try:
            container.delete_item(item=existing["id"], partition_key=normalized)
            return True
        except Exception as exc:  # pragma: no cover
            logger.error("Cosmos delete_user failed for %s: %s", normalized, exc)
            raise
    with _FILE_STORE_LOCK:
        records = _read_file_store()
        new_records = [u for u in records if u.get("email", "").lower() != normalized]
        if len(new_records) == len(records):
            return False
        _write_file_store(new_records)
    return True


def ensure_seed_users() -> dict[str, Any]:
    """Idempotently enforce the role policy in the directory.

    Policy:
      * Seed users (defined in :data:`SEED_USERS`) must always have the role
        they were originally seeded with — if a seed user exists with a
        different role it is reset back to the seeded role.
      * Every other user in the directory is set to ``admin`` (so the only
        non-admin accounts in production are the explicit seed entries).

    Returns a summary describing what changed.
    """
    created: list[str] = []
    skipped: list[str] = []
    reset: list[str] = []
    promoted: list[str] = []
    errors: list[dict[str, str]] = []

    seed_by_email = {_normalize_email(entry["email"]): entry for entry in SEED_USERS}

    # 1) Ensure each seed user exists and has the originally seeded role.
    for entry in SEED_USERS:
        email = entry["email"]
        try:
            existing = get_user_by_email(email)
            if existing is None:
                create_user(
                    name=entry["name"],
                    email=email,
                    role=entry["role"],
                    provider=entry.get("provider", "entra-id"),
                )
                created.append(email)
                continue
            current_role = str(existing.get("role", "")).strip().lower()
            if current_role != entry["role"]:
                update_user(email=email, role=entry["role"])
                reset.append(email)
            else:
                skipped.append(email)
        except Exception as exc:  # pragma: no cover
            errors.append({"email": email, "error": str(exc)})

    # 2) For every other user already in the directory, force role based on
    #    SSO tenant membership: internal-domain users -> app_owner, anyone
    #    else (external / email-OTP) -> admin. Mirrors the /users/me runtime
    #    policy so Cosmos eventually reflects the same effective role the UI
    #    sees, even for users who haven't logged in yet.
    internal_domains = _load_internal_domains()
    try:
        for user in list_users():
            email_norm = _normalize_email(str(user.get("email", "")))
            if not email_norm or email_norm in seed_by_email:
                continue
            domain = email_norm.split("@", 1)[1] if "@" in email_norm else ""
            desired_role = "app_owner" if domain in internal_domains else "admin"
            current_role = str(user.get("role", "")).strip().lower()
            if current_role == desired_role:
                continue
            try:
                update_user(email=email_norm, role=desired_role)
                promoted.append(f"{email_norm}->{desired_role}")
            except Exception as exc:  # pragma: no cover
                errors.append({"email": email_norm, "error": str(exc)})
    except Exception as exc:  # pragma: no cover
        errors.append({"email": "*", "error": f"list_users failed: {exc}"})

    backend = storage_backend()
    summary = {
        "backend": backend,
        "createdCount": len(created),
        "skippedCount": len(skipped),
        "resetCount": len(reset),
        "promotedCount": len(promoted),
        "errorCount": len(errors),
        "created": created,
        "skipped": skipped,
        "reset": reset,
        "promoted": promoted,
        "errors": errors,
        "timestamp": _utc_now_iso(),
    }
    if errors:
        logger.warning("Seed users completed with errors: %s", errors)
    else:
        logger.info(
            "Seed users ensured (backend=%s, created=%d, skipped=%d, reset=%d, promoted=%d).",
            backend,
            len(created),
            len(skipped),
            len(reset),
            len(promoted),
        )
    return summary


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _strip_cosmos_meta(item: dict[str, Any]) -> dict[str, Any]:
    """Remove Cosmos-internal fields (``_rid``, ``_self``, etc.) before returning."""
    return {k: v for k, v in item.items() if not k.startswith("_")}


def list_allowed_roles() -> list[str]:
    return list(ALLOWED_ROLES)


# Track when seeding was last attempted so /users/seed can be called repeatedly without overhead.
_LAST_SEED_AT: float | None = None


def maybe_seed_on_startup() -> None:
    """Best-effort seed call on application startup; suppresses all errors."""
    global _LAST_SEED_AT
    try:
        ensure_seed_users()
        _LAST_SEED_AT = time.time()
    except Exception as exc:  # pragma: no cover
        logger.warning("Startup seed skipped: %s", exc)
