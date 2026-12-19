"""Authentication module for Fabric IQ API.

Implements two flows:

1. Microsoft Entra ID for internal users (default domain configured in
   src/config/auth-domain.json).
   The UI obtains an access token via MSAL.js for the API's exposed scope and
   sends it as a Bearer token. The API validates the token signature against
   the tenant JWKS endpoint and accepts the request.

2. Email OTP for external users.
   POST /auth/otp/request  -> generates a 6-digit code, stores a SHA-256 hash
                              with TTL, and emails the plaintext code.
   POST /auth/otp/verify   -> validates the submitted code; on success returns
                              an HS256-signed app JWT used as Bearer token for
                              subsequent API calls.

Configuration: api/config/auth.config.json (non-secret).
Secrets (env vars):
    AUTH_JWT_SIGNING_KEY        - HMAC key for signing external-user app JWTs
    AUTH_ACS_CONNECTION_STRING  - Azure Communication Services connection string
                                  (preferred email provider on Azure). When set,
                                  OTP emails are sent via ACS Email.
    AUTH_ACS_SENDER_ADDRESS     - "from" address on the ACS verified domain,
                                  e.g. DoNotReply@<guid>.azurecomm.net.
                                  Falls back to external.emailFrom from config.
    AUTH_SMTP_PASSWORD          - SMTP password / SendGrid API key (fallback
                                  when ACS is not configured).
    AUTH_OTP_DEV_BYPASS         - When set to "1" the bypass code "000000" is
                                  accepted for any email (DEV/DEMO ONLY).
    AUTH_ALLOW_ANONYMOUS        - When set to "1" all endpoints accept unauth'd
                                  requests (DEV/DEMO ONLY).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import smtplib
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field

import audit_store
from users_store import SEED_USERS, ensure_seed_users, get_user_by_email

logger = logging.getLogger("fabriciq.auth")
logger.setLevel(logging.INFO)


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------


_AUTH_CONFIG_CACHE: dict[str, Any] | None = None
_AUTH_CONFIG_MTIME: float | None = None
_AUTH_CONFIG_LOCK = threading.Lock()


def _resolve_repo_root() -> Path:
    here = Path(__file__).resolve()
    env_root = os.getenv("FABRICIQ_DATA_ROOT", "").strip()
    if env_root:
        return Path(env_root).resolve()
    if here.parent.name == "api":
        return here.parents[1]
    return here.parent


def _auth_config_path() -> Path:
    root = _resolve_repo_root()
    # Preferred: per-component api/config (current layout in the repo tree).
    primary = root / "api" / "config" / "auth.config.json"
    if primary.exists():
        return primary
    # App Service flat-stage layout: api-stage/ is unpacked into wwwroot/, so
    # main.py + auth.py + config/auth.config.json all sit at wwwroot root.
    flat = root / "config" / "auth.config.json"
    if flat.exists():
        return flat
    # Backwards-compat fallback for older deployments where the file lived
    # under fabric/config/. Remove once all environments are redeployed.
    return root / "fabric" / "config" / "auth.config.json"


# Values commonly set as placeholders in CI secrets or App Service settings.
# Treating them as empty prevents a stray AUTH_ENTRA_TENANT_ID="-" from being
# baked into /auth/meta and producing https://login.microsoftonline.com/-/...
# (AADSTS900023 at sign-in).
_AUTH_PLACEHOLDER_VALUES = {
    "",
    "-",
    "--",
    "<tenant-id>",
    "<tenantid>",
    "<your-tenant-id>",
    "placeholder",
    "todo",
    "tbd",
    "changeme",
    "null",
    "none",
}


def _clean_auth_env(name: str, default: str = "") -> str:
    """Read an auth env var, treating known placeholders as if unset.

    When the env var is missing OR holds a placeholder (e.g. ``"-"``), the
    cleaned ``default`` is returned instead, so callers preserve the value
    they already had from a static config file.
    """
    raw = os.getenv(name, "").strip()
    if raw and raw.lower() not in _AUTH_PLACEHOLDER_VALUES:
        return raw
    default = (default or "").strip()
    if default.lower() in _AUTH_PLACEHOLDER_VALUES:
        return ""
    return default


def _default_internal_domains() -> list[str]:
    domain_config_path = _resolve_repo_root() / "configs" / "auth-domain.json"
    try:
        payload = json.loads(domain_config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ["MngEnvMCAP829495.onmicrosoft.com"]
    domains = payload.get("internalDomains") if isinstance(payload, dict) else None
    if not isinstance(domains, list):
        return ["MngEnvMCAP829495.onmicrosoft.com"]
    cleaned = [str(item).strip() for item in domains if str(item).strip()]
    return cleaned or ["MngEnvMCAP829495.onmicrosoft.com"]


def load_auth_config() -> dict[str, Any]:
    """Load auth config with mtime-based hot reload."""
    global _AUTH_CONFIG_CACHE, _AUTH_CONFIG_MTIME

    path = _auth_config_path()
    if not path.exists():
        # Provide a usable default so unit tests / dev without the file still work.
        tenant_id = _clean_auth_env("AUTH_ENTRA_TENANT_ID")
        authority = _clean_auth_env("AUTH_ENTRA_AUTHORITY")
        if not authority and tenant_id:
            authority = f"https://login.microsoftonline.com/{tenant_id}"
        jwks_uri = ""
        issuers: list[str] = []
        if tenant_id:
            jwks_uri = f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys"
            issuers = [
                f"https://login.microsoftonline.com/{tenant_id}/v2.0",
                f"https://sts.windows.net/{tenant_id}/",
            ]
        return {
            "tenantId": tenant_id,
            "internalDomains": _default_internal_domains(),
            "internal": {
                "tenantId": tenant_id,
                "authority": authority,
                "issuers": issuers,
                "uiClientId": _clean_auth_env("AUTH_ENTRA_UI_CLIENT_ID"),
                "apiClientId": _clean_auth_env("AUTH_ENTRA_API_CLIENT_ID"),
                "apiAppIdUri": _clean_auth_env("AUTH_ENTRA_API_APP_ID_URI"),
                "apiScopeName": "access_as_user",
                "scopes": [],
                "jwksUri": jwks_uri,
                "redirectUris": [],
                "postLogoutRedirectUris": [],
            },
            "external": {
                "otpLength": 6,
                "otpTtlSeconds": 600,
                "maxAttemptsPerCode": 5,
                "maxCodesPerEmailPerHour": 5,
                "sessionTtlSeconds": 28800,
                "emailFrom": "no-reply@fabriciq.local",
                "emailFromName": "Fabric IQ",
                "emailSubject": "Your Fabric IQ verification code",
                "smtp": {"host": "", "port": 587, "useTls": True, "username": ""},
                "developmentFallback": {
                    "logCodesToFile": True,
                    "logFilePath": "api/data/otp-log.json",
                },
            },
            "jwt": {
                "issuer": "fabriciq-api",
                "audience": "fabriciq-ui",
                "algorithm": "HS256",
                "accessTokenTtlSeconds": 28800,
            },
        }

    current_mtime = path.stat().st_mtime
    with _AUTH_CONFIG_LOCK:
        if _AUTH_CONFIG_CACHE is not None and _AUTH_CONFIG_MTIME == current_mtime:
            return _AUTH_CONFIG_CACHE
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to read auth config %s: %s", path, exc)
            return _AUTH_CONFIG_CACHE or {}
        # Allow env override of API client identifiers when the file ships with empty values.
        internal = data.setdefault("internal", {})
        if not internal.get("apiClientId"):
            internal["apiClientId"] = _clean_auth_env("AUTH_ENTRA_API_CLIENT_ID")
        if not internal.get("uiClientId"):
            internal["uiClientId"] = _clean_auth_env("AUTH_ENTRA_UI_CLIENT_ID")
        if not internal.get("apiAppIdUri"):
            internal["apiAppIdUri"] = _clean_auth_env("AUTH_ENTRA_API_APP_ID_URI")
        if not internal.get("authority"):
            internal["authority"] = _clean_auth_env("AUTH_ENTRA_AUTHORITY")
        if not data.get("tenantId"):
            data["tenantId"] = _clean_auth_env(
                "AUTH_ENTRA_TENANT_ID", internal.get("tenantId", "")
            )
        # Derive authority from tenantId if still missing (covers env-only deploys).
        tid = data.get("tenantId") or internal.get("tenantId")
        if not internal.get("authority") and tid:
            internal["authority"] = f"https://login.microsoftonline.com/{tid}"
        domains = _default_internal_domains()
        if domains:
            data["internalDomains"] = domains
        _AUTH_CONFIG_CACHE = data
        _AUTH_CONFIG_MTIME = current_mtime
        return _AUTH_CONFIG_CACHE


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class OtpRequestBody(BaseModel):
    email: EmailStr


class OtpVerifyBody(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=4, max_length=12)


class AuthUser(BaseModel):
    sub: str
    email: str
    name: str
    provider: str
    isInternal: bool
    tenantId: str | None = None
    roles: list[str] = Field(default_factory=list)


class AuthResponse(BaseModel):
    accessToken: str
    tokenType: str = "Bearer"
    expiresIn: int
    user: AuthUser


class AuthMeta(BaseModel):
    tenantId: str
    uiClientId: str
    apiClientId: str
    apiAppIdUri: str
    scopes: list[str]
    authority: str
    internalDomains: list[str]
    redirectUris: list[str]
    postLogoutRedirectUris: list[str]


# ---------------------------------------------------------------------------
# OTP store (filesystem-backed, JSON, lock-protected). Acceptable for a single-
# instance App Service deployment; revisit if multi-instance scale-out is needed.
# ---------------------------------------------------------------------------


_OTP_STORE_LOCK = threading.Lock()


def _otp_store_path() -> Path:
    root = _resolve_repo_root()
    return root / "api" / "data" / "otp-store.json"


def _read_otp_store() -> dict[str, Any]:
    path = _otp_store_path()
    if not path.exists():
        return {"codes": {}, "rateBuckets": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"codes": {}, "rateBuckets": {}}


def _write_otp_store(store: dict[str, Any]) -> None:
    path = _otp_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(store, indent=2), encoding="utf-8")
    tmp.replace(path)


def _hash_code(email: str, code: str, salt: str) -> str:
    digest = hashlib.sha256(f"{email.lower()}|{code}|{salt}".encode("utf-8")).hexdigest()
    return digest


def _prune_expired(store: dict[str, Any]) -> None:
    now = int(time.time())
    codes = store.setdefault("codes", {})
    for key in list(codes.keys()):
        if codes[key].get("expiresAt", 0) < now:
            del codes[key]
    rate = store.setdefault("rateBuckets", {})
    cutoff = now - 3600
    for key in list(rate.keys()):
        rate[key] = [t for t in rate[key] if t >= cutoff]
        if not rate[key]:
            del rate[key]


# ---------------------------------------------------------------------------
# Email delivery
# ---------------------------------------------------------------------------


def _otp_log_path() -> Path:
    cfg = load_auth_config()
    fallback = (
        cfg.get("external", {})
        .get("developmentFallback", {})
        .get("logFilePath", "api/data/otp-log.json")
    )
    return _resolve_repo_root() / fallback


def _append_otp_log(email: str, code: str, expires_at: int) -> None:
    path = _otp_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    if path.exists():
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(entries, list):
                entries = []
        except (OSError, json.JSONDecodeError):
            entries = []
    entries.insert(
        0,
        {
            "email": email,
            "code": code,
            "issuedAt": datetime.now(UTC).isoformat(),
            "expiresAt": datetime.fromtimestamp(expires_at, UTC).isoformat(),
            "note": "DEV/DEMO ONLY. SMTP not configured.",
        },
    )
    entries = entries[:200]
    path.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def _send_otp_via_acs(
    email: str,
    body_text: str,
    subject: str,
    connection_string: str,
    sender_address: str,
) -> str:
    """Send OTP email via Azure Communication Services Email.

    Preferred path on Azure App Service. The ACS resource and Email
    Communication Service with a verified domain must exist; the
    connection string is the ACS resource access key.

    Raises HTTPException(502) on transport / service failure.
    """
    try:
        from azure.communication.email import EmailClient  # type: ignore
    except ImportError as exc:
        logger.error(
            "azure-communication-email package not installed: %s. "
            "Add it to api/requirements.txt to use ACS email delivery.",
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ACS Email SDK not installed on the API host.",
        ) from exc

    client = EmailClient.from_connection_string(connection_string)
    message = {
        "senderAddress": sender_address,
        "recipients": {"to": [{"address": email}]},
        "content": {
            "subject": subject,
            "plainText": body_text,
        },
    }
    try:
        poller = client.begin_send(message)
        # begin_send returns an LROPoller; .result() blocks until the
        # send operation reaches a terminal state (typically a few seconds).
        result = poller.result()
    except Exception as exc:
        logger.error("ACS email send failed for %s: %s", email, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to deliver verification email via ACS.",
        ) from exc

    # The SDK returns a dict-like with a "status" of "Succeeded" on success.
    send_status = ""
    if isinstance(result, dict):
        send_status = str(result.get("status", "")).lower()
    else:
        send_status = str(getattr(result, "status", "")).lower()
    if send_status != "succeeded":
        logger.error("ACS email returned non-success status %r for %s", send_status, email)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="ACS email submission did not complete successfully.",
        )
    logger.info("ACS email delivered to %s", email)
    return "acs"


def _send_otp_email(email: str, code: str, expires_at: int) -> str:
    """Send OTP email. Returns the delivery channel used.

    Provider precedence:
        1. Azure Communication Services Email (when AUTH_ACS_CONNECTION_STRING is set).
           Preferred on Azure App Service; uses azure-communication-email SDK.
        2. Generic SMTP (when AUTH_SMTP_HOST + AUTH_SMTP_PASSWORD are set).
        3. Development fallback: append the plaintext code to api/data/otp-log.json.
    """
    cfg = load_auth_config()
    ext = cfg.get("external", {})
    sender = (ext.get("emailFrom") or os.getenv("AUTH_SMTP_FROM") or "no-reply@fabriciq.local").strip()
    sender_name = (ext.get("emailFromName") or "Fabric IQ").strip()
    subject = (ext.get("emailSubject") or "Your Fabric IQ verification code").strip()
    ttl_minutes = max(1, int(ext.get("otpTtlSeconds", 600)) // 60)

    body_text = (
        f"Your Fabric IQ verification code is: {code}\n\n"
        f"This code expires in {ttl_minutes} minutes.\n"
        "If you did not request this code, you can safely ignore this email.\n"
    )

    # 1. Azure Communication Services Email (preferred on Azure).
    acs_conn = os.getenv("AUTH_ACS_CONNECTION_STRING", "").strip()
    if acs_conn:
        acs_sender = (os.getenv("AUTH_ACS_SENDER_ADDRESS", "").strip() or sender)
        return _send_otp_via_acs(email, body_text, subject, acs_conn, acs_sender)

    # 2. Generic SMTP fallback (smtplib).
    smtp_cfg = ext.get("smtp", {}) or {}
    host = (smtp_cfg.get("host") or os.getenv("AUTH_SMTP_HOST") or "").strip()
    port = int(smtp_cfg.get("port") or os.getenv("AUTH_SMTP_PORT") or 587)
    username = (smtp_cfg.get("username") or os.getenv("AUTH_SMTP_USERNAME") or "").strip()
    password = os.getenv("AUTH_SMTP_PASSWORD", "").strip()
    use_tls = bool(smtp_cfg.get("useTls", True))

    if not host or not password:
        # 3. Development fallback: log the code so demos work without SMTP / ACS.
        if ext.get("developmentFallback", {}).get("logCodesToFile", True):
            _append_otp_log(email, code, expires_at)
            logger.warning(
                "No email provider configured (acs=%s, smtp_host=%r, smtp_password=%s). "
                "Logged OTP for %s to %s. DEV ONLY.",
                bool(acs_conn),
                host,
                bool(password),
                email,
                _otp_log_path(),
            )
            return "dev-log"
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery is not configured.",
        )

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{sender}>"
    msg["To"] = email
    msg.set_content(body_text)

    try:
        if use_tls:
            with smtplib.SMTP(host, port, timeout=15) as smtp:
                smtp.ehlo()
                smtp.starttls()
                smtp.ehlo()
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP_SSL(host, port, timeout=15) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        logger.error("Failed to send OTP email to %s via %s:%s — %s", email, host, port, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to deliver verification email.",
        ) from exc

    return "smtp"


# ---------------------------------------------------------------------------
# JWT helpers (HS256 hand-rolled to avoid extra deps when PyJWT unavailable;
# PyJWT is used when present for Entra RS256 validation).
# ---------------------------------------------------------------------------


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _hs256_signing_key() -> bytes:
    secret = os.getenv("AUTH_JWT_SIGNING_KEY", "").strip()
    if not secret:
        # Fail closed: do not let a missing secret produce predictable tokens in prod.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="AUTH_JWT_SIGNING_KEY environment variable is not configured.",
        )
    return secret.encode("utf-8")


def _issue_app_jwt(user: AuthUser, ttl_seconds: int) -> str:
    cfg = load_auth_config()
    jwt_cfg = cfg.get("jwt", {}) or {}
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": jwt_cfg.get("issuer", "fabriciq-api"),
        "aud": jwt_cfg.get("audience", "fabriciq-ui"),
        "sub": user.sub,
        "email": user.email,
        "name": user.name,
        "provider": user.provider,
        "isInternal": user.isInternal,
        "roles": user.roles,
        "iat": now,
        "nbf": now,
        "exp": now + ttl_seconds,
    }
    if user.tenantId:
        payload["tid"] = user.tenantId
    header_b64 = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(_hs256_signing_key(), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url(sig)}"


def _verify_app_jwt(token: str) -> AuthUser:
    cfg = load_auth_config()
    jwt_cfg = cfg.get("jwt", {}) or {}
    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Malformed token.")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(_hs256_signing_key(), signing_input, hashlib.sha256).digest()
    actual_sig = _b64url_decode(sig_b64)
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token signature.")
    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token payload.") from exc
    now = int(time.time())
    if payload.get("exp", 0) < now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token expired.")
    if payload.get("nbf", 0) > now + 30:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token not yet valid.")
    expected_iss = jwt_cfg.get("issuer", "fabriciq-api")
    expected_aud = jwt_cfg.get("audience", "fabriciq-ui")
    if payload.get("iss") != expected_iss:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token issuer.")
    if payload.get("aud") != expected_aud:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token audience.")
    return AuthUser(
        sub=str(payload.get("sub", "")),
        email=str(payload.get("email", "")),
        name=str(payload.get("name", payload.get("email", ""))),
        provider=str(payload.get("provider", "email-otp")),
        isInternal=bool(payload.get("isInternal", False)),
        tenantId=payload.get("tid"),
        roles=list(payload.get("roles") or []),
    )


# ---------------------------------------------------------------------------
# Entra ID token validation via JWKS
# ---------------------------------------------------------------------------


_JWKS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_JWKS_LOCK = threading.Lock()
_JWKS_TTL_SECONDS = 3600


def _fetch_jwks(jwks_uri: str) -> dict[str, Any]:
    with _JWKS_LOCK:
        now = time.time()
        cached = _JWKS_CACHE.get(jwks_uri)
        if cached and cached[0] > now:
            return cached[1]
    try:
        req = urllib.request.Request(jwks_uri, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as response:  # noqa: S310 - trusted MS endpoint
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Unable to retrieve identity provider keys: {exc}",
        ) from exc
    with _JWKS_LOCK:
        _JWKS_CACHE[jwks_uri] = (time.time() + _JWKS_TTL_SECONDS, data)
    return data


def _verify_entra_token(token: str) -> AuthUser:
    """Validate a Microsoft Entra ID JWT and return the principal."""
    try:
        import jwt  # type: ignore[import-not-found]
        from jwt import PyJWKClient  # type: ignore[import-not-found]
    except ImportError as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "PyJWT is required for Entra ID token validation. Install pyjwt[crypto].",
        ) from exc

    cfg = load_auth_config()
    internal = cfg.get("internal", {}) or {}
    jwks_uri = internal.get("jwksUri") or ""
    expected_issuers = list(internal.get("issuers") or [])
    api_client_id = (internal.get("apiClientId") or "").strip()
    api_app_id_uri = (internal.get("apiAppIdUri") or "").strip()
    expected_tenant = (cfg.get("tenantId") or internal.get("tenantId") or "").strip()
    if not jwks_uri or not (api_client_id or api_app_id_uri):
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Entra ID validation is not configured (apiClientId/apiAppIdUri/jwksUri missing).",
        )

    # Pre-fetch JWKS (also warms cache).
    _fetch_jwks(jwks_uri)
    try:
        jwks_client = PyJWKClient(jwks_uri, cache_keys=True)
        signing_key = jwks_client.get_signing_key_from_jwt(token).key
        valid_audiences = [a for a in (api_client_id, api_app_id_uri) if a]
        decoded = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            audience=valid_audiences,
            options={"require": ["exp", "iat", "iss", "aud"]},
        )
    except Exception as exc:  # pyjwt raises many subclasses; treat all as 401
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid Entra ID token: {exc}") from exc

    issuer = decoded.get("iss", "")
    if expected_issuers and issuer not in expected_issuers:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Unexpected token issuer: {issuer}")
    tid = (decoded.get("tid") or "").strip()
    if expected_tenant and tid != expected_tenant:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            f"Token tenant '{tid}' does not match configured tenant.",
        )

    email = (
        decoded.get("preferred_username")
        or decoded.get("upn")
        or decoded.get("email")
        or decoded.get("unique_name")
        or ""
    )
    name = decoded.get("name") or email
    oid = decoded.get("oid") or decoded.get("sub") or ""
    roles = list(decoded.get("roles") or [])
    internal_domains = {d.lower() for d in (cfg.get("internalDomains") or [])}
    is_internal = any(email.lower().endswith("@" + d) for d in internal_domains)

    return AuthUser(
        sub=str(oid),
        email=email,
        name=name,
        provider="entra-id",
        isInternal=is_internal,
        tenantId=tid or None,
        roles=roles,
    )


# ---------------------------------------------------------------------------
# FastAPI dependency
# ---------------------------------------------------------------------------


_bearer_scheme = HTTPBearer(auto_error=False)


def _looks_like_jwt(token: str) -> bool:
    return token.count(".") == 2 and len(token) > 20


def _decode_unverified_header(token: str) -> dict[str, Any]:
    try:
        header_b64 = token.split(".")[0]
        return json.loads(_b64url_decode(header_b64).decode("utf-8"))
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# App-Owner allow-list
# ---------------------------------------------------------------------------
#
# Only users that have been added to the directory by an App Owner may access
# the application. Any other authenticated identity (valid Entra token, valid
# OTP-issued app JWT, etc.) is rejected with HTTP 403 and a structured detail
# body so the UI can render an access-denied page.
#
# Bootstrap safety net: the hard-coded SEED_USERS list always passes the
# check, so the seeded App Owner can always recover even if the directory
# backend is empty or unreachable on cold start.
#
# Env vars:
#   AUTH_DISABLE_ALLOWLIST=1                Bypass for dev / tests.
#   AUTH_ALLOW_LIST_CONTACT_EMAIL=...       Address shown in the 403 message.


def _allow_list_contact_email() -> str:
    value = os.getenv("AUTH_ALLOW_LIST_CONTACT_EMAIL", "").strip()
    if value and value.lower() not in _AUTH_PLACEHOLDER_VALUES:
        return value
    return "myaacoub@microsoft.com"


def _guest_account_email() -> str:
    value = os.getenv("AUTH_GUEST_EMAIL", "guest@fabriciq.local").strip().lower()
    return value or "guest@fabriciq.local"


def _resolve_guest_directory_record() -> dict[str, Any] | None:
    """Return the shared guest directory row, creating seed users if needed."""
    guest_email = _guest_account_email()
    record = get_user_by_email(guest_email)
    if record is not None:
        return record
    try:
        ensure_seed_users()
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Failed to ensure seed users before guest login: %s", exc)
    return get_user_by_email(guest_email)


def _seed_user_emails() -> set[str]:
    emails: set[str] = set()
    for u in SEED_USERS:
        e = (u.get("email") or "").strip().lower()
        if e:
            emails.add(e)
    return emails


def _user_is_in_directory(email: str) -> bool:
    if not email:
        return False
    normalized = email.strip().lower()
    if not normalized:
        return False
    # Seed list acts as a bootstrap safety net so the App Owner can recover
    # before maybe_seed_on_startup() has populated the live store.
    if normalized in _seed_user_emails():
        return True
    try:
        return get_user_by_email(normalized) is not None
    except Exception as exc:  # pragma: no cover - directory backend errors
        logger.warning("users_store lookup failed for %s: %s — denying.", normalized, exc)
        return False


def _raise_user_not_allowed(email: str) -> None:
    contact = _allow_list_contact_email()
    pretty_email = email or "this account"
    detail = {
        "code": "user_not_allowed",
        "message": (
            f"Access denied. The account {pretty_email} is not authorized for this "
            f"application. Contact {contact} to request access."
        ),
        "contactEmail": contact,
        "email": email,
    }
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _enforce_user_allowlist(user: AuthUser) -> None:
    if user.provider == "anonymous":
        return
    if os.getenv("AUTH_DISABLE_ALLOWLIST", "0").strip() == "1":
        return
    if _user_is_in_directory(user.email):
        return
    logger.warning(
        "allow-list denied: email=%s provider=%s",
        user.email,
        user.provider,
    )
    _raise_user_not_allowed(user.email)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> AuthUser:
    """FastAPI dependency that resolves the calling user from the Bearer token.

    Accepts either an HS256 app JWT (issued via /auth/otp/verify) or an RS256
    Microsoft Entra ID JWT for the API's exposed scope. After token validation
    the user is checked against the App-Owner allow-list (see
    ``_enforce_user_allowlist``); identities not in the directory are rejected
    with HTTP 403.
    """
    if os.getenv("AUTH_ALLOW_ANONYMOUS", "0").strip() == "1":
        # Only fall back to the anonymous identity when the caller did NOT
        # present a Bearer token. If a token IS supplied (e.g. an Entra ID
        # SSO access token from the SPA), validate it normally so the
        # caller's directory role (app_owner/admin/etc.) is honored.
        if credentials is None or not (credentials.credentials or "").strip():
            return AuthUser(
                sub="anonymous",
                email="anonymous@local",
                name="Anonymous",
                provider="anonymous",
                isInternal=False,
            )

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = credentials.credentials.strip()
    if not _looks_like_jwt(token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Malformed bearer token.")

    header = _decode_unverified_header(token)
    alg = (header.get("alg") or "").upper()
    is_entra = alg in ("RS256", "RS384", "RS512", "PS256")
    if alg == "HS256":
        user = _verify_app_jwt(token)
    elif is_entra:
        try:
            user = _verify_entra_token(token)
        except HTTPException as exc:
            audit_store.record_login_event(
                event_type=audit_store.EVENT_SIGNIN_FAILED,
                email="",
                provider="entra-id",
                success=False,
                message=f"Entra token validation failed: {exc.detail}",
                request=request,
            )
            raise
    else:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Unsupported token algorithm: {alg}")

    try:
        _enforce_user_allowlist(user)
    except HTTPException as exc:
        # Only log denials (403). 401/etc are bubbled up untouched.
        if exc.status_code == status.HTTP_403_FORBIDDEN:
            audit_store.record_login_event(
                event_type=audit_store.EVENT_ALLOWLIST_DENIED,
                email=user.email,
                provider=user.provider,
                success=False,
                message="Account not in App Owner allow-list.",
                request=request,
            )
        raise

    if is_entra and _should_log_entra_signin(user.sub):
        audit_store.record_login_event(
            event_type=audit_store.EVENT_ENTRA_SIGNIN,
            email=user.email,
            provider="entra-id",
            success=True,
            message="Entra ID sign-in token accepted.",
            request=request,
        )
    return user


# Track which Entra subjects we've already audited within the dedupe window
# so we don't emit a sign-in audit row on every API call.
_ENTRA_AUDIT_DEDUPE: dict[str, float] = {}
_ENTRA_AUDIT_DEDUPE_LOCK = threading.Lock()
_ENTRA_AUDIT_DEDUPE_TTL_SECONDS = 3600


def _should_log_entra_signin(sub: str) -> bool:
    if not sub:
        return False
    now = time.time()
    with _ENTRA_AUDIT_DEDUPE_LOCK:
        last = _ENTRA_AUDIT_DEDUPE.get(sub, 0.0)
        if (now - last) < _ENTRA_AUDIT_DEDUPE_TTL_SECONDS:
            return False
        _ENTRA_AUDIT_DEDUPE[sub] = now
        # Light pruning: cap the dict so it doesn't grow unbounded.
        if len(_ENTRA_AUDIT_DEDUPE) > 1024:
            cutoff = now - _ENTRA_AUDIT_DEDUPE_TTL_SECONDS
            for key in [k for k, ts in _ENTRA_AUDIT_DEDUPE.items() if ts < cutoff]:
                _ENTRA_AUDIT_DEDUPE.pop(key, None)
        return True


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------


router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/meta", response_model=AuthMeta)
def get_auth_meta() -> AuthMeta:
    """Public endpoint that returns non-secret auth configuration for the UI."""
    cfg = load_auth_config()
    internal = cfg.get("internal", {}) or {}
    api_app_id_uri = internal.get("apiAppIdUri") or ""
    scopes = list(internal.get("scopes") or [])
    if not scopes and api_app_id_uri:
        scope_name = internal.get("apiScopeName") or "access_as_user"
        scopes = [f"{api_app_id_uri}/{scope_name}"]
    return AuthMeta(
        tenantId=str(cfg.get("tenantId") or internal.get("tenantId") or ""),
        uiClientId=str(internal.get("uiClientId") or ""),
        apiClientId=str(internal.get("apiClientId") or ""),
        apiAppIdUri=str(api_app_id_uri),
        scopes=scopes,
        authority=str(internal.get("authority") or ""),
        internalDomains=list(cfg.get("internalDomains") or []),
        redirectUris=list(internal.get("redirectUris") or []),
        postLogoutRedirectUris=list(internal.get("postLogoutRedirectUris") or []),
    )


@router.post("/otp/request")
def otp_request(body: OtpRequestBody, request: Request) -> dict[str, Any]:
    cfg = load_auth_config()
    ext = cfg.get("external", {}) or {}
    internal_domains = {d.lower() for d in (cfg.get("internalDomains") or [])}
    email = body.email.lower().strip()
    domain = email.rsplit("@", 1)[-1] if "@" in email else ""
    # Always record the email-entered event. We capture both success and
    # failure paths below so the admin audit page sees the whole funnel.
    audit_store.record_login_event(
        event_type=audit_store.EVENT_EMAIL_ENTERED,
        email=email,
        provider="unknown",
        success=True,
        message="Email submitted on login form.",
        request=request,
    )

    if domain in internal_domains:
        audit_store.record_login_event(
            event_type=audit_store.EVENT_OTP_REQUESTED,
            email=email,
            provider="entra-id",
            success=True,
            message="Internal domain — redirected to Entra ID.",
            request=request,
        )
        return {
            "status": "redirect_to_entra",
            "provider": "entra-id",
            "email": email,
            "message": f"Internal users must sign in with Microsoft Entra ID.",
        }

    # App-Owner allow-list gate. External (OTP) users must be in the directory
    # before they may even request a verification code. This stops unknown
    # email addresses from triggering email delivery and gives the UI an
    # immediate, descriptive 403 to render the access-denied page.
    if os.getenv("AUTH_DISABLE_ALLOWLIST", "0").strip() != "1" and not _user_is_in_directory(email):
        audit_store.record_login_event(
            event_type=audit_store.EVENT_ALLOWLIST_DENIED,
            email=email,
            provider="email-otp",
            success=False,
            message="Email not on the app-owner allow list.",
            request=request,
        )
        _raise_user_not_allowed(email)

    otp_length = int(ext.get("otpLength", 6))
    ttl = int(ext.get("otpTtlSeconds", 600))
    max_codes_per_hour = int(ext.get("maxCodesPerEmailPerHour", 5))
    now = int(time.time())
    expires_at = now + ttl

    code_digits = "".join(secrets.choice("0123456789") for _ in range(otp_length))
    salt = secrets.token_hex(8)

    with _OTP_STORE_LOCK:
        store = _read_otp_store()
        _prune_expired(store)
        rate = store.setdefault("rateBuckets", {})
        bucket = rate.setdefault(email, [])
        if len(bucket) >= max_codes_per_hour:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many verification codes requested. Try again later.",
            )
        bucket.append(now)
        store.setdefault("codes", {})[email] = {
            "hash": _hash_code(email, code_digits, salt),
            "salt": salt,
            "expiresAt": expires_at,
            "attempts": 0,
            "issuedAt": now,
        }
        _write_otp_store(store)

    try:
        channel = _send_otp_email(email, code_digits, expires_at)
    except HTTPException as exc:
        audit_store.record_login_event(
            event_type=audit_store.EVENT_OTP_REQUESTED,
            email=email,
            provider="email-otp",
            success=False,
            message=f"OTP delivery failed: {exc.detail}",
            request=request,
        )
        raise
    audit_store.record_login_event(
        event_type=audit_store.EVENT_OTP_REQUESTED,
        email=email,
        provider="email-otp",
        success=True,
        message=f"OTP delivered via {channel}.",
        request=request,
    )
    return {
        "status": "sent",
        "provider": "email-otp",
        "email": email,
        "expiresInSeconds": ttl,
        "deliveryChannel": channel,
    }


@router.post("/otp/verify", response_model=AuthResponse)
def otp_verify(body: OtpVerifyBody, request: Request) -> AuthResponse:
    cfg = load_auth_config()
    ext = cfg.get("external", {}) or {}
    jwt_cfg = cfg.get("jwt", {}) or {}
    email = body.email.lower().strip()
    code = body.code.strip()
    max_attempts = int(ext.get("maxAttemptsPerCode", 5))
    session_ttl = int(jwt_cfg.get("accessTokenTtlSeconds", 28800))
    dev_bypass = os.getenv("AUTH_OTP_DEV_BYPASS", "0").strip() == "1"

    if dev_bypass and code == "000000":
        user = AuthUser(
            sub=f"otp:{email}",
            email=email,
            name=email.split("@")[0],
            provider="email-otp",
            isInternal=False,
        )
        token = _issue_app_jwt(user, session_ttl)
        audit_store.record_login_event(
            event_type=audit_store.EVENT_OTP_VERIFIED,
            email=email,
            provider="email-otp",
            success=True,
            message="Dev bypass code accepted.",
            request=request,
        )
        return AuthResponse(accessToken=token, expiresIn=session_ttl, user=user)

    with _OTP_STORE_LOCK:
        store = _read_otp_store()
        _prune_expired(store)
        record = store.get("codes", {}).get(email)
        if not record:
            audit_store.record_login_event(
                event_type=audit_store.EVENT_OTP_VERIFIED,
                email=email,
                provider="email-otp",
                success=False,
                message="No active verification code on file.",
                request=request,
            )
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No active verification code for this email.")
        record["attempts"] = int(record.get("attempts", 0)) + 1
        if record["attempts"] > max_attempts:
            store["codes"].pop(email, None)
            _write_otp_store(store)
            audit_store.record_login_event(
                event_type=audit_store.EVENT_OTP_VERIFIED,
                email=email,
                provider="email-otp",
                success=False,
                message="Too many failed verification attempts.",
                request=request,
            )
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many failed attempts. Request a new verification code.",
            )
        expected = record.get("hash", "")
        salt = record.get("salt", "")
        actual = _hash_code(email, code, salt)
        if not hmac.compare_digest(expected, actual):
            _write_otp_store(store)
            audit_store.record_login_event(
                event_type=audit_store.EVENT_OTP_VERIFIED,
                email=email,
                provider="email-otp",
                success=False,
                message="Invalid verification code.",
                request=request,
            )
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid verification code.")
        # Single-use: consume the code on success.
        store["codes"].pop(email, None)
        _write_otp_store(store)

    user = AuthUser(
        sub=f"otp:{email}",
        email=email,
        name=email.split("@")[0],
        provider="email-otp",
        isInternal=False,
    )
    token = _issue_app_jwt(user, session_ttl)
    audit_store.record_login_event(
        event_type=audit_store.EVENT_OTP_VERIFIED,
        email=email,
        provider="email-otp",
        success=True,
        message="OTP verified.",
        request=request,
    )
    return AuthResponse(accessToken=token, expiresIn=session_ttl, user=user)


@router.post("/guest", response_model=AuthResponse)
def guest_login(request: Request) -> AuthResponse:
    """Issue a shared read-only guest token for demo and walkthrough access."""
    cfg = load_auth_config()
    jwt_cfg = cfg.get("jwt", {}) or {}
    session_ttl = int(jwt_cfg.get("accessTokenTtlSeconds", 28800))

    record = _resolve_guest_directory_record()
    if not record:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Guest account is not available in the users directory. "
                "Run /users/seed as an app owner to create the shared guest account."
            ),
        )

    email = str(record.get("email") or _guest_account_email()).strip().lower()
    role = str(record.get("role") or "read_only").strip().lower().replace("-", "_")
    if role != "read_only":
        # Fail closed: a mis-provisioned guest row must never mint a privileged public token.
        logger.error("Guest directory role is %s (expected read_only); refusing guest login.", role)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Guest account is misconfigured.",
        )

    user = AuthUser(
        sub=f"guest:{email}",
        email=email,
        name=str(record.get("name") or "Guest User"),
        provider="guest",
        isInternal=False,
        roles=[role],
    )
    token = _issue_app_jwt(user, session_ttl)
    audit_store.record_login_event(
        event_type=audit_store.EVENT_OTP_VERIFIED,
        email=email,
        provider="guest",
        success=True,
        message="Shared guest sign-in token issued.",
        request=request,
    )
    return AuthResponse(accessToken=token, expiresIn=session_ttl, user=user)


@router.get("/me", response_model=AuthUser)
def get_me(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    return user


@router.post("/logout")
def logout(user: AuthUser = Depends(get_current_user)) -> dict[str, str]:
    # JWTs are stateless. Clients should drop the token locally; this endpoint is a
    # no-op confirmation so the UI can call it idempotently.
    return {"status": "logged-out", "email": user.email}
