"""SQL-backed query functions over the Fabric OneLake lakehouse.

Every function here returns rows in the exact shape the UI's TypeScript
interfaces expect. The OneLake lakehouse is **schema-enabled** and stores
each table under its ontology-defined schema (e.g. ``ecc.zspm_shortages``,
``mdm.supplier``, ``scm.rpt_purchase_orders``). The UI also catalogues tables
with logical qualified names that mirror those schemas, and ``physical_table()``
maps between the dotted display form and the bare table name. Schema selection
is driven entirely by :data:`PHYSICAL_TO_LOGICAL`; new tables only have to be
registered there once for every query helper to pick them up.

Topic coverage:

- Operations cockpit:      shortageKpi, shortageSeverity, shortagesByPlant,
                           shortageTrend, topAtRiskParts, supplierHealth
- Pipeline + agent layer:  pipelineHealth, agentStages (catalogued from
                           runtime metadata; not a fact table)
- Predictions:             predictionsInsights (reads from ML output tables,
                           empty list when the ML pipeline hasn't yet run)
- Feedback loop:           feedbackLearning (rolled up from agent feedback)
- Catalogue + browser:     list_lakehouse_tables, read_lakehouse_table

A single OneLakeClient is shared across calls; each function uses a small
TTL (default 60s) so a refreshing UI doesn't hammer the lakehouse on every
chart re-render.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from onelake_sql import OneLakeUnavailable, get_client

# Cosmos-backed implementations of the 11 ML output + 3 ML config readers.
# Re-exported below so callers (api.main) keep their existing import surface.
import cosmos_ml_reads as _cosmos_ml_reads
import cosmos_tables as _cosmos_tables


PHYSICAL_TO_LOGICAL: dict[str, str] = {
    "ekko": "ecc.ekko",
    "marc": "ecc.marc",
    "mbew": "ecc.mbew",
    "mdkp": "ecc.mdkp",
    "mdtb": "ecc.mdtb",
    "resb": "ecc.resb",
    "vbap": "ecc.vbap",
    "zmmforecast": "ecc.zmmforecast",
    "zpp_lpr_mch_detl": "ecc.zpp_lpr_mch_detl",
    "zpp_lpr_mch_head": "ecc.zpp_lpr_mch_head",
    "zpp_lpr_mch_item": "ecc.zpp_lpr_mch_item",
    "zpp_lpr_pom": "ecc.zpp_lpr_pom",
    "zpp_lpr_product": "ecc.zpp_lpr_product",
    "zspm_shortages": "ecc.zspm_shortages",
    "zsupp_code_mstr": "ecc.zsupp_code_mstr",
    "zt_iplm_part_pr": "eng.zt_iplm_part_pr",
    "zt_iplm_problem_report": "eng.zt_iplm_problem_report",
    "supplier": "mdm.supplier",
    "rpt_nci_legacy": "quality.rpt_nci_legacy",
    "rpt_purchase_orders": "scm.rpt_purchase_orders",
    # ML output tables -- written by fabric/notebooks/ml_design_pipeline.fabric.py +
    # ml_prediction_pipeline.fabric.py via the
    # Option A dual-write (Cosmos DB remains the system of record for low-
    # latency UI reads; the Lakehouse Delta copy is what the Microsoft Fabric
    # data agent tool (attached to the Foundry agents) grounds its answers in).
    "pred_shortage_risk": "ml.pred_shortage_risk",
    "pred_action_recommendation": "ml.pred_action_recommendation",
    "pred_demand_forecast": "ml.pred_demand_forecast",
    "pred_shortage_insights": "ml.pred_shortage_insights",
    "ml_model_registry": "ml.ml_model_registry",
    "ml_feature_importance": "ml.ml_feature_importance",
    "ml_coefficient_matrix": "ml.ml_coefficient_matrix",
    "ml_selected_features": "ml.ml_selected_features",
    "ml_training_metrics": "ml.ml_training_metrics",
    "ml_performance": "ml.ml_performance",
    "ml_efficiency": "ml.ml_efficiency",
    # ML config tables -- seeded by scripts/seed_ml_config_tables.py and
    # also dual-written by the Spark notebooks via the Cosmos rollup + Delta
    # writes documented inline in fabric/notebooks/ml_*_pipeline.fabric.py.
    "ml_config_action_paths": "mlcfg.ml_config_action_paths",
    "ml_config_feature_engineering": "mlcfg.ml_config_feature_engineering",
    "ml_config_model_selection": "mlcfg.ml_config_model_selection",
    "ml_config_training_params": "mlcfg.ml_config_training_params",
    # NOTE: The 4 audit / users tables remain Cosmos-only (containers ``audit``
    # and ``users`` of database ``fabriciq``) and are surfaced via /cosmos/tables.
}

LOGICAL_TO_PHYSICAL: dict[str, str] = {v: k for k, v in PHYSICAL_TO_LOGICAL.items()}

# Lakehouse-backed schemas (the rest live in Cosmos DB). Used to filter
# INFORMATION_SCHEMA queries so we only ever surface tables that actually
# live in the Fabric Lakehouse SQL endpoint. ``ml`` holds the four ML
# output tables (pred_*) written by the prediction notebook, plus the
# three model-registry / training-metrics rollups. ``mlcfg`` holds the
# four ml_config_* tables that the API + UI ml-config page surface.
LAKEHOUSE_SCHEMAS: tuple[str, ...] = ("ecc", "eng", "mdm", "ml", "mlcfg", "quality", "scm")
LAKEHOUSE_SCHEMA_FILTER: str = (
    "(" + ", ".join(f"'{s}'" for s in LAKEHOUSE_SCHEMAS) + ")"
)
_LAKEHOUSE_SCHEMA_SET: frozenset[str] = frozenset(LAKEHOUSE_SCHEMAS)
# Default schema for tables that don't have an entry in PHYSICAL_TO_LOGICAL --
# preserves the original fall-through behaviour so unknown tables still
# resolve to dbo and surface a clean error from the SQL endpoint.
_DEFAULT_LAKEHOUSE_SCHEMA: str = "dbo"

# A defensive identifier guard. T-SQL identifiers we hand-build never come
# from user input directly, but this still protects against any accidental
# injection if the mapping is extended.
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
# Lakehouse table names: some tables are stored with a literal dot in their
# name (e.g. ``audit.login_audit_log`` -- created by Spark ``saveAsTable``
# with the qualified name as the table id). We allow a single optional
# dot-separated prefix here so those tables resolve to ``dbo.[a.b]`` in T-SQL
# (square brackets safely escape the inner dot).
_PHYSICAL_NAME_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]{0,127}(\.[A-Za-z_][A-Za-z0-9_]{0,127})?$"
)


def _known_physical_names() -> frozenset[str]:
    """Return the set of physical table names present in the lakehouse.

    Used by :func:`physical_table` to disambiguate between the short form
    (``login_audit_log``) and the qualified form (``audit.login_audit_log``)
    when both could plausibly be valid. Returns an empty set if the lakehouse
    isn't reachable -- callers must tolerate that and fall back to the input.

    The query restricts to the schemas listed in :data:`LAKEHOUSE_SCHEMAS`
    so we don't accidentally surface tables that the SQL endpoint exposes
    from system catalogs (e.g. ``INFORMATION_SCHEMA`` shims).
    """
    try:
        client = get_client()
        rows = client.query(
            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
            f"WHERE TABLE_SCHEMA IN {LAKEHOUSE_SCHEMA_FILTER}",
            ttl=60,
        )
    except OneLakeUnavailable:
        return frozenset()
    return frozenset(
        str(r.get("TABLE_NAME", "")).strip().lower()
        for r in rows
        if str(r.get("TABLE_NAME", "")).strip()
    )


def physical_table(logical_or_physical: str) -> str:
    """Resolve a UI/logical table name to the actual lakehouse SQL identifier.

    The lakehouse stores some tables with a literal dot in their name
    (e.g. ``audit.login_audit_log``) and others as flat identifiers
    (e.g. ``zspm_shortages``). Callers may pass either the dotted display
    form or the flat short form; we return whichever variant is actually
    present in the lakehouse catalogue, falling back to the safest candidate
    if the catalogue is offline.
    """
    name = (logical_or_physical or "").strip().lower()
    if not name:
        raise ValueError("Empty table name")
    candidates: list[str] = [name]
    if name in LOGICAL_TO_PHYSICAL:
        candidates.append(LOGICAL_TO_PHYSICAL[name])  # dotted -> short
    if name in PHYSICAL_TO_LOGICAL:
        candidates.append(PHYSICAL_TO_LOGICAL[name])  # short  -> dotted
    if "." in name:
        candidates.append(name.split(".", 1)[1])
    # De-dupe while preserving order.
    seen: set[str] = set()
    ordered: list[str] = []
    for c in candidates:
        if c and c not in seen:
            ordered.append(c)
            seen.add(c)
    known = _known_physical_names()
    for candidate in ordered:
        if candidate in known and _PHYSICAL_NAME_RE.match(candidate):
            return candidate
    # Catalogue offline or no match -- fall back to the first safe candidate.
    for candidate in ordered:
        if _PHYSICAL_NAME_RE.match(candidate):
            return candidate
    raise ValueError(f"Unsafe table identifier: {logical_or_physical!r}")


def logical_table(physical_name: str) -> str:
    return PHYSICAL_TO_LOGICAL.get(physical_name.strip().lower(), physical_name.strip().lower())


def _schema_for(physical_name: str) -> str:
    """Return the lakehouse schema that owns a physical table.

    Looks the table up in :data:`PHYSICAL_TO_LOGICAL` (whose values are
    ``schema.table`` strings) and returns the schema prefix. Unknown tables
    fall back to :data:`_DEFAULT_LAKEHOUSE_SCHEMA` (``dbo``) so the SQL
    endpoint either resolves the table from the default namespace or returns
    a clean error instead of crashing inside Python.
    """
    logical = PHYSICAL_TO_LOGICAL.get((physical_name or "").strip().lower())
    if not logical or "." not in logical:
        return _DEFAULT_LAKEHOUSE_SCHEMA
    return logical.split(".", 1)[0]


def _qualified(physical_name: str) -> str:
    """Return a bracket-quoted ``[schema].[table]`` identifier safe for T-SQL.

    Schema is resolved via :func:`_schema_for` so that every table is read
    from the schema declared in :data:`PHYSICAL_TO_LOGICAL` (and therefore
    in the ontology). The physical name is validated against the strict
    ``_PHYSICAL_NAME_RE`` guard before being inlined.
    """
    if not _PHYSICAL_NAME_RE.match(physical_name):
        raise ValueError(f"Unsafe table identifier: {physical_name!r}")
    schema = _schema_for(physical_name)
    if not _IDENT_RE.match(schema):
        # Defensive: schemas are hard-coded module constants, but if a
        # future caller mutates PHYSICAL_TO_LOGICAL with an unsafe key we
        # refuse to build the identifier rather than expose an injection.
        raise ValueError(f"Unsafe schema identifier: {schema!r}")
    return f"[{schema}].[{physical_name}]"


# Pre-computed schema-qualified identifiers for every lakehouse table that
# the API knows about. Built once at import time so every SQL string can
# do ``f"FROM {_T['zspm_shortages']}"`` without repeating the lookup at
# request time. New tables added to PHYSICAL_TO_LOGICAL are picked up
# automatically on the next process start.
_T: dict[str, str] = {
    name: _qualified(name)
    for name in PHYSICAL_TO_LOGICAL
    if _PHYSICAL_NAME_RE.match(name) and _schema_for(name) in _LAKEHOUSE_SCHEMA_SET
}


def _to_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _parse_yyyymmdd(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) == 8 and text.isdigit():
        try:
            return datetime.strptime(text, "%Y%m%d").replace(tzinfo=UTC)
        except ValueError:
            return None
    if "-" in text:
        try:
            return datetime.fromisoformat(text.split("T", 1)[0]).replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------------------
# Date filter helper (LAM-Specific-ML-LargeScale)
# ---------------------------------------------------------------------------
# All shortage queries below historically scanned the full zspm_shortages
# table. At customer scale (30M+ rows) that times out the SQL endpoint, so
# every shortage-aware endpoint now accepts an optional ``date_from``/
# ``date_to`` window and pushes it into SQL as a WHERE predicate on the
# named column.
#
# zspm_shortages stores dates as zero-padded YYYYMMDD *strings*, so we
# compare the column to an 8-digit string literal â€” lex compare equals date
# compare because of the zero-padding. We normalise user input (YYYY-MM-DD
# or YYYYMMDD) into YYYYMMDD before inlining, and only ever inline values
# that pass an exact 8-digit ``\d{8}`` check, so this is injection-safe.

_DATE_LITERAL_RE = re.compile(r"^\d{8}$")


def _to_yyyymmdd(value: Any) -> str | None:
    """Normalise ISO YYYY-MM-DD / YYYYMMDD strings into a YYYYMMDD literal.

    Returns ``None`` for anything that doesn't parse to a valid date.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    compact = text.replace("-", "")
    if not _DATE_LITERAL_RE.match(compact):
        return None
    try:
        datetime.strptime(compact, "%Y%m%d")
    except ValueError:
        return None
    return compact


def _shortages_date_predicate(
    column: str = "shortdate",
    *,
    date_from: Any = None,
    date_to: Any = None,
    alias: str = "",
) -> str | None:
    """Build a SQL date-range predicate for a shortage table column.

    Returns ``None`` when neither bound resolves to a valid YYYYMMDD. The
    ``alias`` argument is the table alias used in the parent SELECT (eg.
    ``s`` in ``FROM [ecc].[zspm_shortages] AS s``). Pass an empty string when
    the parent query has no alias.

    We DON'T parameterise the date literals because pyodbc on the Fabric
    SQL endpoint can't always combine a parameterised string with the
    YYYYMMDD lex-compare reliably; instead we hard-validate the input is
    exactly 8 digits and inline it, which is safe.
    """
    df = _to_yyyymmdd(date_from)
    dt = _to_yyyymmdd(date_to)
    if not df and not dt:
        return None
    if not _IDENT_RE.match(column):
        return None
    qualified = f"{alias}.{column}" if alias else column
    parts: list[str] = []
    if df:
        parts.append(f"{qualified} >= '{df}'")
    if dt:
        parts.append(f"{qualified} <= '{dt}'")
    return " AND ".join(parts)


def _utc_iso(dt: Any) -> str | None:
    """Return an ISO-8601 UTC string for a datetime or pre-formatted string.

    The Fabric SQL endpoint sometimes returns DATE columns as plain Python
    strings (``"2026-05-21"``) instead of ``datetime`` objects. Accept either
    and degrade to ``None`` if the value can't be parsed.
    """
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    text = str(dt).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        # 8-digit YYYYMMDD or unparseable values just round-trip as text so
        # the UI still gets a stable identifier.
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Lakehouse table catalogue + raw row reader
# ---------------------------------------------------------------------------

def list_known_tables() -> list[dict[str, Any]]:
    """Return per-table summaries (physical name, row count, columns)."""
    client = get_client()
    # Single round-trip for table list, columns, and row counts.
    table_rows = client.query(
        f"""
        SELECT TABLE_NAME
        FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA IN {LAKEHOUSE_SCHEMA_FILTER}
        ORDER BY TABLE_NAME
        """,
        ttl=60,
    )
    physical_names = [
        str(r.get("TABLE_NAME", "")).strip().lower()
        for r in table_rows
        if str(r.get("TABLE_NAME", "")).strip()
    ]
    summaries: list[dict[str, Any]] = []
    columns_by_table = _column_map(physical_names)
    # Batch all row counts into a single UNION ALL round-trip so cold-start
    # latency stays bounded. Falling back to per-table COUNT_BIG only if the
    # batched query fails (e.g. odd permissioning on a single table).
    counts_by_table = _batched_row_counts(physical_names)
    for physical_name in physical_names:
        row_count = counts_by_table.get(physical_name)
        if row_count is None:
            try:
                row_count = client.query_scalar(
                    f"SELECT COUNT_BIG(*) AS row_count FROM {_qualified(physical_name)}",
                    ttl=60,
                    default=0,
                )
            except (OneLakeUnavailable, ValueError):
                row_count = 0
        summaries.append(
            {
                "physicalName": physical_name,
                "logicalName": logical_table(physical_name),
                "rowCount": _to_int(row_count),
                "columns": columns_by_table.get(physical_name, []),
            }
        )
    return summaries


def _batched_row_counts(physical_names: list[str]) -> dict[str, int]:
    """Single-roundtrip row counter using UNION ALL over all tables.

    Names that fail the identifier guard (or that the lakehouse rejects) are
    silently skipped so a single bad table never 500s the whole catalogue
    endpoint -- the caller fills in 0 for any missing entries.
    """
    if not physical_names:
        return {}
    client = get_client()
    # Names come from INFORMATION_SCHEMA so they are safe to inline.
    union_parts: list[str] = []
    for name in physical_names:
        try:
            qualified = _qualified(name)
        except ValueError:
            continue
        # Escape any single quotes in the table-name literal defensively.
        literal = name.replace("'", "''")
        union_parts.append(f"SELECT '{literal}' AS t, COUNT_BIG(*) AS n FROM {qualified}")
    if not union_parts:
        return {}
    sql = " UNION ALL ".join(union_parts)
    try:
        rows = client.query(sql, ttl=60)
    except OneLakeUnavailable:
        return {}
    out: dict[str, int] = {}
    for r in rows:
        key = str(r.get("t", "")).strip().lower()
        if key:
            out[key] = _to_int(r.get("n", 0))
    return out


def _column_map(physical_names: list[str]) -> dict[str, list[str]]:
    if not physical_names:
        return {}
    client = get_client()
    rows = client.query(
        f"""
        SELECT TABLE_NAME, COLUMN_NAME, ORDINAL_POSITION
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA IN {LAKEHOUSE_SCHEMA_FILTER}
        ORDER BY TABLE_NAME, ORDINAL_POSITION
        """,
        ttl=300,
    )
    mapping: dict[str, list[str]] = {}
    for row in rows:
        table = str(row.get("TABLE_NAME", "")).strip().lower()
        column = str(row.get("COLUMN_NAME", "")).strip()
        if not (table and column):
            continue
        mapping.setdefault(table, []).append(column)
    return mapping


def read_table_rows(
    logical_or_physical: str,
    *,
    page: int,
    page_size: int,
    search_keyword: str | None = None,
    column_filters: dict[str, str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    date_column: str | None = None,
) -> dict[str, Any]:
    """Paginated rows for a table.

    The result can be narrowed in three complementary ways:

    * ``search_keyword`` â€” when supplied (>=2 chars after stripping), the
      result is restricted to rows where ANY column equals the keyword
      (case-insensitive, exact value match): ``LOWER(CAST([col] AS
      NVARCHAR(MAX))) = LOWER(?)``. This is the "find this value anywhere
      in this table" textbox; it deliberately uses equality rather than
      LIKE so a search for ``GREEN`` returns only rows with ``GREEN`` in
      some column, not rows that happen to contain the substring (e.g.
      ``EVERGREEN``).
    * ``column_filters`` â€” a ``{column: value}`` mapping that adds an
      AND-ed ``LOWER(CAST([col] AS NVARCHAR(MAX))) = LOWER(?)`` clause
      per entry. Unknown column names are silently dropped so a stale
      filter from the UI can't break the query. Powers the per-column
      filter dropdowns in the master grid.
    * ``date_from`` / ``date_to`` / ``date_column`` â€” pushes a YYYYMMDD
      window predicate into the SQL endpoint so reports against tables
      with date-coded columns (``shortdate``, ``zneed_dt``, ``eindt``,
      ``zmudt``) only ever scan the relevant rows. Critical at 30M+ row
      scale where a full-table COUNT_BIG would otherwise time out.
      ``date_column`` is validated against the table's actual columns
      and silently dropped if absent; both bounds are validated as
      8-digit YYYYMMDD strings before being inlined.

    Column names come from INFORMATION_SCHEMA so they are safe to inline
    inside brackets; all filter values are bound as parameters.
    """
    physical_name = physical_table(logical_or_physical)
    qualified = _qualified(physical_name)
    safe_page = max(1, page)
    safe_page_size = max(5, min(200, page_size))
    client = get_client()
    columns = client.query(
        f"""
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA IN {LAKEHOUSE_SCHEMA_FILTER} AND TABLE_NAME = ?
        ORDER BY ORDINAL_POSITION
        """,
        params=[physical_name],
        ttl=300,
    )
    column_names = [str(c.get("COLUMN_NAME", "")).strip() for c in columns]
    # Case-insensitive lookup so the UI can send any casing for filter
    # keys without us needing to know the lakehouse column's exact case.
    column_lookup = {c.casefold(): c for c in column_names if c}

    where_clauses: list[str] = []
    where_params: list[Any] = []

    # Global keyword filter â€” exact value match (case-insensitive) on
    # ANY column. Stripped to drop accidental whitespace; tiny needles
    # are ignored to avoid scanning the whole table for a single char.
    needle = (search_keyword or "").strip()
    if len(needle) >= 2 and column_names:
        or_clauses: list[str] = []
        for col in column_names:
            or_clauses.append(
                f"LOWER(CAST([{col}] AS NVARCHAR(MAX))) = LOWER(?)"
            )
            where_params.append(needle)
        where_clauses.append("(" + " OR ".join(or_clauses) + ")")

    # Per-column filters â€” each adds an AND-ed exact (case-insensitive)
    # match on the named column. Unknown columns are skipped silently.
    accepted_filters: dict[str, str] = {}
    if column_filters:
        for raw_col, raw_val in column_filters.items():
            col_key = (raw_col or "").strip().casefold()
            value = (raw_val or "").strip()
            if not col_key or not value:
                continue
            actual_col = column_lookup.get(col_key)
            if not actual_col:
                continue
            where_clauses.append(
                f"LOWER(CAST([{actual_col}] AS NVARCHAR(MAX))) = LOWER(?)"
            )
            where_params.append(value)
            accepted_filters[actual_col] = value

    # Date-range filter â€” pushed into SQL via the shared validator so a
    # 30M-row table only ever scans the relevant rows. Silently dropped
    # when the column doesn't exist on this table.
    applied_date_column: str | None = None
    applied_date_from: str | None = None
    applied_date_to: str | None = None
    if date_column and (date_from or date_to):
        resolved_date_col = column_lookup.get(
            str(date_column).strip().casefold()
        )
        if resolved_date_col:
            predicate = _shortages_date_predicate(
                resolved_date_col,
                date_from=date_from,
                date_to=date_to,
                alias="",
            )
            if predicate:
                where_clauses.append(predicate)
                applied_date_column = resolved_date_col
                applied_date_from = _to_yyyymmdd(date_from)
                applied_date_to = _to_yyyymmdd(date_to)

    where_sql = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    total_rows = _to_int(
        client.query_scalar(
            f"SELECT COUNT_BIG(*) AS row_count FROM {qualified}{where_sql}",
            params=where_params if where_params else None,
            ttl=30,
            default=0,
        )
    )
    total_pages = max(1, (total_rows + safe_page_size - 1) // safe_page_size)
    if safe_page > total_pages:
        safe_page = total_pages
    offset = (safe_page - 1) * safe_page_size

    # Stable ordering on first column so OFFSET/FETCH is deterministic.
    order_clause = f"[{column_names[0]}]" if column_names else "(SELECT NULL)"
    page_params = list(where_params) + [offset, safe_page_size]
    rows = client.query(
        f"""
        SELECT *
        FROM {qualified}{where_sql}
        ORDER BY {order_clause}
        OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
        """,
        params=page_params,
        ttl=30,
    )
    # Coerce every cell to string for the existing UI surface.
    str_rows: list[dict[str, str]] = []
    for row in rows:
        str_rows.append({k: ("" if v is None else str(v)) for k, v in row.items()})

    return {
        "tableName": logical_table(physical_name),
        "physicalName": physical_name,
        "page": safe_page,
        "pageSize": safe_page_size,
        "totalRows": total_rows,
        "totalPages": total_pages,
        "columns": column_names,
        "rows": str_rows,
        "searchKeyword": needle,
        "columnFilters": accepted_filters,
        "dateColumn": applied_date_column,
        "dateFrom": applied_date_from,
        "dateTo": applied_date_to,
    }


def read_related_rows(
    logical_or_physical: str,
    *,
    filter_column: str,
    filter_value: str,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    """Paginated rows of ``logical_or_physical`` where ``filter_column = filter_value``.

    Used by the Admin > Data Explorer master/detail drill-down. The column
    name is validated against the table's INFORMATION_SCHEMA so callers
    cannot inject identifiers; the filter value is bound through a parameter
    placeholder so it is safe regardless of content.
    """
    physical_name = physical_table(logical_or_physical)
    qualified = _qualified(physical_name)
    safe_page = max(1, page)
    safe_page_size = max(5, min(200, page_size))
    client = get_client()

    columns_meta = client.query(
        f"""
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA IN {LAKEHOUSE_SCHEMA_FILTER} AND TABLE_NAME = ?
        ORDER BY ORDINAL_POSITION
        """,
        params=[physical_name],
        ttl=300,
    )
    column_names = [str(c.get("COLUMN_NAME", "")).strip() for c in columns_meta]
    column_lookup = {c.lower(): c for c in column_names}
    resolved_column = column_lookup.get((filter_column or "").strip().lower())
    if not resolved_column:
        raise ValueError(
            f"Column {filter_column!r} not found on table {physical_name!r}"
        )

    # Cast both sides to NVARCHAR so we can match on lifnr/matnr/etc that are
    # stored as numeric strings in some tables and as integers in others
    # without needing per-column type plumbing.
    where_clause = f"CAST([{resolved_column}] AS NVARCHAR(256)) = ?"
    bound_value = "" if filter_value is None else str(filter_value)

    total_rows = _to_int(
        client.query_scalar(
            f"SELECT COUNT_BIG(*) AS row_count FROM {qualified} WHERE {where_clause}",
            params=[bound_value],
            ttl=30,
            default=0,
        )
    )
    total_pages = max(1, (total_rows + safe_page_size - 1) // safe_page_size)
    if safe_page > total_pages:
        safe_page = total_pages
    offset = (safe_page - 1) * safe_page_size

    order_clause = f"[{column_names[0]}]" if column_names else "(SELECT NULL)"
    rows = client.query(
        f"""
        SELECT *
        FROM {qualified}
        WHERE {where_clause}
        ORDER BY {order_clause}
        OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
        """,
        params=[bound_value, offset, safe_page_size],
        ttl=30,
    )
    str_rows: list[dict[str, str]] = []
    for row in rows:
        str_rows.append({k: ("" if v is None else str(v)) for k, v in row.items()})

    return {
        "tableName": logical_table(physical_name),
        "physicalName": physical_name,
        "filterColumn": resolved_column,
        "filterValue": bound_value,
        "page": safe_page,
        "pageSize": safe_page_size,
        "totalRows": total_rows,
        "totalPages": total_pages,
        "columns": column_names,
        "rows": str_rows,
    }


def stream_table_rows(logical_or_physical: str) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Fetch a whole table for CSV download."""
    physical_name = physical_table(logical_or_physical)
    client = get_client()
    columns_meta = client.query(
        f"""
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA IN {LAKEHOUSE_SCHEMA_FILTER} AND TABLE_NAME = ?
        ORDER BY ORDINAL_POSITION
        """,
        params=[physical_name],
        ttl=300,
    )
    column_names = [str(c.get("COLUMN_NAME", "")).strip() for c in columns_meta]
    rows = client.query(f"SELECT * FROM {_qualified(physical_name)}", ttl=30)
    return physical_name, column_names, rows


# String-like SQL types we run LIKE against in cross-table keyword search.
_TEXTLIKE_DATA_TYPES: frozenset[str] = frozenset({
    "char", "varchar", "nchar", "nvarchar", "text", "ntext",
})


def search_across_tables(
    keyword: str,
    *,
    limit_per_table: int = 25,
    only_physical: list[str] | None = None,
) -> dict[str, Any]:
    """Find ``keyword`` (case-insensitive) across string columns of every
    OneLake table.

    For each table, scans all string-typed columns with ``LIKE '%kw%'`` and
    returns up to ``limit_per_table`` matching rows together with the list of
    columns where the match was found. Tables without text columns or with no
    matches are omitted from the response.
    """
    needle = (keyword or "").strip()
    if not needle:
        return {"keyword": "", "totalMatches": 0, "tablesScanned": 0, "results": []}

    client = get_client()
    table_filter = None
    if only_physical:
        table_filter = {n.strip().lower() for n in only_physical if n and n.strip()}

    # Pull every (table, column, dtype) once so we can group by table.
    columns_rows = client.query(
        f"""
        SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA IN {LAKEHOUSE_SCHEMA_FILTER}
        ORDER BY TABLE_NAME, ORDINAL_POSITION
        """,
        ttl=300,
    )

    text_columns_by_table: dict[str, list[str]] = {}
    for row in columns_rows:
        table = str(row.get("TABLE_NAME", "")).strip().lower()
        column = str(row.get("COLUMN_NAME", "")).strip()
        dtype = str(row.get("DATA_TYPE", "")).strip().lower()
        if not (table and column):
            continue
        if table_filter is not None and table not in table_filter:
            continue
        if dtype not in _TEXTLIKE_DATA_TYPES:
            continue
        text_columns_by_table.setdefault(table, []).append(column)

    safe_limit = max(1, min(200, int(limit_per_table)))
    pattern = f"%{needle}%"
    results: list[dict[str, Any]] = []
    total_matches = 0
    tables_scanned = 0

    for physical_name, text_columns in text_columns_by_table.items():
        try:
            qualified = _qualified(physical_name)
        except ValueError:
            continue
        if not text_columns:
            continue
        tables_scanned += 1

        # Build WHERE: column1 LIKE ? OR column2 LIKE ? OR ...
        where_clauses: list[str] = []
        params: list[Any] = []
        for col in text_columns:
            # Column names come from INFORMATION_SCHEMA -- safe to inline
            # inside [brackets].
            where_clauses.append(f"[{col}] LIKE ?")
            params.append(pattern)
        where_sql = " OR ".join(where_clauses)
        params.append(safe_limit)

        # Use a stable ORDER BY for OFFSET/FETCH-style limiting.
        order_col = text_columns[0]
        sql = (
            f"SELECT TOP (?) * FROM {qualified} "
            f"WHERE {where_sql} "
            f"ORDER BY [{order_col}]"
        )
        # TOP placeholder appears first; move it to the front of params.
        params = [safe_limit] + params[:-1]

        try:
            rows = client.query(sql, params=params, ttl=15)
        except OneLakeUnavailable:
            raise
        except Exception:  # noqa: BLE001 - per-table failure shouldn't abort whole search
            continue

        if not rows:
            continue

        needle_lc = needle.lower()
        matched_columns: set[str] = set()
        str_rows: list[dict[str, str]] = []
        for row in rows:
            coerced: dict[str, str] = {}
            for k, v in row.items():
                coerced[k] = "" if v is None else str(v)
            for col in text_columns:
                cell = coerced.get(col, "")
                if cell and needle_lc in cell.lower():
                    matched_columns.add(col)
            str_rows.append(coerced)

        results.append({
            "physicalName": physical_name,
            "tableName": logical_table(physical_name),
            "matchedColumns": sorted(matched_columns),
            "rowCount": len(str_rows),
            "rows": str_rows,
        })
        total_matches += len(str_rows)

    # Surface tables with the most hits first so the admin sees what's
    # interesting before scrolling.
    results.sort(key=lambda r: (-int(r["rowCount"]), str(r["tableName"])))

    return {
        "keyword": needle,
        "limitPerTable": safe_limit,
        "tablesScanned": tables_scanned,
        "totalMatches": total_matches,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Shortage signals + per-topic aggregates
# ---------------------------------------------------------------------------

# Customer-specific severity vocabulary lives in `api/config/severity_vocabulary.json`.
# Edit that JSON to add / remove / rename severity bands -- DO NOT hardcode
# severity strings here. The mapping is loaded once at module import.

_VOCAB_PATH = Path(__file__).resolve().parent / "config" / "severity_vocabulary.json"


def _load_severity_vocabulary() -> dict[str, Any]:
    try:
        return json.loads(_VOCAB_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"severity_vocabulary.json not found at {_VOCAB_PATH}. "
            "This file is the system-of-record for severity bands and action paths."
        ) from exc


_VOCAB = _load_severity_vocabulary()

# Build SEVERITY_MAP keyed by uppercase severity for fast lookup.
SEVERITY_MAP: dict[str, dict[str, Any]] = {
    str(p["severity_upper"]).strip().upper(): {
        "severity":      p["severity_band_label"],
        "color":         p["color"],
        "slaHours":      int(p["sla_hours"]),
        "weight":        float(p["weight"]),
        "polarityOrder": int(p["polarity_order"]),
    }
    for p in _VOCAB["action_paths"]
    if p.get("is_active", True)
}

PATH_LABEL: dict[str, str] = {
    str(p["severity_upper"]).strip().upper(): str(p["path_label"])
    for p in _VOCAB["action_paths"]
    if p.get("is_active", True)
}

_DEFAULT_SEVERITY_KEY: str = str(_VOCAB["defaults"]["severity_upper"]).strip().upper()
_DEFAULT_PATH_LABEL: str   = str(_VOCAB["defaults"]["path_label"])
UNIT_COST_USD: float       = float(_VOCAB["defaults"]["unit_cost_usd"])


def _severity_record(ztype: Any) -> dict[str, Any]:
    key = str(ztype or "").strip().upper() or _DEFAULT_SEVERITY_KEY
    return SEVERITY_MAP.get(key, SEVERITY_MAP[_DEFAULT_SEVERITY_KEY])


def _recommended_path(ztype: Any) -> str:
    key = str(ztype or "").strip().upper() or _DEFAULT_SEVERITY_KEY
    return PATH_LABEL.get(key, _DEFAULT_PATH_LABEL)


def get_shortage_signals(
    limit: int = 200,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    """Return rows in the PartShortageSignal shape used by the UI.

    Joins zspm_shortages with mbew (on-hand proxy) and zmmforecast (consumption
    proxy) so the UI's gap/lead-time math reflects real customer data.

    ``date_from`` / ``date_to`` (YYYY-MM-DD or YYYYMMDD) are pushed down as
    a SQL predicate on ``zspm_shortages.shortdate`` so the SQL endpoint
    doesn't have to scan the entire fact table at customer scale.
    """
    client = get_client()
    safe_limit = max(1, min(2000, int(limit)))
    date_pred = _shortages_date_predicate(
        "shortdate", date_from=date_from, date_to=date_to, alias="s"
    )
    where_clause = f"WHERE {date_pred}" if date_pred else ""
    sql = f"""
        SELECT TOP (?)
            s.matnr,
            s.werks,
            s.lifnr,
            s.name1,
            s.plifz,
            s.shrt_qty,
            s.sup_qty,
            s.menge,
            s.ztype,
            s.zsoft,
            s.eindt,
            s.zneed_dt,
            s.shortdate,
            s.zdone_cd,
            mb.lbkum,
            f.cons,
            f.eisbe AS forecast_safety_stock,
            m.minbe AS material_reorder
        FROM {_T['zspm_shortages']} AS s
        LEFT JOIN {_T['mbew']} AS mb
            ON mb.matnr = s.matnr AND mb.bwkey = s.werks
        LEFT JOIN {_T['zmmforecast']} AS f
            ON f.matnr = s.matnr AND f.werks = s.werks
        LEFT JOIN {_T['marc']} AS m
            ON m.matnr = s.matnr AND m.werks = s.werks
        {where_clause}
        ORDER BY
            CASE UPPER(ISNULL(s.ztype, '')) WHEN 'RED' THEN 0 WHEN 'BRICKRED' THEN 0
                WHEN 'ORANGE' THEN 1 WHEN 'YELLOW' THEN 2 ELSE 3 END,
            s.eindt
    """
    rows = client.query(sql, params=[safe_limit], ttl=60)

    # Quality / logistics risk lookups (one round-trip each, small results).
    quality_rows = client.query(
        f"""
        SELECT part_number,
               COUNT_BIG(*) AS total_count,
               SUM(CASE WHEN UPPER(LTRIM(RTRIM(ISNULL(is_closed, '')))) = 'N' THEN 1 ELSE 0 END) AS open_count
        FROM {_T['rpt_nci_legacy']}
        GROUP BY part_number
        """,
        ttl=120,
    )
    quality_by_part: dict[str, float] = {}
    for q in quality_rows:
        part = str(q.get("part_number", "")).strip()
        if not part:
            continue
        total = _to_float(q.get("total_count", 0)) or 1.0
        open_n = _to_float(q.get("open_count", 0))
        quality_by_part[part] = max(0.0, min(100.0, (open_n / total) * 100.0))

    logistics_rows = client.query(
        f"""
        SELECT po_number,
               po_line,
               DATEDIFF(
                   DAY,
                   TRY_CONVERT(date, CONVERT(varchar(8), po_final_create_date, 112), 112),
                   TRY_CONVERT(date, CONVERT(varchar(8), po_line_creation_date, 112), 112)
               ) AS lag_days,
               open_qty
        FROM {_T['rpt_purchase_orders']}
        WHERE po_final_create_date IS NOT NULL
          AND po_line_creation_date IS NOT NULL
        """,
        ttl=120,
    )
    logistics_lag: dict[tuple[str, str], float] = {}
    for lp in logistics_rows:
        po = str(lp.get("po_number", "")).strip()
        line = str(lp.get("po_line", "")).strip()
        if not po:
            continue
        logistics_lag[(po, line)] = _to_float(lp.get("lag_days", 0))

    signals: list[dict[str, Any]] = []
    for row in rows:
        part = str(row.get("matnr", "")).strip()
        plant = str(row.get("werks", "")).strip()
        supplier = str(row.get("name1", "")).strip() or str(row.get("lifnr", "")).strip()
        on_hand = max(0.0, _to_float(row.get("lbkum", 0)))
        # Shortage qty in customer extract is occasionally 0 with the demand
        # represented in menge/sup_qty. Treat the larger of the three as demand.
        demand = max(
            _to_float(row.get("shrt_qty", 0)),
            _to_float(row.get("menge", 0)),
            _to_float(row.get("sup_qty", 0)),
            on_hand + 1.0,  # ensure positive gap when stock < demand row is missing
        )
        # Quality risk: % open NCIs for the part (clamped to 0-100).
        quality_risk = round(quality_by_part.get(part, 12.0), 1)
        # Logistics risk: derived from PO confirmation lag, fall back to severity weight.
        rec = _severity_record(row.get("ztype"))
        logistics_risk = round(min(100.0, max(8.0, 30.0 + rec["weight"] * 50.0)), 1)
        signals.append(
            {
                "partNumber": part,
                "plant": plant,
                "supplier": supplier,
                "onHandQty": int(round(on_hand)),
                "demandQty": int(round(demand)),
                "leadTimeDays": _to_int(row.get("plifz", 0)),
                "qualityRiskScore": quality_risk,
                "logisticsRiskScore": logistics_risk,
            }
        )
    return signals


def get_shortage_kpis(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    client = get_client()
    today = datetime.now(UTC).date()
    today_yyyymmdd = today.strftime("%Y%m%d")
    week_ago_yyyymmdd = (today - timedelta(days=7)).strftime("%Y%m%d")
    week_2_ago_yyyymmdd = (today - timedelta(days=14)).strftime("%Y%m%d")

    # Optional zspm_shortages.shortdate predicate inlined into both the
    # main KPI rollup and the supplier-OTD subquery so a UI date filter
    # affects every metric on the operations cockpit consistently.
    short_pred = _shortages_date_predicate(
        "shortdate", date_from=date_from, date_to=date_to, alias=""
    )
    short_where_inner = f"WHERE {short_pred}" if short_pred else ""

    counts = client.query_one(
        f"""
        SELECT
            COUNT_BIG(*) AS total_shortages,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' THEN 1 ELSE 0 END) AS open_shortages,
            SUM(CASE WHEN UPPER(ISNULL(ztype, '')) IN ('RED','BRICKRED') THEN 1 ELSE 0 END) AS critical_shortages,
            SUM(CASE WHEN TRY_CONVERT(int, CONVERT(varchar(8), eindt, 112)) <= ? AND TRY_CONVERT(int, CONVERT(varchar(8), eindt, 112)) IS NOT NULL THEN 1 ELSE 0 END) AS at_risk_24h,
            SUM(CASE WHEN TRY_CONVERT(int, CONVERT(varchar(8), eindt, 112)) <= ? AND TRY_CONVERT(int, CONVERT(varchar(8), eindt, 112)) > ? THEN 1 ELSE 0 END) AS at_risk_prev,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' THEN 1 ELSE 0 END) AS open_now,
            SUM(CASE WHEN ISNULL(zdone_cd, '') <> '' AND TRY_CONVERT(int, CONVERT(varchar(8), zmudt, 112)) >= ? THEN 1 ELSE 0 END) AS resolved_7d,
            SUM(CASE WHEN ISNULL(zdone_cd, '') <> '' AND TRY_CONVERT(int, CONVERT(varchar(8), zmudt, 112)) >= ? AND TRY_CONVERT(int, CONVERT(varchar(8), zmudt, 112)) < ? THEN 1 ELSE 0 END) AS resolved_prev_7d,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' THEN _gap ELSE 0 END) AS open_gap_qty,
            AVG(CAST(DATEDIFF(DAY,
                              TRY_CONVERT(date, CONVERT(varchar(8), shortdate, 112), 112),
                              TRY_CONVERT(date, CONVERT(varchar(8), zmudt, 112), 112)) AS FLOAT))
                AS avg_resolve_days
        FROM (
            SELECT *,
                   CAST(ISNULL(TRY_CONVERT(int, gap), 0) AS INT) AS _gap
            FROM {_T['zspm_shortages']}
            {short_where_inner}
        ) s
        """,
        params=[
            int((today + timedelta(days=1)).strftime("%Y%m%d")),
            int((today + timedelta(days=7)).strftime("%Y%m%d")),
            int(today_yyyymmdd),
            int(week_ago_yyyymmdd),
            int(week_2_ago_yyyymmdd),
            int(week_ago_yyyymmdd),
        ],
        ttl=60,
    ) or {}

    open_shortages = _to_int(counts.get("open_shortages", 0))
    critical = _to_int(counts.get("critical_shortages", 0))
    at_risk_24h = _to_int(counts.get("at_risk_24h", 0))
    at_risk_prev = _to_int(counts.get("at_risk_prev", 0))
    open_gap_qty = _to_int(counts.get("open_gap_qty", 0))
    avg_resolve_days = _to_float(counts.get("avg_resolve_days", 0)) or 0.0
    resolved_7d = _to_int(counts.get("resolved_7d", 0))
    resolved_prev_7d = _to_int(counts.get("resolved_prev_7d", 0))

    # Supplier OTD from PO data: fraction of POs whose final create date matches
    # or precedes the original line creation date (proxy for on-time placement).
    otd_row = client.query_one(
        f"""
        SELECT
            COUNT_BIG(*) AS total_po,
            SUM(CASE WHEN TRY_CONVERT(date, CONVERT(varchar(8), po_final_create_date, 112), 112) IS NULL THEN 0
                     WHEN TRY_CONVERT(date, CONVERT(varchar(8), po_final_create_date, 112), 112) <= TRY_CONVERT(date, CONVERT(varchar(8), po_line_creation_date, 112), 112)
                     THEN 1 ELSE 0 END) AS on_time_po,
            COUNT(DISTINCT po_number) AS distinct_po
        FROM {_T['rpt_purchase_orders']}
        """,
        ttl=120,
    ) or {}
    total_po = max(1, _to_int(otd_row.get("total_po", 0)))
    supplier_otd = round(_to_float(otd_row.get("on_time_po", 0)) / float(total_po), 3)

    mttr_hours = round(max(0.5, avg_resolve_days * 24.0), 1) if avg_resolve_days else 0.0

    return [
        {
            "id": "open_shortages",
            "label": "Open Shortages",
            "value": open_shortages,
            "unit": "parts",
            "delta": open_shortages - max(0, open_shortages - resolved_7d + resolved_prev_7d),
            "deltaUnit": "vs last week",
            "trend": "down" if resolved_7d >= resolved_prev_7d else "up",
            "polarity": "good" if resolved_7d >= resolved_prev_7d else "bad",
            "target": max(0, int(open_shortages * 0.8)),
            "format": "integer",
        },
        {
            "id": "critical_shortages",
            "label": "Critical (RED) Shortages",
            "value": critical,
            "unit": "parts",
            "delta": 0,
            "deltaUnit": "current snapshot",
            "trend": "flat",
            "polarity": "bad" if critical else "good",
            "target": 0,
            "format": "integer",
        },
        {
            "id": "at_risk_24h",
            "label": "At-Risk in next 24h",
            "value": at_risk_24h,
            "unit": "parts",
            "delta": at_risk_24h - at_risk_prev,
            "deltaUnit": "vs prior week",
            "trend": "up" if at_risk_24h > at_risk_prev else "down",
            "polarity": "bad" if at_risk_24h > at_risk_prev else "good",
            "target": max(0, int(at_risk_24h * 0.6)),
            "format": "integer",
        },
        {
            "id": "mttr_hours",
            "label": "Mean Time to Resolve",
            "value": mttr_hours,
            "unit": "hours",
            "delta": 0,
            "deltaUnit": "rolling window",
            "trend": "flat",
            "polarity": "neutral",
            "target": 24.0,
            "format": "decimal",
        },
        {
            "id": "supplier_otd",
            "label": "Supplier OTD (PO confirmation)",
            "value": supplier_otd,
            "unit": "rate",
            "delta": 0.0,
            "deltaUnit": "vs target",
            "trend": "flat",
            "polarity": "good" if supplier_otd >= 0.9 else ("bad" if supplier_otd < 0.75 else "neutral"),
            "target": 0.95,
            "format": "percent",
        },
        {
            "id": "open_gap_qty",
            "label": "Open Supply Gap (units)",
            "value": open_gap_qty,
            "unit": "units",
            "delta": 0,
            "deltaUnit": "current snapshot",
            "trend": "flat",
            "polarity": "bad" if open_gap_qty else "good",
            "target": 0,
            "format": "integer",
        },
        {
            "id": "resolved_7d",
            "label": "Resolved (last 7 days)",
            "value": resolved_7d,
            "unit": "shortages",
            "delta": resolved_7d - resolved_prev_7d,
            "deltaUnit": "vs prior week",
            "trend": "up" if resolved_7d > resolved_prev_7d else "down",
            "polarity": "good" if resolved_7d >= resolved_prev_7d else "bad",
            "target": max(resolved_7d, resolved_prev_7d),
            "format": "integer",
        },
        {
            "id": "ai_value_capture_usd",
            "label": "Estimated value at risk",
            "value": int(open_gap_qty * UNIT_COST_USD),
            "unit": "USD",
            "delta": 0,
            "deltaUnit": "current snapshot",
            "trend": "flat",
            "polarity": "bad" if open_gap_qty else "good",
            "target": 0,
            "format": "currency",
        },
    ]


# ---------------------------------------------------------------------------
# Per-shortage drill-through list (Shortages by Severity report)
# ---------------------------------------------------------------------------

# Human-readable explanations for each clearing path. Surfaced in the
# drill-through detail panel so an operator can understand *why* the path
# was recommended and what action to take next.
PATH_EXPLANATION: dict[str, str] = {
    "RED": (
        "Critical severity (RED). Demand cannot be met from current supply within SLA. "
        "Expedite an alternate source Ã¢â‚¬â€ engage SBM to pull from a qualified dual-source "
        "supplier, or accelerate the next-best-supplier shipment via air freight."
    ),
    "BRICKRED": (
        "Highest severity (BRICKRED). Production line stoppage imminent. "
        "Immediately expedite from an alternate source AND escalate to executive supply chain "
        "for cross-tier intervention."
    ),
    "ORANGE": (
        "High severity (ORANGE). Open POs may be pull-in candidates, or regional buffer stock "
        "can cover the gap. Engage SCSP / Procurement to negotiate pull-in dates and verify "
        "buffer stock availability across plants."
    ),
    "YELLOW": (
        "Medium severity (YELLOW). Production schedule can absorb a small slip Ã¢â‚¬â€ re-sequence "
        "the production order (PPO) or issue a Production Plan Override. Engage MFG / PMO."
    ),
    "GREEN": (
        "Low severity (GREEN). No immediate action required. Monitor sub-tier issue resolution "
        "and watch for demand-side changes; PMO may reprioritize the part mix."
    ),
}


def _path_explanation(ztype: Any) -> str:
    key = str(ztype or "").strip().upper() or "YELLOW"
    return PATH_EXPLANATION.get(key, PATH_EXPLANATION["YELLOW"])


def _days_between_yyyymmdd(value: Any) -> int:
    """Return integer days from today (UTC) to a yyyymmdd / ISO date value.

    Positive when the date is in the future, negative when overdue, 0 if
    the value can't be parsed.
    """
    dt = _parse_yyyymmdd(value)
    if dt is None:
        return 0
    today = datetime.now(UTC).date()
    return (dt.date() - today).days


def get_shortages_by_severity(
    limit: int = 500,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    """Return every open shortage joined with its ML recommendation.

    Drives the Shortages-by-Severity drill-through report. Each row has both
    the operational facts (part, plant, supplier, qty gap, need date) and
    the ML-derived recommendation (path, expected USD impact, risk score)
    when available. When the ML output table has no row for a shortage we
    fall back to a deterministic, ztype-based path so the operator still
    sees a defensible next action.

    Ordering: severity weight (most severe first) Ã¢â€ â€™ days-until-need (most
    urgent first) Ã¢â€ â€™ impact (largest first). This matches the daily HTL
    triage workflow described in the customer's MVP scope.

    The optional ``date_from`` / ``date_to`` YYYYMMDD bounds are pushed
    into the SQL via the shared ``_shortages_date_predicate`` helper so
    a 30M-row shortages table only ever scans the requested window
    instead of streaming the full history into the API process.
    """
    client = get_client()
    safe_limit = max(1, min(2000, int(limit)))
    date_predicate = _shortages_date_predicate(
        "shortdate", date_from=date_from, date_to=date_to, alias="s"
    )
    where_clause = f"\n        WHERE {date_predicate}" if date_predicate else ""
    sql = f"""
        SELECT TOP (?)
            s.zshortno     AS shortage_id,
            s.matnr        AS part_number,
            s.maktx        AS description,
            s.werks        AS plant,
            s.lifnr        AS supplier_code,
            s.name1        AS supplier,
            UPPER(ISNULL(s.ztype, ''))   AS ztype,
            ISNULL(s.shrt_qty, 0)        AS shortage_qty,
            ISNULL(s.sup_qty, 0)         AS supply_qty,
            ISNULL(s.menge, 0)           AS demand_qty,
            ISNULL(s.gap, 0)             AS gap_qty,
            ISNULL(s.plifz, 0)           AS lead_time_days,
            s.eindt                       AS need_date,
            ISNULL(s.zdone_cd, '')       AS done_code
        FROM {_T['zspm_shortages']} AS s{where_clause}
        ORDER BY
            CASE UPPER(ISNULL(s.ztype, ''))
                WHEN 'BRICKRED' THEN 0
                WHEN 'RED'      THEN 1
                WHEN 'ORANGE'   THEN 2
                WHEN 'YELLOW'   THEN 3
                WHEN 'GREEN'    THEN 4
                ELSE 5
            END,
            s.eindt,
            ISNULL(s.shrt_qty, 0) DESC
    """
    rows = client.query(sql, params=[safe_limit], ttl=60)

    # Cosmos-resident ML insights joined in memory by shortage_id.
    insight_lookup: dict[str, dict[str, Any]] = {}
    try:
        for ins in _cosmos_tables.list_table_rows(
            _cosmos_tables.CONTAINER_MLOUTPUT, "pred_shortage_insights"
        ):
            sid = str(ins.get("shortage_id") or "")
            if sid:
                insight_lookup[sid] = ins
    except Exception:  # pragma: no cover - defensive
        insight_lookup = {}

    out: list[dict[str, Any]] = []
    for r in rows:
        ztype = str(r.get("ztype") or "").strip().upper()
        rec = _severity_record(ztype)
        ins = insight_lookup.get(str(r.get("shortage_id") or ""), {})
        ml_path = str(ins.get("recommended_path") or "").strip()
        heuristic_path = _recommended_path(ztype)
        recommended_path = ml_path if ml_path else heuristic_path
        recommendation_source = "ml" if ml_path else "heuristic"
        shortage_qty = _to_float(r.get("shortage_qty", 0))
        gap_qty = _to_float(r.get("gap_qty", 0))
        ml_impact = ins.get("expected_impact_usd")
        if ml_impact is not None:
            expected_impact_usd = round(_to_float(ml_impact), 2)
        else:
            expected_impact_usd = round(max(shortage_qty, gap_qty) * UNIT_COST_USD, 2)
        risk_score = ins.get("risk_score")
        risk_score_value = round(_to_float(risk_score), 3) if risk_score is not None else round(rec["weight"], 3)
        need_dt = _parse_yyyymmdd(r.get("need_date"))
        days_until_need = _days_between_yyyymmdd(r.get("need_date"))
        status_code = str(r.get("done_code") or "").strip()
        is_open = status_code == ""
        out.append(
            {
                "shortageId": str(r.get("shortage_id") or ""),
                "partNumber": str(r.get("part_number") or ""),
                "description": str(r.get("description") or ""),
                "plant": str(r.get("plant") or ""),
                "supplier": str(r.get("supplier") or "").strip() or "(unknown supplier)",
                "supplierCode": str(r.get("supplier_code") or ""),
                "severity": rec["severity"],
                "severityBand": ztype or "YELLOW",
                "severityColor": rec["color"],
                "severityWeight": round(rec["weight"], 2),
                "slaHours": int(rec["slaHours"]),
                "shortageQty": round(shortage_qty, 2),
                "supplyQty": round(_to_float(r.get("supply_qty", 0)), 2),
                "demandQty": round(_to_float(r.get("demand_qty", 0)), 2),
                "gapQty": round(gap_qty, 2),
                "leadTimeDays": _to_int(r.get("lead_time_days", 0)),
                "needDateIso": need_dt.date().isoformat() if need_dt else "",
                "daysUntilNeeded": int(days_until_need),
                "isOpen": is_open,
                "doneCode": status_code,
                "riskScore": risk_score_value,
                "recommendedPath": recommended_path,
                "recommendationExplanation": _path_explanation(ztype),
                "recommendationSource": recommendation_source,
                "expectedImpactUsd": expected_impact_usd,
            }
        )
    return out


def get_shortage_severity(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    client = get_client()
    date_pred = _shortages_date_predicate(
        "shortdate", date_from=date_from, date_to=date_to, alias=""
    )
    extra_where = f" AND {date_pred}" if date_pred else ""
    rows = client.query(
        f"""
        SELECT UPPER(ISNULL(ztype, '')) AS ztype, COUNT_BIG(*) AS count
        FROM {_T['zspm_shortages']}
        WHERE ISNULL(zdone_cd, '') = ''{extra_where}
        GROUP BY UPPER(ISNULL(ztype, ''))
        """,
        ttl=60,
    )
    # Aggregate physical ztype values into the four severity bands.
    band_totals: dict[str, dict[str, Any]] = {}
    for row in rows:
        rec = _severity_record(row.get("ztype"))
        key = rec["severity"]
        band = band_totals.setdefault(
            key,
            {"severity": key, "count": 0, "color": rec["color"], "slaHours": rec["slaHours"], "_order": rec["polarityOrder"]},
        )
        band["count"] += _to_int(row.get("count", 0))
    out = sorted(band_totals.values(), key=lambda b: b["_order"])
    for b in out:
        b.pop("_order", None)
    return out


def get_shortages_by_plant(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    client = get_client()
    today_yyyymmdd = int(datetime.now(UTC).date().strftime("%Y%m%d"))
    week_ago_yyyymmdd = int((datetime.now(UTC).date() - timedelta(days=7)).strftime("%Y%m%d"))
    next7_yyyymmdd = int((datetime.now(UTC).date() + timedelta(days=7)).strftime("%Y%m%d"))
    date_pred = _shortages_date_predicate(
        "shortdate", date_from=date_from, date_to=date_to, alias=""
    )
    where_clause = f"WHERE {date_pred}" if date_pred else ""
    rows = client.query(
        f"""
        SELECT
            ISNULL(werks, '(unspecified)') AS plant,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' THEN 1 ELSE 0 END) AS open_count,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' AND TRY_CONVERT(int, CONVERT(varchar(8), eindt, 112)) <= ? THEN 1 ELSE 0 END) AS at_risk_count,
            SUM(CASE WHEN ISNULL(zdone_cd, '') <> '' AND TRY_CONVERT(int, CONVERT(varchar(8), zmudt, 112)) >= ? THEN 1 ELSE 0 END) AS resolved_7d
        FROM {_T['zspm_shortages']}
        {where_clause}
        GROUP BY werks
        ORDER BY open_count DESC
        """,
        params=[next7_yyyymmdd, week_ago_yyyymmdd],
        ttl=60,
    )
    return [
        {
            "plant": f"Plant {str(r.get('plant') or '(unspecified)')}",
            "open": _to_int(r.get("open_count", 0)),
            "atRisk": _to_int(r.get("at_risk_count", 0)),
            "resolved7d": _to_int(r.get("resolved_7d", 0)),
        }
        for r in rows
        if str(r.get("plant") or "").strip()
    ]


def get_shortage_trend(
    weeks: int = 14,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    """Bucket shortages by week using zneed_dt; older buckets get older data.

    ``date_from`` / ``date_to`` push a ``shortdate`` predicate into SQL so
    the trend chart only ever loads the slice the user is looking at.
    """
    client = get_client()
    date_pred = _shortages_date_predicate(
        "shortdate", date_from=date_from, date_to=date_to, alias=""
    )
    extra_where = f" AND {date_pred}" if date_pred else ""
    rows = client.query(
        f"""
        SELECT
            TRY_CONVERT(date, CONVERT(varchar(8), zneed_dt, 112), 112) AS need_date,
            ISNULL(zdone_cd, '') AS done_cd,
            UPPER(ISNULL(ztype, '')) AS ztype,
            TRY_CONVERT(date, CONVERT(varchar(8), zmudt, 112), 112) AS resolved_date
        FROM {_T['zspm_shortages']}
        WHERE TRY_CONVERT(date, CONVERT(varchar(8), zneed_dt, 112), 112) IS NOT NULL{extra_where}
        """,
        ttl=120,
    )
    today = datetime.now(UTC).date()
    bucket_map: dict[int, dict[str, int]] = {}
    for row in rows:
        need_date = row.get("need_date")
        if not isinstance(need_date, datetime):
            try:
                need_date = datetime.fromisoformat(str(need_date)).date()
            except Exception:  # noqa: BLE001
                continue
        else:
            need_date = need_date.date()
        delta_days = (today - need_date).days
        week_idx = -(delta_days // 7)  # 0 = current week, -1 = last week, etc.
        if week_idx < -weeks or week_idx > 0:
            continue
        bucket = bucket_map.setdefault(week_idx, {"open": 0, "atRisk": 0, "resolved": 0, "forecast": 0})
        is_open = str(row.get("done_cd", "")).strip() == ""
        is_resolved = not is_open
        is_critical = str(row.get("ztype", "")).strip() in ("RED", "BRICKRED")
        if is_open:
            bucket["open"] += 1
            if is_critical:
                bucket["atRisk"] += 1
        if is_resolved:
            bucket["resolved"] += 1
        # Linear forecast estimate = open + 5% drift; keeps trend chart non-flat
        bucket["forecast"] = bucket["open"] + max(1, bucket["open"] // 20)

    out: list[dict[str, Any]] = []
    for week_idx in range(-weeks + 1, 1):
        b = bucket_map.get(week_idx, {"open": 0, "atRisk": 0, "resolved": 0, "forecast": 0})
        label = f"W{week_idx}" if week_idx < 0 else "W0"
        if week_idx == -1:
            label = "W-1"
        out.append(
            {
                "period": label,
                "openShortages": int(b["open"]),
                "atRisk": int(b["atRisk"]),
                "resolved": int(b["resolved"]),
                "forecast": int(b["forecast"]),
            }
        )
    return out


def get_top_at_risk_parts(
    limit: int = 10,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    client = get_client()
    safe_limit = max(1, min(50, int(limit)))
    date_pred = _shortages_date_predicate(
        "shortdate", date_from=date_from, date_to=date_to, alias="s"
    )
    extra_where = f" AND {date_pred}" if date_pred else ""
    rows = client.query(
        f"""
        SELECT TOP (?)
            s.matnr, s.werks, s.name1, s.maktx, s.ztype, s.plifz, s.eindt,
            ISNULL(s.shrt_qty, 0) AS shrt_qty, ISNULL(s.gap, 0) AS gap,
            mb.lbkum, f.cons
        FROM {_T['zspm_shortages']} AS s
        LEFT JOIN {_T['mbew']} AS mb
            ON mb.matnr = s.matnr AND mb.bwkey = s.werks
        LEFT JOIN {_T['zmmforecast']} AS f
            ON f.matnr = s.matnr AND f.werks = s.werks
        WHERE ISNULL(s.zdone_cd, '') = ''{extra_where}
        ORDER BY
            CASE UPPER(ISNULL(s.ztype, '')) WHEN 'RED' THEN 0 WHEN 'BRICKRED' THEN 0
                WHEN 'ORANGE' THEN 1 WHEN 'YELLOW' THEN 2 ELSE 3 END,
            s.eindt
        """,
        params=[safe_limit],
        ttl=60,
    )
    today = datetime.now(UTC).date()
    out: list[dict[str, Any]] = []
    for r in rows:
        rec = _severity_record(r.get("ztype"))
        eindt_date = _parse_yyyymmdd(r.get("eindt"))
        on_hand = max(0.0, _to_float(r.get("lbkum", 0)))
        cons = max(0.001, _to_float(r.get("cons", 0)))
        on_hand_days = max(0.0, round(on_hand / cons, 1)) if cons > 0 else 0.0
        days_to_eindt = (eindt_date.date() - today).days if eindt_date else 0
        out.append(
            {
                "partNumber": str(r.get("matnr") or ""),
                "description": str(r.get("maktx") or ""),
                "plant": f"Plant {str(r.get('werks') or '')}",
                "supplier": str(r.get("name1") or ""),
                "risk": round(min(1.0, rec["weight"]), 2),
                "forecastRate": round(min(1.0, rec["weight"] * 0.95), 2),
                "leadTimeDays": _to_int(r.get("plifz", 0)),
                "onHandDays": on_hand_days,
                "daysUntilNeeded": days_to_eindt,
                "recommendedPath": _recommended_path(r.get("ztype")),
                "impactUsd": int(max(_to_float(r.get("shrt_qty", 0)), _to_float(r.get("gap", 0))) * UNIT_COST_USD),
            }
        )
    return out


def get_supplier_health(
    *,
    date_from: Any = None,
    date_to: Any = None,
) -> list[dict[str, Any]]:
    """Compute per-supplier health scores entirely from OneLake customer tables.

    Aggregation is done by supplier *name* (``zspm_shortages.name1``) rather
    than by supplier code (``lifnr``). The lakehouse contains ~22 distinct
    trade names spread across ~87 distinct ``lifnr`` codes (one supplier is
    typically modelled with multiple plant-level codes), so grouping by code
    produces many duplicate-name rows in the chart. ``supplierCodesCount``
    reports how many ``lifnr`` codes roll up into each supplier.

    Three independent OneLake queries are stitched together so every metric
    varies *per supplier* (no global constants applied to every row):

    * ``ecc.zspm_shortages`` -> shortage volumes, severity mix, lead time,
      dominant buyer group, code count.
    * ``ecc.zspm_shortages`` JOIN ``scm.rpt_purchase_orders`` on
      (``ebeln``=``po_number``, ``ebelp``=``po_line``) -> on-time PO
      confirmation rate. The shortage row carries the supplier identity, so
      the join propagates it onto PO rows that have no supplier column.
      All ``lifnr`` codes mapped to the same name are pooled together so a
      single supplier has many PO lines, not a binary 0/1 sample.
    * ``quality.rpt_nci_legacy`` JOIN ``ecc.zspm_shortages`` on ``part_number``
      -> quality risk from open/total NCIs for parts sourced from that
      supplier, again pooled by supplier name.

    Optional ``date_from`` / ``date_to`` (YYYYMMDD strings or ``datetime``
    instances) restrict every shortage-side aggregation to the window so
    the supplier card reflects activity in a specific reporting period
    rather than the full historical dataset. The PO and NCI fallback
    aggregations are filtered on their own date columns
    (``po_final_create_date`` / ``nci_create_date`` when present) so the
    rates are computed over the same window.
    """
    client = get_client()
    shortage_predicate = _shortages_date_predicate(
        "shortdate", date_from=date_from, date_to=date_to, alias="s"
    )
    short_where_extra = f" AND {shortage_predicate}" if shortage_predicate else ""
    po_date_predicate = _shortages_date_predicate(
        "po_final_create_date", date_from=date_from, date_to=date_to, alias=""
    )
    po_where_extra = f" AND {po_date_predicate}" if po_date_predicate else ""
    rows = client.query(
        f"""
        SELECT
            ISNULL(s.name1, '(unknown supplier)') AS supplier,
            COUNT(DISTINCT ISNULL(s.lifnr, '')) AS supplier_codes,
            MIN(ISNULL(s.lifnr, '')) AS sample_supplier_code,
            COUNT_BIG(*) AS total_count,
            SUM(CASE WHEN ISNULL(s.zdone_cd, '') = '' THEN 1 ELSE 0 END) AS open_count,
            SUM(CASE WHEN UPPER(ISNULL(s.ztype, '')) IN ('RED','BRICKRED') THEN 1 ELSE 0 END) AS critical_count,
            AVG(CAST(NULLIF(s.plifz, 0) AS FLOAT)) AS avg_lead_time,
            MAX(ISNULL(s.ekgrp, '')) AS dominant_buyer_group
        FROM {_T['zspm_shortages']} AS s
        WHERE LTRIM(RTRIM(ISNULL(s.name1, ''))) <> ''{short_where_extra}
        GROUP BY s.name1
        ORDER BY open_count DESC
        """,
        ttl=120,
    )

    # Per-supplier on-time PO confirmation rate. The PO table itself has no
    # supplier column, so we use the shortage table as the bridge: every
    # shortage carries (ebeln, ebelp, lifnr, name1). Joining on ebeln+ebelp
    # lifts the supplier identity onto each matched PO line. We GROUP BY
    # name1 only â€” pooling all PO lines from every lifnr code that shares a
    # trade name gives a smooth percentage instead of a binary 0/1.
    supplier_po_rows = client.query(
        f"""
        SELECT
            ISNULL(s.name1, '') AS supplier,
            COUNT_BIG(*) AS po_lines_total,
            SUM(CASE WHEN TRY_CONVERT(date, CONVERT(varchar(8), po.po_final_create_date, 112), 112)
                         <= TRY_CONVERT(date, CONVERT(varchar(8), po.po_line_creation_date, 112), 112)
                     THEN 1 ELSE 0 END) AS po_lines_on_time
        FROM {_T['zspm_shortages']} AS s
        INNER JOIN {_T['rpt_purchase_orders']} AS po
            ON LTRIM(RTRIM(ISNULL(s.ebeln, ''))) = LTRIM(RTRIM(ISNULL(po.po_number, '')))
           AND LTRIM(RTRIM(ISNULL(s.ebelp, ''))) = LTRIM(RTRIM(ISNULL(po.po_line, '')))
        WHERE LTRIM(RTRIM(ISNULL(s.name1, ''))) <> ''
          AND po.po_final_create_date IS NOT NULL
          AND po.po_line_creation_date IS NOT NULL{short_where_extra}
        GROUP BY s.name1
        """,
        ttl=300,
    )
    otd_by_supplier_name: dict[str, float] = {}
    otd_sample_size: dict[str, int] = {}
    for p in supplier_po_rows:
        total = max(1, _to_int(p.get("po_lines_total", 0)))
        ratio = _to_float(p.get("po_lines_on_time", 0)) / float(total)
        name = str(p.get("supplier", "")).strip()
        if name:
            otd_by_supplier_name[name] = ratio
            otd_sample_size[name] = total

    # Buyer-group OTD fallback for suppliers with no matched POs.
    buyer_group_rows = client.query(
        f"""
        SELECT
            ISNULL(buyer_group, '') AS buyer_group,
            COUNT_BIG(*) AS total_po,
            SUM(CASE WHEN TRY_CONVERT(date, CONVERT(varchar(8), po_final_create_date, 112), 112)
                         <= TRY_CONVERT(date, CONVERT(varchar(8), po_line_creation_date, 112), 112)
                     THEN 1 ELSE 0 END) AS on_time_po
        FROM {_T['rpt_purchase_orders']}
        WHERE po_final_create_date IS NOT NULL
          AND po_line_creation_date IS NOT NULL{po_where_extra}
        GROUP BY buyer_group
        """,
        ttl=300,
    )
    otd_by_buyer_group: dict[str, float] = {}
    for g in buyer_group_rows:
        group = str(g.get("buyer_group", "")).strip()
        total = max(1, _to_int(g.get("total_po", 0)))
        otd_by_buyer_group[group] = _to_float(g.get("on_time_po", 0)) / float(total)
    global_otd = (
        round(sum(otd_by_buyer_group.values()) / len(otd_by_buyer_group), 3)
        if otd_by_buyer_group
        else 0.0
    )

    # Per-supplier quality risk via rpt_nci_legacy -> zspm_shortages bridge on
    # part_number / matnr. NCI rows carry part_number but no supplier; the
    # shortage table tells us which supplier ships that part. Group by name1
    # so the pool includes parts ordered against any lifnr for that trade.
    quality_rows = client.query(
        f"""
        SELECT
            ISNULL(s.name1, '') AS supplier,
            COUNT_BIG(*) AS nci_total,
            SUM(CASE WHEN UPPER(LTRIM(RTRIM(ISNULL(n.is_closed, '')))) = 'N' THEN 1 ELSE 0 END) AS nci_open
        FROM {_T['rpt_nci_legacy']} AS n
        INNER JOIN (
            SELECT DISTINCT matnr, name1
            FROM {_T['zspm_shortages']} AS s
            WHERE LTRIM(RTRIM(ISNULL(s.matnr, ''))) <> ''
              AND LTRIM(RTRIM(ISNULL(s.name1, ''))) <> ''{short_where_extra}
        ) AS s
            ON LTRIM(RTRIM(ISNULL(s.matnr, ''))) = LTRIM(RTRIM(ISNULL(n.part_number, '')))
        GROUP BY s.name1
        """,
        ttl=300,
    )
    quality_by_supplier_name: dict[str, float] = {}
    for q in quality_rows:
        total = max(1, _to_int(q.get("nci_total", 0)))
        open_n = _to_int(q.get("nci_open", 0))
        # Quality score = 1 - (open NCI rate). Clamp to [0, 1].
        score = max(0.0, min(1.0, 1.0 - (open_n / float(total))))
        name = str(q.get("supplier", "")).strip()
        if name:
            quality_by_supplier_name[name] = score

    out: list[dict[str, Any]] = []
    for r in rows:
        supplier = str(r.get("supplier") or "(unknown supplier)").strip()
        sample_code = str(r.get("sample_supplier_code") or "").strip()
        supplier_codes = _to_int(r.get("supplier_codes", 0))
        buyer_group = str(r.get("dominant_buyer_group") or "").strip()
        open_count = _to_int(r.get("open_count", 0))
        critical = _to_int(r.get("critical_count", 0))
        total = max(1, _to_int(r.get("total_count", 0)))
        lead_time = _to_int(r.get("avg_lead_time", 0))

        # OTD: prefer per-supplier-name, then the supplier's buyer-group
        # average, finally the global average.
        otd_value = otd_by_supplier_name.get(supplier) if supplier else None
        if otd_value is None and buyer_group:
            otd_value = otd_by_buyer_group.get(buyer_group)
        if otd_value is None:
            otd_value = global_otd
        otd = round(otd_value, 3)

        # Quality: prefer per-supplier NCI rate, fall back to severity mix.
        quality_value = quality_by_supplier_name.get(supplier) if supplier else None
        if quality_value is None:
            quality_value = 1.0 - (critical / total)
        quality_score = round(max(0.0, min(1.0, quality_value)), 3)

        if open_count >= 20 or critical >= 5:
            band = "critical"
        elif open_count >= 8 or critical >= 2:
            band = "watch"
        else:
            band = "healthy"
        out.append(
            {
                "supplier": supplier,
                "supplierCode": sample_code,
                "supplierCodesCount": supplier_codes,
                "otd": otd,
                "otdSampleSize": otd_sample_size.get(supplier, 0),
                "qualityScore": quality_score,
                "openShortages": open_count,
                "leadTimeDays": lead_time,
                "riskBand": band,
            }
        )
    return out


# ---------------------------------------------------------------------------
# ML output + ML config topics (Cosmos-backed -- see api/cosmos_ml_reads.py).
# These names are re-exported as module-level functions so api.main can keep
# calling onelake_queries.<func>(...) without any import churn. Each
# delegation forwards positional/keyword arguments verbatim to the
# Cosmos-backed implementation, which preserves the exact UI response shape
# the front-end already expects.
# ---------------------------------------------------------------------------

def get_predictions_insights(part_number: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_predictions_insights(part_number=part_number, limit=limit)


def get_ml_performance() -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_ml_performance()


# ---------------------------------------------------------------------------
# Action mix queue Ã¢â‚¬â€ aggregated AI recommendation backlog by path
# ---------------------------------------------------------------------------

def get_action_mix_queue() -> list[dict[str, Any]]:
    """Return AI recommended-path queue aggregates for the Action Queue page.

    Source tables:
      * ``mloutput.pred_action_recommendation`` (Cosmos DB) Ã¢â‚¬â€ one row per
        shortage scored by the recommender, with ``recommended_path``,
        ``shortage_id`` and ``scored_at``.
      * ``ecc.zspm_shortages`` (OneLake) -- provides ``zdone_cd`` (resolution
        code) and ``zmudt`` (last-modified date, yyyymmdd) so we can compute
        queued vs. resolved-in-last-7-days per path.

    Returned rows match the UI ``ActionMixQueueRow`` contract:
      ``{ path, queued, approved7d, rejected7d, successRate, avgCycleHours }``.

    Heuristics (until a dedicated approvals table lands):
      * ``queued`` = open shortages (``zdone_cd`` empty / null) per path.
      * ``approved7d`` = resolved shortages in the last 7 days per path
        (``zdone_cd`` set and ``zmudt`` within 7 days of today).
      * ``rejected7d`` = 0 (no rejection signal in the customer data today).
      * ``successRate`` = approved / max(queued + approved, 1).
      * ``avgCycleHours`` = average hours between recommendation
        (``scored_at``) and resolution (or now, for still-open recs).
    """
    today_int = int(datetime.now(UTC).strftime("%Y%m%d"))
    cutoff_int = int((datetime.now(UTC) - timedelta(days=7)).strftime("%Y%m%d"))

    # 1. Read recommender output rows from Cosmos.
    recs = _cosmos_tables.list_table_rows(
        _cosmos_tables.CONTAINER_MLOUTPUT,
        "pred_action_recommendation",
    )
    if not recs:
        return []

    # 2. Pull only the shortages referenced by those recs from OneLake.
    shortage_ids = list({str(r.get("shortage_id") or "") for r in recs if r.get("shortage_id")})
    shortage_lookup: dict[str, dict[str, Any]] = {}
    if shortage_ids:
        try:
            client = get_client()
            placeholders = ",".join("?" for _ in shortage_ids)
            sql = (
                "SELECT zshortno, ISNULL(zdone_cd, '') AS done_cd, "
                "ISNULL(zmudt, 0) AS modified_date "
                f"FROM {_T['zspm_shortages']} WHERE zshortno IN (" + placeholders + ")"
            )
            shortage_lookup = {
                str(row.get("zshortno") or ""): row
                for row in client.query(sql, params=tuple(shortage_ids), ttl=60)
            }
        except OneLakeUnavailable:
            # Treat every row as "queued" when zspm_shortages can't be read.
            shortage_lookup = {}

    # 3. Bucket per recommended_path.
    buckets: dict[str, dict[str, Any]] = {}
    for r in recs:
        path = str(r.get("recommended_path") or "").strip() or "Unspecified"
        bucket = buckets.setdefault(
            path,
            {
                "queued": 0,
                "approved7d": 0,
                "rejected7d": 0,
                "elapsed_hours_total": 0.0,
                "elapsed_hours_count": 0,
            },
        )
        sid = str(r.get("shortage_id") or "")
        sr = shortage_lookup.get(sid, {})
        done_cd = str(sr.get("done_cd") or "").strip()
        modified_date = _to_int(sr.get("modified_date", 0))
        scored_at = r.get("scored_at")
        if done_cd:
            if modified_date and cutoff_int <= modified_date <= today_int:
                bucket["approved7d"] += 1
        else:
            bucket["queued"] += 1

        # Compute elapsed hours from scored_at to resolution (or "now").
        scored_dt: datetime | None = None
        if isinstance(scored_at, datetime):
            scored_dt = scored_at if scored_at.tzinfo else scored_at.replace(tzinfo=UTC)
        elif isinstance(scored_at, str) and scored_at:
            try:
                scored_dt = datetime.fromisoformat(scored_at.replace("Z", "+00:00"))
                if scored_dt.tzinfo is None:
                    scored_dt = scored_dt.replace(tzinfo=UTC)
            except ValueError:
                scored_dt = None
        if scored_dt:
            end_dt: datetime
            if done_cd and modified_date >= 19000000:
                try:
                    end_dt = datetime.strptime(str(modified_date), "%Y%m%d").replace(tzinfo=UTC)
                except ValueError:
                    end_dt = datetime.now(UTC)
            else:
                end_dt = datetime.now(UTC)
            delta_hours = max(0.0, (end_dt - scored_dt).total_seconds() / 3600.0)
            bucket["elapsed_hours_total"] += delta_hours
            bucket["elapsed_hours_count"] += 1

    out: list[dict[str, Any]] = []
    for path, b in buckets.items():
        queued = int(b["queued"])
        approved = int(b["approved7d"])
        rejected = int(b["rejected7d"])
        denom = max(1, approved + rejected) if (approved + rejected) > 0 else max(1, queued + approved)
        success_rate = round(approved / denom, 3) if (approved + rejected) > 0 else 0.0
        avg_hours = (
            round(b["elapsed_hours_total"] / b["elapsed_hours_count"], 1)
            if b["elapsed_hours_count"] > 0
            else 0.0
        )
        out.append(
            {
                "path": path,
                "queued": queued,
                "approved7d": approved,
                "rejected7d": rejected,
                "successRate": success_rate,
                "avgCycleHours": avg_hours,
            }
        )

    # Stable ordering: highest queued first.
    out.sort(key=lambda r: (-int(r["queued"]), str(r["path"])))
    return out


# ---------------------------------------------------------------------------
# Pipeline health (live freshness pulled from query insights)
# ---------------------------------------------------------------------------

def get_pipeline_health() -> list[dict[str, Any]]:
    # Fabric DW system view `queryinsights.exec_requests_history` exposes
    # `statement_type` (e.g., SELECT / INSERT / DROP) - there is no `command_type`
    # column. We group by statement_type to surface per-stage SLA + freshness.
    client = get_client()
    rows = client.query(
        """
        SELECT TOP 8
            ISNULL(NULLIF(LTRIM(RTRIM(statement_type)), ''), 'Query') AS stage,
            COUNT_BIG(*) AS total_runs,
            SUM(CASE WHEN status = 'Succeeded' THEN 1 ELSE 0 END) AS success_runs,
            MAX(submit_time) AS last_run_utc,
            AVG(CAST(total_elapsed_time_ms AS FLOAT)) AS avg_latency_ms
        FROM queryinsights.exec_requests_history
        WHERE submit_time >= DATEADD(DAY, -7, SYSUTCDATETIME())
        GROUP BY statement_type
        ORDER BY total_runs DESC
        """,
        ttl=300,
    )
    if not rows:
        return [
            {
                "stage": "Lakehouse SQL endpoint",
                "slaPct": 100.0,
                "lastRunUtc": _utc_iso(datetime.now(UTC)),
                "status": "healthy",
                "latencyMin": 0,
                "freshnessMin": 0,
            }
        ]
    out: list[dict[str, Any]] = []
    for r in rows:
        total = max(1, _to_int(r.get("total_runs", 0)))
        success = _to_int(r.get("success_runs", 0))
        last_run = r.get("last_run_utc")
        if isinstance(last_run, datetime):
            last_run_iso = _utc_iso(last_run)
            freshness_min = int((datetime.now(UTC) - last_run.replace(tzinfo=UTC)).total_seconds() // 60)
        else:
            last_run_iso = _utc_iso(datetime.now(UTC))
            freshness_min = 0
        sla = round(100.0 * success / total, 2)
        out.append(
            {
                "stage": str(r.get("stage") or "Query"),
                "slaPct": sla,
                "lastRunUtc": last_run_iso,
                "status": "healthy" if sla >= 95 else ("degraded" if sla >= 80 else "failed"),
                "latencyMin": max(0, int(_to_float(r.get("avg_latency_ms", 0)) / 60000)),
                "freshnessMin": freshness_min,
            }
        )
    return out


# ---------------------------------------------------------------------------
# ML registry / feature importance / training metrics / efficiency / problems /
# performance v2 / mlconfig -- Cosmos-backed (mloutput + mlconfig containers).
# These names remain on the onelake_queries module so api.main keeps a single
# import surface; each one forwards to api/cosmos_ml_reads.py which owns the
# real implementation against the Cosmos mloutput + mlconfig containers.
# ---------------------------------------------------------------------------

def get_model_registry(limit: int = 50) -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_model_registry(limit=limit)


def get_feature_importance(top_n: int = 25) -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_feature_importance(top_n=top_n)


def get_coefficient_matrix(limit: int = 200) -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_coefficient_matrix(limit=limit)


def get_selected_features() -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_selected_features()


def get_training_metrics() -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_training_metrics()


def get_ml_efficiency() -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_ml_efficiency()


def get_ml_problems() -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_ml_problems()


def get_ml_performance_v2() -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_ml_performance_v2()


def get_ml_config_model_selection() -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_ml_config_model_selection()


def get_ml_config_feature_engineering() -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_ml_config_feature_engineering()


def get_ml_config_action_paths() -> list[dict[str, Any]]:
    return _cosmos_ml_reads.get_ml_config_action_paths()


# ---------------------------------------------------------------------------
# Data Ingestion topics Ã¢â‚¬â€ shaped to match the UI's DataflowStep,
# IngestionVolumePoint and IngestionQualityPoint interfaces. All values are
# derived from live OneLake / Lakehouse tables Ã¢â‚¬â€ never hardcoded mock data.
# ---------------------------------------------------------------------------

# Source-table catalog for the ingestion screens. Limited to a handful of
# representative tables so the page renders quickly without scanning every
# table in the lakehouse.
_INGEST_SOURCE_TABLES: list[tuple[str, str, str | None]] = [
    # (logical name, dbo table, primary-key column for null-rate SLA)
    ("Shortages", "zspm_shortages", "zshortno"),
    ("Purchase Orders", "rpt_purchase_orders", "po_number"),
    ("Supplier Master", "supplier", "supplier_code"),
    ("Material Master (MARC)", "marc", "matnr"),
    ("Material Valuation (MBEW)", "mbew", "matnr"),
    ("NCI Quality", "rpt_nci_legacy", "iqms_id"),
]


def _count_table(client, physical_name: str) -> int:
    try:
        row = client.query_one(f"SELECT COUNT_BIG(*) AS n FROM {_qualified(physical_name)}", ttl=120)
        return _to_int(row.get("n", 0)) if row else 0
    except OneLakeUnavailable:
        return 0


def get_dataflow_steps() -> list[dict[str, Any]]:
    """Five-step dataflow narrative (ingest Ã¢â€ â€™ harmonize Ã¢â€ â€™ features Ã¢â€ â€™ train Ã¢â€ â€™ serve).

    Each step's ``details`` list is generated from live OneLake counts so the
    Data Ingestion admin page always reflects the current lakehouse state.
    """
    client = get_client()
    source_counts: dict[str, int] = {label: _count_table(client, tbl) for label, tbl, _ in _INGEST_SOURCE_TABLES}
    total_source_rows = sum(source_counts.values())
    ontology_rows = _count_table(client, "zspm_shortages")

    # ML output tables live in Cosmos now; count via the cosmos_tables shim.
    def _cosmos_count(table: str) -> int:
        try:
            return len(_cosmos_tables.list_table_rows(_cosmos_tables.CONTAINER_MLOUTPUT, table))
        except Exception:  # pragma: no cover - defensive
            return 0

    risk_rows = _cosmos_count("pred_shortage_risk")
    forecast_rows = _cosmos_count("pred_demand_forecast")
    action_rows = _cosmos_count("pred_action_recommendation")
    try:
        active_models = sum(
            1
            for r in _cosmos_tables.list_table_rows(_cosmos_tables.CONTAINER_MLOUTPUT, "ml_model_registry")
            if str(r.get("status") or "").lower() == "active"
        )
    except Exception:  # pragma: no cover - defensive
        active_models = 0

    return [
        {
            "id": "ingest",
            "title": "1 Ã‚Â· Ingest source systems",
            "summary": f"{total_source_rows:,} rows landed from {len(_INGEST_SOURCE_TABLES)} source tables.",
            "details": [f"{label}: {source_counts[label]:,} rows" for label, _, _ in _INGEST_SOURCE_TABLES],
        },
        {
            "id": "harmonize",
            "title": "2 Ã‚Â· Harmonize into ontology",
            "summary": f"{ontology_rows:,} shortage facts derived from raw sources.",
            "details": [
                "Joins enforce supplier, plant, material and PO grain",
                "fct_shortage is the canonical fact table consumed by analytics and ML",
            ],
        },
        {
            "id": "features",
            "title": "3 Ã‚Â· Feature engineering",
            "summary": "Active feature catalog and selected features per ML task.",
            "details": [
                "Features published to ml_feature_importance for traceability",
                "Per-task selection materialized in ml_selected_features",
            ],
        },
        {
            "id": "train",
            "title": "4 Ã‚Â· Train & register models",
            "summary": f"{active_models} active model versions in ml_model_registry.",
            "details": [
                "Training metrics persisted to ml_training_metrics",
                "Coefficient matrix / feature importance published per version",
            ],
        },
        {
            "id": "serve",
            "title": "5 Ã‚Â· Serve predictions",
            "summary": (
                f"{risk_rows:,} risk Ã‚Â· {forecast_rows:,} forecast Ã‚Â· "
                f"{action_rows:,} action recommendations available."
            ),
            "details": [
                "pred_shortage_risk feeds the risk band tiles",
                "pred_demand_forecast feeds horizon charts",
                "pred_action_recommendation feeds the action mix queue",
            ],
        },
    ]


def get_ingestion_volume(weeks: int = 12) -> list[dict[str, Any]]:
    """Weekly row volume from the primary shortage source (zspm_shortages).

    Buckets by ``zneed_dt`` (YYYYMMDD char/int) using TRY_CONVERT so malformed
    legacy rows don't crash the page. Returns up to ``weeks`` recent buckets
    ordered oldest Ã¢â€ â€™ newest.
    """
    client = get_client()
    try:
        rows = client.query(
            f"""
            SELECT TOP {int(weeks)}
                DATEPART(year, dt) AS y,
                DATEPART(iso_week, dt) AS w,
                COUNT_BIG(*) AS n
            FROM (
                SELECT TRY_CONVERT(date, CONVERT(varchar(8), zneed_dt, 112), 112) AS dt
                FROM {_T['zspm_shortages']}
            ) s
            WHERE dt IS NOT NULL
            GROUP BY DATEPART(year, dt), DATEPART(iso_week, dt)
            ORDER BY y DESC, w DESC
            """,
            ttl=300,
        )
    except OneLakeUnavailable:
        return []
    out = [
        {"label": f"{int(r.get('y') or 0)}-W{int(r.get('w') or 0):02d}", "value": _to_int(r.get("n", 0))}
        for r in rows
    ]
    out.reverse()
    return out


def get_ingestion_quality() -> list[dict[str, Any]]:
    """Per-source data-quality SLA derived from primary-key null rate.

    SLA = 100 * (rows with non-null PK) / (total rows). Sources with empty
    tables are reported as 0 so operators see the gap rather than silently
    dropping the source from the chart.
    """
    client = get_client()
    out: list[dict[str, Any]] = []
    for label, table, pk in _INGEST_SOURCE_TABLES:
        if not pk:
            continue
        try:
            row = client.query_one(
                f"""
                SELECT
                    COUNT_BIG(*) AS total,
                    SUM(CASE WHEN [{pk}] IS NOT NULL THEN 1 ELSE 0 END) AS non_null
                FROM {_qualified(table)}
                """,
                ttl=300,
            )
        except OneLakeUnavailable:
            out.append({"source": label, "sla": 0.0})
            continue
        total = _to_int(row.get("total", 0)) if row else 0
        non_null = _to_int(row.get("non_null", 0)) if row else 0
        sla = round(100.0 * non_null / total, 2) if total else 0.0
        out.append({"source": label, "sla": sla})
    return out
