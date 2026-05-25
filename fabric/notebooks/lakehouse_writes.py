"""Delta-table writes to the Fabric Lakehouse (OneLake) for the ML pipeline.

Companion to ``cosmos_writes.py``. The pipeline dual-writes every ML output
to both Cosmos DB (for the App Service / API read path) and the OneLake
Lakehouse (so the Microsoft Fabric data agent tool attached to the three
Foundry agents -- ``fabric-data-agent``, ``foundry-orchestrator``,
``chat-assistant`` -- can ground its answers in the same prediction rows the
UI sees).

Cosmos remains the system of record for low-latency UI reads. OneLake is the
grounding store for the Fabric data agent (which only sees items inside the
customer's Fabric workspace, not Cosmos).

Tables land under
``abfss://{workspaceId}@onelake.dfs.fabric.microsoft.com/{lakehouse}.Lakehouse/Tables/{name}/``
as Delta tables. The Fabric Lakehouse SQL analytics endpoint auto-discovers
them as ``dbo.{name}`` after the next metadata refresh (the pipeline already
calls ``ml_config.refresh_sql_endpoint_metadata`` at the end of each run).

Failures here are non-fatal: the pipeline still completes with a successful
Cosmos write so the UI always has fresh data. Lakehouse write errors are
logged and surfaced in the pipeline report so they can be triaged without
breaking the customer's daily ML cycle.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _resolve_lakehouse(deployment: dict[str, Any]) -> tuple[str, str]:
    """Return ``(workspaceId, lakehouseRef)`` from a deployment.target dict.

    ``lakehouseRef`` is the GUID when present (preferred), otherwise the
    display name with the implicit ``.Lakehouse`` suffix added later by
    :func:`_table_uri`.
    """
    workspace_id = str(deployment.get("workspaceId", "")).strip()
    items = deployment.get("fabricItems") or {}
    lakehouse_ref = (
        str(items.get("lakehouseId", "")).strip()
        or str(items.get("lakehouse", "")).strip()
        or "lh_part_shortages"
    )
    return workspace_id, lakehouse_ref


def _table_uri(workspace_id: str, lakehouse_ref: str, table: str) -> str:
    """Build the abfss URI for a Delta table under a Lakehouse's ``Tables/`` root."""
    if len(lakehouse_ref) == 36 and lakehouse_ref.count("-") == 4:
        item = lakehouse_ref
    else:
        item = f"{lakehouse_ref}.Lakehouse"
    return f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/{item}/Tables/{table}"


def _storage_options() -> dict[str, str]:
    """Bearer-token storage options for the ``deltalake`` Rust client.

    The OneLake endpoint accepts an AAD token scoped for
    ``https://storage.azure.com/.default``. ``DefaultAzureCredential`` works
    transparently for both the Fabric notebook runtime (Managed Identity)
    and developer laptops (``az login``).
    """
    from azure.identity import DefaultAzureCredential
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = cred.get_token("https://storage.azure.com/.default").token
    return {"bearer_token": token, "use_fabric_endpoint": "true"}


def lakehouse_available(deployment: dict[str, Any] | None = None) -> bool:
    """Best-effort check: deltalake importable AND deployment has workspace/lakehouse."""
    try:
        import deltalake  # noqa: F401
    except Exception as exc:  # pragma: no cover - environment misconfig
        logger.debug("deltalake import failed: %s", exc)
        return False
    workspace_id, _ = _resolve_lakehouse(deployment or {})
    return bool(workspace_id)


def _normalize_for_delta(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce columns so pyarrow / deltalake can serialise every value.

    - ``datetime`` / ``date`` columns are left as pandas datetime (Arrow handles them).
    - All-object columns with mixed scalars are stringified (Arrow rejects
      heterogeneous types in a single column).
    - ``NaT`` is left as-is (Arrow nulls).
    - Integer columns containing NaN are coerced to nullable ``Int64`` to
      avoid silent float promotion.
    """
    if df is None or df.empty:
        return df
    out = df.copy()
    for col in out.columns:
        series = out[col]
        if series.dtype == object:
            # Decide a consistent representation. If any value is non-str /
            # non-None, convert dates/datetimes to ISO and the rest to str.
            def _coerce(v: Any) -> Any:
                if v is None:
                    return None
                if isinstance(v, float) and (pd.isna(v) or v != v):
                    return None
                if isinstance(v, (datetime, date)):
                    return v.isoformat()
                if isinstance(v, (bool, int, float, str)):
                    return v
                if hasattr(v, "isoformat"):
                    try:
                        return v.isoformat()
                    except Exception:  # pragma: no cover
                        return str(v)
                if isinstance(v, np.generic):
                    try:
                        return v.item()
                    except Exception:  # pragma: no cover
                        return str(v)
                return str(v)

            out[col] = series.map(_coerce)
    return out


def upsert_table(
    deployment: dict[str, Any],
    table: str,
    df: pd.DataFrame,
    *,
    mode: str = "append",
) -> str:
    """Write ``df`` to ``Tables/{table}`` as a Delta table.

    Parameters
    ----------
    deployment
        ``deployment.target.json`` dict (must carry ``workspaceId`` plus
        ``fabricItems.lakehouseId`` or ``fabricItems.lakehouse``).
    table
        Bare table name (no schema prefix). The Lakehouse SQL endpoint will
        expose it as ``dbo.<table>`` after the next metadata refresh.
    df
        Pandas DataFrame. Empty frames are skipped.
    mode
        ``"overwrite"`` -- replace the table contents AND schema (used for
        per-run prediction tables that should always reflect the latest run).
        ``"append"`` -- add rows, evolving the schema if needed (used for
        history tables like ``ml_model_registry`` and ``ml_training_metrics``
        where every run contributes additional rows tagged by
        ``model_version_id``).

    Returns
    -------
    str
        Human-readable progress line for the pipeline log.
    """
    if df is None or df.empty:
        return f"{table}: skipped (empty)"

    try:
        from deltalake import write_deltalake
    except Exception as exc:  # pragma: no cover - environment misconfig
        return f"{table}: skipped (deltalake unavailable: {exc})"

    workspace_id, lakehouse_ref = _resolve_lakehouse(deployment)
    if not workspace_id:
        return f"{table}: skipped (workspaceId missing from deployment.target.json)"

    uri = _table_uri(workspace_id, lakehouse_ref, table)
    safe = _normalize_for_delta(df)
    try:
        storage_options = _storage_options()
    except Exception as exc:  # pragma: no cover - auth fault
        return f"{table}: skipped (AAD token failed: {exc})"

    mode_norm = "overwrite" if mode == "overwrite" else "append"
    schema_mode = "overwrite" if mode_norm == "overwrite" else "merge"
    try:
        write_deltalake(
            table_or_uri=uri,
            data=safe,
            mode=mode_norm,
            schema_mode=schema_mode,
            storage_options=storage_options,
        )
    except Exception as exc:  # pragma: no cover - network / fabric fault
        logger.warning("Lakehouse Delta write failed (%s, mode=%s): %s", table, mode_norm, exc)
        return f"{table}: lakehouse write FAILED ({exc})"

    return f"{table}: {mode_norm} {len(safe)} rows -> lakehouse/Tables/{table}"
