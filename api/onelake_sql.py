"""Fabric OneLake SQL client.

Provides a thin wrapper around pyodbc that:

- Resolves the Fabric Lakehouse SQL endpoint from environment variables or
  `deployments/config/deployment.target.json` so the same code runs locally and on
  App Service.
- Authenticates with AAD using `DefaultAzureCredential` (Managed Identity on
  App Service, az login on dev boxes). The token is cached and refreshed
  before expiry.
- Exposes a small `query()` helper that returns rows as `list[dict]` with an
  in-memory TTL cache to keep request latency low (most topics are aggregated
  views that don't need second-by-second freshness).

The API treats OneLake as the single source of truth. When the SQL endpoint
or AAD token is unreachable, `query()` raises `OneLakeUnavailable` and the
HTTP layer translates that into a 503 response.
"""

from __future__ import annotations

import json
import os
import struct
import threading
import time
from pathlib import Path
from typing import Any, Iterable

import pyodbc
from azure.identity import DefaultAzureCredential


SQL_COPT_SS_ACCESS_TOKEN = 1256
SQL_TOKEN_RESOURCE = "https://database.windows.net/.default"
DEFAULT_DRIVER_CANDIDATES: tuple[str, ...] = (
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
)


class OneLakeUnavailable(RuntimeError):
    """Raised when the OneLake SQL endpoint can't be reached or authenticated."""


def _load_deployment_target() -> dict[str, Any]:
    here = Path(__file__).resolve()
    env_path = os.getenv("FABRIC_DEPLOYMENT_TARGET")
    candidates = [
        Path(env_path).resolve() if env_path else None,
        # Preferred: per-component deployments/config (current layout).
        here.parents[1] / "deployments" / "config" / "deployment.target.json",
        here.parent / "deployments" / "config" / "deployment.target.json",
        # Backwards-compat fallback for older deployments.
        here.parents[1] / "fabric" / "config" / "deployment.target.json",
        here.parent / "fabric" / "config" / "deployment.target.json",
    ]
    for path in candidates:
        if path is None:
            continue
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError):
                continue
    return {}


def _select_driver() -> str:
    available = {d.strip() for d in pyodbc.drivers()}
    for candidate in DEFAULT_DRIVER_CANDIDATES:
        if candidate in available:
            return candidate
    raise OneLakeUnavailable(
        "No supported ODBC driver found. Install 'ODBC Driver 18 for SQL Server'."
    )


class _TokenCache:
    """Thread-safe cached AAD token for the SQL endpoint."""

    def __init__(self, credential: DefaultAzureCredential) -> None:
        self._credential = credential
        self._lock = threading.Lock()
        self._token: str | None = None
        self._expires_on: float = 0.0

    def get(self) -> str:
        now = time.time()
        if self._token and now < self._expires_on - 120:
            return self._token
        with self._lock:
            if self._token and now < self._expires_on - 120:
                return self._token
            try:
                access = self._credential.get_token(SQL_TOKEN_RESOURCE)
            except Exception as exc:  # noqa: BLE001 - rewrap to OneLakeUnavailable
                raise OneLakeUnavailable(f"AAD token acquisition failed: {exc}") from exc
            self._token = access.token
            self._expires_on = float(getattr(access, "expires_on", now + 600))
            return self._token


class _ResultCache:
    """Tiny TTL cache for query results, keyed by SQL string."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def get(self, key: str, ttl: float) -> list[dict[str, Any]] | None:
        if ttl <= 0:
            return None
        with self._lock:
            entry = self._entries.get(key)
        if not entry:
            return None
        ts, rows = entry
        if time.time() - ts > ttl:
            return None
        return rows

    def put(self, key: str, rows: list[dict[str, Any]]) -> None:
        with self._lock:
            self._entries[key] = (time.time(), rows)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


class OneLakeClient:
    """Connection + query helper for a Fabric Lakehouse SQL endpoint."""

    def __init__(self) -> None:
        deployment = _load_deployment_target()
        env_server = os.getenv("FABRIC_LAKEHOUSE_SQL_ENDPOINT", "").strip()
        env_db = os.getenv("FABRIC_LAKEHOUSE_DATABASE", "").strip()

        fabric_items = (
            (deployment.get("fabricItems") or {}) if isinstance(deployment, dict) else {}
        )

        server = env_server or str(fabric_items.get("lakehouseSqlEndpoint", "")).strip()
        database = env_db or str(fabric_items.get("lakehouse", "")).strip() or "lh_part_shortages"

        if not server:
            raise OneLakeUnavailable(
                "Fabric Lakehouse SQL endpoint is not configured. Set "
                "FABRIC_LAKEHOUSE_SQL_ENDPOINT or populate deployments/config/deployment.target.json."
            )

        self._server = server
        self._database = database
        self._driver = _select_driver()
        self._token_cache = _TokenCache(
            DefaultAzureCredential(exclude_interactive_browser_credential=False)
        )
        self._result_cache = _ResultCache()
        self._conn_str = (
            f"Driver={{{self._driver}}};"
            f"Server={self._server},1433;"
            f"Database={self._database};"
            "Encrypt=yes;TrustServerCertificate=no;"
        )

    @property
    def server(self) -> str:
        return self._server

    @property
    def database(self) -> str:
        return self._database

    def _connect(self) -> pyodbc.Connection:
        token = self._token_cache.get().encode("utf-16-le")
        token_struct = struct.pack(f"=I{len(token)}s", len(token), token)
        try:
            return pyodbc.connect(
                self._conn_str,
                attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct},
                timeout=30,
            )
        except pyodbc.Error as exc:
            raise OneLakeUnavailable(f"Lakehouse SQL connection failed: {exc}") from exc

    def query(
        self,
        sql: str,
        params: Iterable[Any] | None = None,
        *,
        ttl: float = 60.0,
    ) -> list[dict[str, Any]]:
        """Execute a SELECT and return rows as plain dicts."""
        cache_key = self._cache_key(sql, params)
        cached = self._result_cache.get(cache_key, ttl)
        if cached is not None:
            return cached

        try:
            with self._connect() as conn:
                cursor = conn.cursor()
                if params:
                    cursor.execute(sql, list(params))
                else:
                    cursor.execute(sql)
                columns = [col[0] for col in cursor.description or []]
                raw_rows = cursor.fetchall()
        except pyodbc.Error as exc:
            raise OneLakeUnavailable(f"Lakehouse SQL query failed: {exc}") from exc

        rows: list[dict[str, Any]] = []
        for row in raw_rows:
            rows.append({columns[i]: row[i] for i in range(len(columns))})

        if ttl > 0:
            self._result_cache.put(cache_key, rows)
        return rows

    def query_one(
        self,
        sql: str,
        params: Iterable[Any] | None = None,
        *,
        ttl: float = 60.0,
    ) -> dict[str, Any] | None:
        rows = self.query(sql, params, ttl=ttl)
        return rows[0] if rows else None

    def query_scalar(
        self,
        sql: str,
        params: Iterable[Any] | None = None,
        *,
        ttl: float = 60.0,
        default: Any = None,
    ) -> Any:
        row = self.query_one(sql, params, ttl=ttl)
        if not row:
            return default
        return next(iter(row.values()), default)

    def clear_cache(self) -> None:
        self._result_cache.clear()

    @staticmethod
    def _cache_key(sql: str, params: Iterable[Any] | None) -> str:
        if not params:
            return sql
        return sql + "|" + repr(tuple(params))


_singleton_lock = threading.Lock()
_singleton: OneLakeClient | None = None


def get_client() -> OneLakeClient:
    """Return a process-wide OneLakeClient, constructed lazily."""
    global _singleton
    if _singleton is not None:
        return _singleton
    with _singleton_lock:
        if _singleton is None:
            _singleton = OneLakeClient()
        return _singleton
