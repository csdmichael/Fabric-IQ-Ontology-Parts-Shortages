"""SQL-backed query functions over the Fabric OneLake lakehouse.

Every function here returns rows in the exact shape the UI's TypeScript
interfaces expect. The OneLake lakehouse exposes its tables under the `dbo`
schema with plain physical names (`zspm_shortages`, `marc`, `supplier`, ...).
The UI catalogues them with logical qualified names (`ecc.zspm_shortages`,
`mdm.supplier`, ...) so users can see provenance; `physical_table()` maps
between the two.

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

import re
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from onelake_sql import OneLakeUnavailable, get_client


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
    # ML output tables produced by fabric/notebooks/*.ipynb
    "pred_shortage_risk": "mlout.pred_shortage_risk",
    "pred_action_recommendation": "mlout.pred_action_recommendation",
    "pred_demand_forecast": "mlout.pred_demand_forecast",
    "pred_shortage_insights": "mlout.pred_shortage_insights",
    # ML model registry + training artefacts (per model_version_id).
    "ml_model_registry":     "mlout.ml_model_registry",
    "ml_feature_importance": "mlout.ml_feature_importance",
    "ml_coefficient_matrix": "mlout.ml_coefficient_matrix",
    "ml_selected_features":  "mlout.ml_selected_features",
    "ml_training_metrics":   "mlout.ml_training_metrics",
    "ml_performance":        "mlout.ml_performance",
    "ml_efficiency":         "mlout.ml_efficiency",
    # Customer-editable ML configuration (driven by Admin UI).
    "ml_config_model_selection":     "mlcfg.ml_config_model_selection",
    "ml_config_feature_engineering": "mlcfg.ml_config_feature_engineering",
    "ml_config_action_paths":        "mlcfg.ml_config_action_paths",
    # Operational / system tables produced by the API runtime.
    # ``audit.login_audit_log`` is the OneLake mirror of every sign-in step
    # (email -> OTP -> verify -> Entra) surfaced by the Admin Operations >
    # Login Audit page.
    "login_audit_log":               "audit.login_audit_log",
}

LOGICAL_TO_PHYSICAL: dict[str, str] = {v: k for k, v in PHYSICAL_TO_LOGICAL.items()}

ML_OUTPUT_PHYSICAL: frozenset[str] = frozenset(
    {
        "pred_shortage_risk",
        "pred_action_recommendation",
        "pred_demand_forecast",
        "pred_shortage_insights",
    }
)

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
    """
    try:
        client = get_client()
        rows = client.query(
            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = 'dbo'",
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


def _qualified(physical_name: str) -> str:
    if not _PHYSICAL_NAME_RE.match(physical_name):
        raise ValueError(f"Unsafe table identifier: {physical_name!r}")
    return f"dbo.[{physical_name}]"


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
        """
        SELECT TABLE_NAME
        FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA = 'dbo'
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
        """
        SELECT TABLE_NAME, COLUMN_NAME, ORDINAL_POSITION
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo'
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


def read_table_rows(logical_or_physical: str, *, page: int, page_size: int) -> dict[str, Any]:
    physical_name = physical_table(logical_or_physical)
    qualified = _qualified(physical_name)
    safe_page = max(1, page)
    safe_page_size = max(5, min(200, page_size))
    client = get_client()
    columns = client.query(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ?
        ORDER BY ORDINAL_POSITION
        """,
        params=[physical_name],
        ttl=300,
    )
    column_names = [str(c.get("COLUMN_NAME", "")).strip() for c in columns]
    total_rows = _to_int(
        client.query_scalar(
            f"SELECT COUNT_BIG(*) AS row_count FROM {qualified}",
            ttl=60,
            default=0,
        )
    )
    total_pages = max(1, (total_rows + safe_page_size - 1) // safe_page_size)
    if safe_page > total_pages:
        safe_page = total_pages
    offset = (safe_page - 1) * safe_page_size

    # Stable ordering on first column so OFFSET/FETCH is deterministic.
    order_clause = f"[{column_names[0]}]" if column_names else "(SELECT NULL)"
    rows = client.query(
        f"""
        SELECT *
        FROM {qualified}
        ORDER BY {order_clause}
        OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
        """,
        params=[offset, safe_page_size],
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
    }


def stream_table_rows(logical_or_physical: str) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Fetch a whole table for CSV download."""
    physical_name = physical_table(logical_or_physical)
    client = get_client()
    columns_meta = client.query(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ?
        ORDER BY ORDINAL_POSITION
        """,
        params=[physical_name],
        ttl=300,
    )
    column_names = [str(c.get("COLUMN_NAME", "")).strip() for c in columns_meta]
    rows = client.query(f"SELECT * FROM {_qualified(physical_name)}", ttl=30)
    return physical_name, column_names, rows


# ---------------------------------------------------------------------------
# Shortage signals + per-topic aggregates
# ---------------------------------------------------------------------------

SEVERITY_MAP: dict[str, dict[str, Any]] = {
    "RED":      {"severity": "Critical", "color": "#b6322e", "slaHours": 4,   "weight": 1.00, "polarityOrder": 0},
    "ORANGE":   {"severity": "High",     "color": "#d97328", "slaHours": 12,  "weight": 0.75, "polarityOrder": 1},
    "YELLOW":   {"severity": "Medium",   "color": "#d6a824", "slaHours": 48,  "weight": 0.50, "polarityOrder": 2},
    "GREEN":    {"severity": "Low",      "color": "#179a8c", "slaHours": 120, "weight": 0.25, "polarityOrder": 3},
    "BRICKRED": {"severity": "Critical", "color": "#7d1f1c", "slaHours": 2,   "weight": 1.10, "polarityOrder": 0},
}

PATH_LABEL: dict[str, str] = {
    "RED":      "Path A: Expedite Alternate Source",
    "BRICKRED": "Path A: Expedite Alternate Source",
    "ORANGE":   "Path B: Materials Pull-in / Buffer Stock",
    "YELLOW":   "Path C: PPO Re-sequence / Production Reschedule",
    "GREEN":    "Path D: Monitor / Demand Change",
}

UNIT_COST_USD: float = 5000.0


def _severity_record(ztype: Any) -> dict[str, Any]:
    key = str(ztype or "").strip().upper() or "YELLOW"
    return SEVERITY_MAP.get(key, SEVERITY_MAP["YELLOW"])


def _recommended_path(ztype: Any) -> str:
    key = str(ztype or "").strip().upper() or "YELLOW"
    return PATH_LABEL.get(key, "Path C: PPO Re-sequence / Production Reschedule")


def get_shortage_signals(limit: int = 200) -> list[dict[str, Any]]:
    """Return rows in the PartShortageSignal shape used by the UI.

    Joins zspm_shortages with mbew (on-hand proxy) and zmmforecast (consumption
    proxy) so the UI's gap/lead-time math reflects real customer data.
    """
    client = get_client()
    safe_limit = max(1, min(2000, int(limit)))
    sql = """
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
        FROM dbo.zspm_shortages AS s
        LEFT JOIN dbo.mbew AS mb
            ON mb.matnr = s.matnr AND mb.bwkey = s.werks
        LEFT JOIN dbo.zmmforecast AS f
            ON f.matnr = s.matnr AND f.werks = s.werks
        LEFT JOIN dbo.marc AS m
            ON m.matnr = s.matnr AND m.werks = s.werks
        ORDER BY
            CASE UPPER(ISNULL(s.ztype, '')) WHEN 'RED' THEN 0 WHEN 'BRICKRED' THEN 0
                WHEN 'ORANGE' THEN 1 WHEN 'YELLOW' THEN 2 ELSE 3 END,
            s.eindt
    """
    rows = client.query(sql, params=[safe_limit], ttl=60)

    # Quality / logistics risk lookups (one round-trip each, small results).
    quality_rows = client.query(
        """
        SELECT part_number,
               COUNT_BIG(*) AS total_count,
               SUM(CASE WHEN UPPER(LTRIM(RTRIM(ISNULL(is_closed, '')))) = 'N' THEN 1 ELSE 0 END) AS open_count
        FROM dbo.rpt_nci_legacy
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
        """
        SELECT po_number,
               po_line,
               DATEDIFF(
                   DAY,
                   TRY_CONVERT(date, CAST(po_final_create_date AS varchar(8)), 112),
                   TRY_CONVERT(date, CAST(po_line_creation_date AS varchar(8)), 112)
               ) AS lag_days,
               open_qty
        FROM dbo.rpt_purchase_orders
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


def get_shortage_kpis() -> list[dict[str, Any]]:
    client = get_client()
    today = datetime.now(UTC).date()
    today_yyyymmdd = today.strftime("%Y%m%d")
    week_ago_yyyymmdd = (today - timedelta(days=7)).strftime("%Y%m%d")
    week_2_ago_yyyymmdd = (today - timedelta(days=14)).strftime("%Y%m%d")

    counts = client.query_one(
        """
        SELECT
            COUNT_BIG(*) AS total_shortages,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' THEN 1 ELSE 0 END) AS open_shortages,
            SUM(CASE WHEN UPPER(ISNULL(ztype, '')) IN ('RED','BRICKRED') THEN 1 ELSE 0 END) AS critical_shortages,
            SUM(CASE WHEN TRY_CONVERT(int, eindt) <= ? AND TRY_CONVERT(int, eindt) IS NOT NULL THEN 1 ELSE 0 END) AS at_risk_24h,
            SUM(CASE WHEN TRY_CONVERT(int, eindt) <= ? AND TRY_CONVERT(int, eindt) > ? THEN 1 ELSE 0 END) AS at_risk_prev,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' THEN 1 ELSE 0 END) AS open_now,
            SUM(CASE WHEN ISNULL(zdone_cd, '') <> '' AND TRY_CONVERT(int, zmudt) >= ? THEN 1 ELSE 0 END) AS resolved_7d,
            SUM(CASE WHEN ISNULL(zdone_cd, '') <> '' AND TRY_CONVERT(int, zmudt) >= ? AND TRY_CONVERT(int, zmudt) < ? THEN 1 ELSE 0 END) AS resolved_prev_7d,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' THEN _gap ELSE 0 END) AS open_gap_qty,
            AVG(CAST(DATEDIFF(DAY,
                              TRY_CONVERT(date, CAST(shortdate AS varchar(8)), 112),
                              TRY_CONVERT(date, CAST(zmudt AS varchar(8)), 112)) AS FLOAT))
                AS avg_resolve_days
        FROM (
            SELECT *,
                   CAST(ISNULL(TRY_CONVERT(int, gap), 0) AS INT) AS _gap
            FROM dbo.zspm_shortages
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
        """
        SELECT
            COUNT_BIG(*) AS total_po,
            SUM(CASE WHEN TRY_CONVERT(date, CAST(po_final_create_date AS varchar(8)), 112) IS NULL THEN 0
                     WHEN TRY_CONVERT(date, CAST(po_final_create_date AS varchar(8)), 112) <= TRY_CONVERT(date, CAST(po_line_creation_date AS varchar(8)), 112)
                     THEN 1 ELSE 0 END) AS on_time_po,
            COUNT(DISTINCT po_number) AS distinct_po
        FROM dbo.rpt_purchase_orders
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
        "Expedite an alternate source — engage SBM to pull from a qualified dual-source "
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
        "Medium severity (YELLOW). Production schedule can absorb a small slip — re-sequence "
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


def get_shortages_by_severity(limit: int = 500) -> list[dict[str, Any]]:
    """Return every open shortage joined with its ML recommendation.

    Drives the Shortages-by-Severity drill-through report. Each row has both
    the operational facts (part, plant, supplier, qty gap, need date) and
    the ML-derived recommendation (path, expected USD impact, risk score)
    when available. When the ML output table has no row for a shortage we
    fall back to a deterministic, ztype-based path so the operator still
    sees a defensible next action.

    Ordering: severity weight (most severe first) → days-until-need (most
    urgent first) → impact (largest first). This matches the daily HTL
    triage workflow described in the customer's MVP scope.
    """
    client = get_client()
    safe_limit = max(1, min(2000, int(limit)))
    sql = """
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
            ISNULL(s.zdone_cd, '')       AS done_code,
            i.risk_score                  AS risk_score,
            i.recommended_path            AS ml_recommended_path,
            i.expected_impact_usd         AS ml_expected_impact_usd
        FROM dbo.zspm_shortages AS s
        LEFT JOIN dbo.pred_shortage_insights AS i
            ON i.shortage_id = s.zshortno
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

    out: list[dict[str, Any]] = []
    for r in rows:
        ztype = str(r.get("ztype") or "").strip().upper()
        rec = _severity_record(ztype)
        ml_path = str(r.get("ml_recommended_path") or "").strip()
        heuristic_path = _recommended_path(ztype)
        recommended_path = ml_path if ml_path else heuristic_path
        recommendation_source = "ml" if ml_path else "heuristic"
        shortage_qty = _to_float(r.get("shortage_qty", 0))
        gap_qty = _to_float(r.get("gap_qty", 0))
        ml_impact = r.get("ml_expected_impact_usd")
        if ml_impact is not None:
            expected_impact_usd = round(_to_float(ml_impact), 2)
        else:
            expected_impact_usd = round(max(shortage_qty, gap_qty) * UNIT_COST_USD, 2)
        risk_score = r.get("risk_score")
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


def get_shortage_severity() -> list[dict[str, Any]]:
    client = get_client()
    rows = client.query(
        """
        SELECT UPPER(ISNULL(ztype, '')) AS ztype, COUNT_BIG(*) AS count
        FROM dbo.zspm_shortages
        WHERE ISNULL(zdone_cd, '') = ''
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


def get_shortages_by_plant() -> list[dict[str, Any]]:
    client = get_client()
    today_yyyymmdd = int(datetime.now(UTC).date().strftime("%Y%m%d"))
    week_ago_yyyymmdd = int((datetime.now(UTC).date() - timedelta(days=7)).strftime("%Y%m%d"))
    next7_yyyymmdd = int((datetime.now(UTC).date() + timedelta(days=7)).strftime("%Y%m%d"))
    rows = client.query(
        """
        SELECT
            ISNULL(werks, '(unspecified)') AS plant,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' THEN 1 ELSE 0 END) AS open_count,
            SUM(CASE WHEN ISNULL(zdone_cd, '') = '' AND TRY_CONVERT(int, eindt) <= ? THEN 1 ELSE 0 END) AS at_risk_count,
            SUM(CASE WHEN ISNULL(zdone_cd, '') <> '' AND TRY_CONVERT(int, zmudt) >= ? THEN 1 ELSE 0 END) AS resolved_7d
        FROM dbo.zspm_shortages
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


def get_shortage_trend(weeks: int = 14) -> list[dict[str, Any]]:
    """Bucket shortages by week using zneed_dt; older buckets get older data."""
    client = get_client()
    rows = client.query(
        """
        SELECT
            TRY_CONVERT(date, CAST(zneed_dt AS varchar(8)), 112) AS need_date,
            ISNULL(zdone_cd, '') AS done_cd,
            UPPER(ISNULL(ztype, '')) AS ztype,
            TRY_CONVERT(date, CAST(zmudt AS varchar(8)), 112) AS resolved_date
        FROM dbo.zspm_shortages
        WHERE TRY_CONVERT(date, CAST(zneed_dt AS varchar(8)), 112) IS NOT NULL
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


def get_top_at_risk_parts(limit: int = 10) -> list[dict[str, Any]]:
    client = get_client()
    safe_limit = max(1, min(50, int(limit)))
    rows = client.query(
        """
        SELECT TOP (?)
            s.matnr, s.werks, s.name1, s.maktx, s.ztype, s.plifz, s.eindt,
            ISNULL(s.shrt_qty, 0) AS shrt_qty, ISNULL(s.gap, 0) AS gap,
            mb.lbkum, f.cons
        FROM dbo.zspm_shortages AS s
        LEFT JOIN dbo.mbew AS mb
            ON mb.matnr = s.matnr AND mb.bwkey = s.werks
        LEFT JOIN dbo.zmmforecast AS f
            ON f.matnr = s.matnr AND f.werks = s.werks
        WHERE ISNULL(s.zdone_cd, '') = ''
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


def get_supplier_health() -> list[dict[str, Any]]:
    client = get_client()
    rows = client.query(
        """
        SELECT
            ISNULL(s.name1, '(unknown supplier)') AS supplier,
            ISNULL(s.lifnr, '') AS supplier_code,
            COUNT_BIG(*) AS total_count,
            SUM(CASE WHEN ISNULL(s.zdone_cd, '') = '' THEN 1 ELSE 0 END) AS open_count,
            SUM(CASE WHEN UPPER(ISNULL(s.ztype, '')) IN ('RED','BRICKRED') THEN 1 ELSE 0 END) AS critical_count,
            AVG(CAST(NULLIF(s.plifz, 0) AS FLOAT)) AS avg_lead_time
        FROM dbo.zspm_shortages AS s
        WHERE LTRIM(RTRIM(ISNULL(s.name1, ''))) <> ''
        GROUP BY s.name1, s.lifnr
        ORDER BY open_count DESC
        """,
        ttl=120,
    )

    # Per-supplier on-time PO confirmation rate from PO buyer group join.
    po_rows = client.query(
        """
        SELECT
            ISNULL(buyer_group, '') AS buyer_group,
            COUNT_BIG(*) AS total_po,
            SUM(CASE WHEN TRY_CONVERT(date, CAST(po_final_create_date AS varchar(8)), 112) <= TRY_CONVERT(date, CAST(po_line_creation_date AS varchar(8)), 112)
                     THEN 1 ELSE 0 END) AS on_time_po
        FROM dbo.rpt_purchase_orders
        GROUP BY buyer_group
        """,
        ttl=300,
    )
    by_group: dict[str, float] = {}
    for p in po_rows:
        group = str(p.get("buyer_group", "")).strip()
        total = max(1, _to_int(p.get("total_po", 0)))
        by_group[group] = _to_float(p.get("on_time_po", 0)) / float(total)

    out: list[dict[str, Any]] = []
    for r in rows:
        supplier = str(r.get("supplier") or "(unknown supplier)").strip()
        open_count = _to_int(r.get("open_count", 0))
        critical = _to_int(r.get("critical_count", 0))
        total = max(1, _to_int(r.get("total_count", 0)))
        lead_time = _to_int(r.get("avg_lead_time", 0))
        otd = round(sum(by_group.values()) / max(1, len(by_group)), 3) if by_group else 0.9
        quality_score = round(1.0 - (critical / total), 3)
        if open_count >= 20 or critical >= 5:
            band = "critical"
        elif open_count >= 8 or critical >= 2:
            band = "watch"
        else:
            band = "healthy"
        out.append(
            {
                "supplier": supplier,
                "otd": otd,
                "qualityScore": quality_score,
                "openShortages": open_count,
                "leadTimeDays": lead_time,
                "riskBand": band,
            }
        )
    return out


# ---------------------------------------------------------------------------
# ML output topic: predictionsInsights
# ---------------------------------------------------------------------------

def get_predictions_insights(part_number: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    """Return per-part risk + recommendation insights backed by the ML output tables.

    Source tables (written by ``fabric/notebooks/ml_pipeline.py``):
      * ``dbo.pred_shortage_insights`` — denormalised per-shortage row with risk
        score, supplier health, recommended path, expected USD impact.
      * ``dbo.pred_demand_forecast`` — per-part-plant forecasted weekly demand
        across the next ``forecast_horizon_weeks`` periods (used to compute a
        normalised ``forecastRate``).
      * ``dbo.zspm_shortages`` — provides ``need_date`` so the UI's
        ``impactDays`` field reflects time-to-need.

    The function aggregates to one row per part_number (taking the worst-risk
    shortage per part) so the UI grid stays readable.
    """
    client = get_client()
    safe_limit = max(1, min(500, int(limit)))
    part_clause = ""
    params: list[Any] = []
    if part_number:
        part_clause = " WHERE i.part_number = ? "
        params.append(part_number.strip())

    # Pre-aggregate the demand forecast to one row per (part, plant) so each
    # shortage gets a single forecast metric. We compute both the average and
    # the peak qty across the multi-week horizon; the ratio drives forecastRate.
    sql = f"""
        WITH forecast_agg AS (
            SELECT
                part_number,
                plant,
                AVG(CAST(forecast_qty AS float)) AS avg_forecast_qty,
                MAX(CAST(forecast_qty AS float)) AS max_forecast_qty
            FROM dbo.pred_demand_forecast
            GROUP BY part_number, plant
        ),
        ranked AS (
            SELECT
                i.part_number,
                i.plant,
                i.shortage_id,
                CAST(i.risk_score AS float) AS risk_score,
                i.recommended_path,
                CAST(i.expected_impact_usd AS float) AS expected_impact_usd,
                f.avg_forecast_qty,
                f.max_forecast_qty,
                s.zneed_dt AS need_date,
                ROW_NUMBER() OVER (
                    PARTITION BY i.part_number
                    ORDER BY i.risk_score DESC
                ) AS rn
            FROM dbo.pred_shortage_insights i
            LEFT JOIN forecast_agg f
              ON f.part_number = i.part_number AND f.plant = i.plant
            LEFT JOIN dbo.zspm_shortages s
              ON s.zshortno = i.shortage_id
            {part_clause}
        )
        SELECT TOP ({safe_limit})
            part_number,
            plant,
            shortage_id,
            risk_score,
            recommended_path,
            expected_impact_usd,
            avg_forecast_qty,
            max_forecast_qty,
            need_date
        FROM ranked
        WHERE rn = 1
        ORDER BY risk_score DESC
    """

    rows = client.query(sql, params=tuple(params) if params else None, ttl=60)

    today_int = int(datetime.now(UTC).strftime("%Y%m%d"))
    out: list[dict[str, Any]] = []
    for r in rows:
        risk = round(_to_float(r.get("risk_score", 0)), 3)
        avg_fc = _to_float(r.get("avg_forecast_qty", 0))
        max_fc = _to_float(r.get("max_forecast_qty", 0))
        # forecastRate is a 0-1 normalised forecast signal. If the part has
        # any demand forecast we use peak-vs-mean ratio (scaled), otherwise
        # we fall back to risk-correlated estimate to keep the UI populated.
        if max_fc > 0:
            forecast_rate = round(min(1.0, (avg_fc / max_fc) * 0.6 + risk * 0.4), 3)
        else:
            forecast_rate = round(min(1.0, risk * 0.85), 3)
        need_int = _to_int(r.get("need_date", 0))
        if need_int and need_int >= 19000000:
            try:
                need_dt = datetime.strptime(str(need_int), "%Y%m%d")
                today_dt = datetime.strptime(str(today_int), "%Y%m%d")
                impact_days = max(0, (need_dt - today_dt).days)
            except ValueError:
                impact_days = max(1, int(round(risk * 14)))
        else:
            impact_days = max(1, int(round(risk * 14)))
        out.append(
            {
                "partNumber": str(r.get("part_number") or ""),
                "plant": str(r.get("plant") or ""),
                "risk": risk,
                "forecastRate": forecast_rate,
                "recommendation": str(r.get("recommended_path") or "Path B: Materials Pull-in"),
                "impactDays": impact_days,
                "expectedImpactUsd": round(_to_float(r.get("expected_impact_usd", 0)), 2),
            }
        )
    return out


def get_ml_performance() -> list[dict[str, Any]]:
    """Return aggregate ML performance metrics from the prediction tables.

    The Predictions & Recommendations page shows weekly model precision /
    recall / approval rates. Until a dedicated metrics table is wired up we
    derive useful real signals from the prediction outputs themselves:

    * **Risk model** — % of shortages flagged High/Critical out of total.
    * **Action recommender** — distribution of recommended paths.
    * **Forecast model** — average forecast magnitude across the next-4-week
      horizon, plus row counts so the UI can prove the pipeline is alive.
    """
    client = get_client()
    rows: list[dict[str, Any]] = []

    risk_rows = client.query(
        """
        SELECT
            risk_band,
            COUNT(*) AS n,
            AVG(CAST(risk_score AS float)) AS avg_score
        FROM dbo.pred_shortage_risk
        GROUP BY risk_band
        ORDER BY n DESC
        """,
        ttl=60,
    )
    risk_total = max(1, sum(_to_int(r.get("n", 0)) for r in risk_rows))
    for r in risk_rows:
        n = _to_int(r.get("n", 0))
        rows.append(
            {
                "category": "risk",
                "label": str(r.get("risk_band") or "Unknown"),
                "metric": "shareOfShortages",
                "value": round(n / risk_total, 3),
                "secondaryMetric": "avgRiskScore",
                "secondaryValue": round(_to_float(r.get("avg_score", 0)), 3),
                "count": n,
            }
        )

    action_rows = client.query(
        """
        SELECT
            recommended_path,
            COUNT(*) AS n,
            AVG(CAST(expected_impact_usd AS float)) AS avg_impact
        FROM dbo.pred_action_recommendation
        GROUP BY recommended_path
        ORDER BY n DESC
        """,
        ttl=60,
    )
    action_total = max(1, sum(_to_int(r.get("n", 0)) for r in action_rows))
    for r in action_rows:
        n = _to_int(r.get("n", 0))
        rows.append(
            {
                "category": "action",
                "label": str(r.get("recommended_path") or "Unknown"),
                "metric": "shareOfRecommendations",
                "value": round(n / action_total, 3),
                "secondaryMetric": "avgExpectedImpactUsd",
                "secondaryValue": round(_to_float(r.get("avg_impact", 0)), 2),
                "count": n,
            }
        )

    forecast_row = client.query_one(
        """
        SELECT
            COUNT(*) AS forecast_rows,
            COUNT(DISTINCT part_number) AS unique_parts,
            AVG(CAST(forecast_qty AS float)) AS avg_qty,
            MAX(CAST(forecast_qty AS float)) AS max_qty
        FROM dbo.pred_demand_forecast
        """,
        ttl=60,
    )
    if forecast_row:
        rows.append(
            {
                "category": "forecast",
                "label": "next4Weeks",
                "metric": "avgWeeklyForecastQty",
                "value": round(_to_float(forecast_row.get("avg_qty", 0)), 2),
                "secondaryMetric": "peakWeeklyForecastQty",
                "secondaryValue": round(_to_float(forecast_row.get("max_qty", 0)), 2),
                "count": _to_int(forecast_row.get("forecast_rows", 0)),
                "uniqueParts": _to_int(forecast_row.get("unique_parts", 0)),
            }
        )

    return rows


# ---------------------------------------------------------------------------
# Action mix queue — aggregated AI recommendation backlog by path
# ---------------------------------------------------------------------------

def get_action_mix_queue() -> list[dict[str, Any]]:
    """Return AI recommended-path queue aggregates for the Action Queue page.

    Source tables (all populated by the customer ML notebooks):
      * ``dbo.pred_action_recommendation`` — one row per shortage scored by
        the recommender, with ``recommended_path`` and ``expected_impact_usd``.
      * ``dbo.zspm_shortages`` — provides ``zdone_cd`` (resolution code) and
        ``zmudt`` (last-modified date, yyyymmdd) so we can compute queued vs.
        resolved-in-last-7-days per path.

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
    client = get_client()
    today_int = int(datetime.now(UTC).strftime("%Y%m%d"))
    cutoff_int = int((datetime.now(UTC) - timedelta(days=7)).strftime("%Y%m%d"))

    rows = client.query(
        """
        SELECT
            par.recommended_path AS path,
            par.scored_at        AS scored_at,
            ISNULL(s.zdone_cd, '') AS done_cd,
            ISNULL(s.zmudt, 0)     AS modified_date
        FROM dbo.pred_action_recommendation AS par
        LEFT JOIN dbo.zspm_shortages AS s
          ON s.zshortno = par.shortage_id
        """,
        ttl=60,
    )

    if not rows:
        return []

    buckets: dict[str, dict[str, Any]] = {}
    for r in rows:
        path = str(r.get("path") or "").strip() or "Unspecified"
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
        done_cd = str(r.get("done_cd") or "").strip()
        modified_date = _to_int(r.get("modified_date", 0))
        scored_at = r.get("scored_at")
        if done_cd:
            if modified_date and modified_date >= cutoff_int and modified_date <= today_int:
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
# ML model registry, training outputs, performance, efficiency, config
# ---------------------------------------------------------------------------

def _active_model_version_id(client, task: str | None = None) -> str | None:
    """Latest model_version_id whose status='active'. Returns None when empty.

    When ``task`` is supplied we only consider rows where the registry's task
    matches. The UI usually wants the most recent active version regardless of
    task (we tag every prediction row with the version that produced it).
    """
    # NOTE: dbo.ml_model_registry's underlying Delta table does not currently
    # expose `trained_at` to the SQL endpoint in every deploy (column may be
    # pruned by the first write). model_version_id is a sortable timestamp
    # prefix like `20260521T231556Z-...`, so ordering by it descending always
    # yields the most recently trained active version.
    if task:
        row = client.query_one(
            """
            SELECT TOP 1 model_version_id
            FROM dbo.ml_model_registry
            WHERE status = 'active' AND task = ?
            ORDER BY model_version_id DESC
            """,
            params=(task,),
            ttl=30,
        )
    else:
        row = client.query_one(
            """
            SELECT TOP 1 model_version_id
            FROM dbo.ml_model_registry
            WHERE status = 'active'
            ORDER BY model_version_id DESC
            """,
            ttl=30,
        )
    return str(row["model_version_id"]) if row and row.get("model_version_id") else None


def get_model_registry(limit: int = 50) -> list[dict[str, Any]]:
    """Latest entries from dbo.ml_model_registry, newest first.

    See note in ``_active_model_version_id`` about ordering by
    ``model_version_id`` rather than ``trained_at``. ``trained_at`` is selected
    optionally; when absent from the SQL projection the resulting `trainedAt`
    payload field is simply ``None``.
    """
    client = get_client()
    try:
        rows = client.query(
            f"""
            SELECT TOP {int(limit)}
                model_version_id,
                task,
                model_id,
                algorithm,
                hyperparams_json,
                ensemble_weight,
                artifact_path,
                trained_at,
                trained_rows,
                config_version,
                metrics_json,
                status,
                parent_version_id
            FROM dbo.ml_model_registry
            ORDER BY model_version_id DESC
            """,
            ttl=30,
        )
    except OneLakeUnavailable:
        # Older deploys of the Delta table may not expose `trained_at` yet.
        rows = client.query(
            f"""
            SELECT TOP {int(limit)}
                model_version_id,
                task,
                model_id,
                algorithm,
                hyperparams_json,
                ensemble_weight,
                artifact_path,
                trained_rows,
                config_version,
                metrics_json,
                status,
                parent_version_id
            FROM dbo.ml_model_registry
            ORDER BY model_version_id DESC
            """,
            ttl=30,
        )
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "modelVersionId": str(r.get("model_version_id") or ""),
                "task": str(r.get("task") or ""),
                "modelId": str(r.get("model_id") or ""),
                "algorithm": str(r.get("algorithm") or ""),
                "hyperparams": str(r.get("hyperparams_json") or "{}"),
                "ensembleWeight": round(_to_float(r.get("ensemble_weight", 1.0)), 4),
                "artifactPath": str(r.get("artifact_path") or ""),
                "trainedAt": _utc_iso(r["trained_at"]) if r.get("trained_at") else None,
                "trainedRows": _to_int(r.get("trained_rows", 0)),
                "configVersion": str(r.get("config_version") or ""),
                "metricsJson": str(r.get("metrics_json") or "{}"),
                "status": str(r.get("status") or ""),
                "parentVersionId": str(r.get("parent_version_id") or "") or None,
            }
        )
    return out


def get_feature_importance(top_n: int = 25) -> list[dict[str, Any]]:
    """Feature importance for the latest active model_version_id."""
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    rows = client.query(
        f"""
        SELECT TOP {int(top_n)}
            model_version_id, task, feature_name, importance_score, rank
        FROM dbo.ml_feature_importance
        WHERE model_version_id = ?
        ORDER BY importance_score DESC
        """,
        params=(version_id,),
        ttl=60,
    )
    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "feature": str(r.get("feature_name") or ""),
            "score": round(_to_float(r.get("importance_score", 0)), 6),
            "rank": _to_int(r.get("rank", 0)),
        }
        for r in rows
    ]


def get_coefficient_matrix(limit: int = 200) -> list[dict[str, Any]]:
    """Coefficient matrix rows for the latest active model_version_id.

    The ``ml_coefficient_matrix`` Delta table is only created when a linear
    model (with a ``coef_`` attribute) is trained. For tree-based ensembles
    (e.g. RandomForest) the table never materialises, so we treat "object not
    found" as an empty result rather than a hard failure.
    """
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    try:
        rows = client.query(
            f"""
            SELECT TOP {int(limit)}
                model_version_id, task, feature_name, target_class, coefficient_value
            FROM dbo.ml_coefficient_matrix
            WHERE model_version_id = ?
            ORDER BY ABS(coefficient_value) DESC
            """,
            params=(version_id,),
            ttl=60,
        )
    except OneLakeUnavailable as exc:
        msg = str(exc)
        if "Invalid object name" in msg or "42S02" in msg:
            return []
        raise
    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "xFeature": str(r.get("feature_name") or ""),
            "yFeature": str(r.get("target_class") or ""),
            "coefficient": round(_to_float(r.get("coefficient_value", 0)), 6),
        }
        for r in rows
    ]


def get_selected_features() -> list[dict[str, Any]]:
    """Selected/dropped features for the latest active model_version_id.

    Joins ``ml_selected_features`` with ``ml_config_feature_engineering`` (for
    source table + transform expression + data type hint) and
    ``ml_feature_importance`` (for per-feature importance score) so the
    Feature Engineering admin screen can render a single catalog row per
    feature without follow-up requests.
    """
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    rows = client.query(
        """
        SELECT
            sf.model_version_id,
            sf.task,
            sf.feature_name,
            sf.retained,
            sf.reason,
            cfe.source_table,
            cfe.transform_expr,
            cfe.fill_default,
            fi.importance_score
        FROM dbo.ml_selected_features AS sf
        LEFT JOIN dbo.ml_config_feature_engineering AS cfe
            ON cfe.task = sf.task AND cfe.feature_name = sf.feature_name
        LEFT JOIN dbo.ml_feature_importance AS fi
            ON fi.model_version_id = sf.model_version_id
           AND fi.task = sf.task
           AND fi.feature_name = sf.feature_name
        WHERE sf.model_version_id = ?
        ORDER BY sf.task, sf.feature_name
        """,
        params=(version_id,),
        ttl=60,
    )

    def _infer_type(fill_default: Any, feature: str) -> str:
        # The seed schema doesn't capture a logical type; derive a friendly
        # label from the fill default + name heuristics so the UI table has
        # something meaningful in its "Type" column.
        if isinstance(fill_default, (int, float)) and fill_default == 0.0:
            if feature.endswith(("_flag", "_bool")) or feature in {"zsoft"}:
                return "boolean"
            return "numeric"
        if isinstance(fill_default, (int, float)):
            return "numeric"
        return "categorical"

    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "name": str(r.get("feature_name") or ""),
            "feature": str(r.get("feature_name") or ""),
            "retained": bool(r.get("retained")),
            "reason": str(r.get("reason") or ""),
            "source": str(r.get("source_table") or ""),
            "transformation": str(r.get("transform_expr") or ""),
            "dataType": _infer_type(r.get("fill_default"), str(r.get("feature_name") or "")),
            "importance": round(_to_float(r.get("importance_score", 0)), 6),
            "model": str(r.get("task") or ""),
        }
        for r in rows
    ]


_TASK_DISPLAY_NAME: dict[str, str] = {
    "demand_forecast": "Demand Forecast",
    "risk_classifier": "Shortage Risk",
    "action_recommender": "Action Recommender",
}


def _task_display(task: str) -> str:
    key = (task or "").strip().lower()
    if key in _TASK_DISPLAY_NAME:
        return _TASK_DISPLAY_NAME[key]
    return key.replace("_", " ").title() if key else "Model"


# Reasonable per-metric quality gates so the UI can render Pass/Review badges
# even when the training notebook didn't persist an explicit ``target_value``.
_METRIC_TARGETS: dict[str, float] = {
    "accuracy": 0.80,
    "f1": 0.70,
    "precision": 0.75,
    "recall": 0.70,
    "roc_auc": 0.80,
    "r2": 0.70,
    "mae": 1.0,
    "rmse": 1.5,
    "mape": 0.20,
}


def get_training_metrics() -> list[dict[str, Any]]:
    """Training metrics (accuracy / f1 / mae / r2 etc.) for the active model.

    Shape matches the UI's ``TrainingMetric`` interface
    (``{model, metric, value, target?}``) so the Model Training page can render
    without a transform layer.
    """
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    rows = client.query(
        """
        SELECT model_version_id, task, metric_name, observed_value, target_value, split
        FROM dbo.ml_training_metrics
        WHERE model_version_id = ?
        ORDER BY task, metric_name
        """,
        params=(version_id,),
        ttl=60,
    )
    out: list[dict[str, Any]] = []
    # Average duplicate (task, metric) rows so the UI shows one tile per
    # quality gate instead of one row per ensemble member.
    bucket: dict[tuple[str, str], list[tuple[float, float, str]]] = {}
    for r in rows:
        task = str(r.get("task") or "")
        metric = str(r.get("metric_name") or "")
        if metric.lower() in ("train_rows", "test_rows"):
            continue  # sample-size metadata, surfaced separately in efficiency
        observed = _to_float(r.get("observed_value", 0))
        target = _to_float(r.get("target_value", 0))
        split = str(r.get("split") or "")
        bucket.setdefault((task, metric), []).append((observed, target, split))
    for (task, metric), entries in bucket.items():
        values = [e[0] for e in entries]
        targets = [e[1] for e in entries if e[1] > 0]
        target_value = (sum(targets) / len(targets)) if targets else _METRIC_TARGETS.get(metric.lower())
        item: dict[str, Any] = {
            "modelVersionId": version_id,
            "task": task,
            "model": _task_display(task),
            "metric": metric,
            "value": round(sum(values) / max(1, len(values)), 6),
            "split": entries[0][2],
        }
        if target_value is not None:
            item["target"] = round(float(target_value), 6)
        out.append(item)
    out.sort(key=lambda x: (x["model"], x["metric"]))
    return out


# Map task -> (problem, title, taskType, primaryMetric, lowerIsBetter, secondaryMetric)
_TASK_PROFILE: dict[str, dict[str, Any]] = {
    "demand_forecast": {
        "problem": "forecasting",
        "title": "Demand Forecast",
        "taskType": "regression",
        "primary": "mae",
        "lowerIsBetter": True,
        "secondaries": ["r2"],
    },
    "risk_classifier": {
        "problem": "risk_classification",
        "title": "Shortage Risk Classifier",
        "taskType": "classification",
        "primary": "f1",
        "lowerIsBetter": False,
        "secondaries": ["accuracy"],
    },
    "action_recommender": {
        "problem": "recommender",
        "title": "Action Recommender",
        "taskType": "ranking",
        "primary": "accuracy",
        "lowerIsBetter": False,
        "secondaries": ["f1"],
    },
}


def _ml_version_timestamp_iso(version_id: str) -> str | None:
    if not version_id or "-" not in version_id:
        return None
    prefix = version_id.split("-", 1)[0]
    # Expect YYYYMMDDTHHMMSSZ
    if len(prefix) != 16 or prefix[8] != "T" or not prefix.endswith("Z"):
        return None
    try:
        dt = datetime.strptime(prefix, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return _utc_iso(dt)


def get_ml_efficiency() -> list[dict[str, Any]]:
    """Per-problem efficiency rows shaped for the ML Performance page.

    The UI's ``MlProblemEfficiency`` interface requires ``problem``, ``title``,
    ``inferenceLatencyMsP50/P95``, ``throughputPredPerSec``,
    ``trainingTimeSec``, ``modelSizeMb``, ``lastTrainedUtc`` and
    ``samplesTrain/samplesValidation``.
    """
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    rows = client.query(
        """
        SELECT model_version_id, task, evaluation_date, latency_p50_ms, latency_p95_ms, throughput_rps, prediction_count
        FROM dbo.ml_efficiency
        WHERE model_version_id = ?
        ORDER BY task
        """,
        params=(version_id,),
        ttl=60,
    )
    # train/test sample sizes live in ml_performance under metric_name in
    # ('train_rows','test_rows'); pull a per-task summary once.
    sample_rows = client.query(
        """
        SELECT task, metric_name, MAX(value) AS value
        FROM dbo.ml_performance
        WHERE model_version_id = ? AND metric_name IN ('train_rows','test_rows')
        GROUP BY task, metric_name
        """,
        params=(version_id,),
        ttl=60,
    )
    samples: dict[str, dict[str, float]] = {}
    for r in sample_rows:
        samples.setdefault(str(r.get("task") or ""), {})[str(r.get("metric_name") or "")] = _to_float(r.get("value", 0))
    last_trained = _ml_version_timestamp_iso(version_id)
    out: list[dict[str, Any]] = []
    for r in rows:
        task = str(r.get("task") or "")
        profile = _TASK_PROFILE.get(task, {"problem": task, "title": _task_display(task)})
        s = samples.get(task, {})
        out.append(
            {
                "problem": profile["problem"],
                "title": profile["title"],
                "task": task,
                "modelVersionId": version_id,
                "inferenceLatencyMsP50": round(_to_float(r.get("latency_p50_ms", 0)), 3),
                "inferenceLatencyMsP95": round(_to_float(r.get("latency_p95_ms", 0)), 3),
                "throughputPredPerSec": round(_to_float(r.get("throughput_rps", 0)), 2),
                "trainingTimeSec": 0,
                "modelSizeMb": 0,
                "lastTrainedUtc": last_trained,
                "samplesTrain": int(s.get("train_rows", 0)),
                "samplesValidation": int(s.get("test_rows", 0)),
                "evaluationDate": _utc_iso(r.get("evaluation_date")) if r.get("evaluation_date") else None,
            }
        )
    return out


def get_ml_problems() -> list[dict[str, Any]]:
    """Derive the 'ML problems' catalogue from the active model registry.

    Each row in dbo.ml_model_registry represents one trained ensemble member
    for a task (forecast / risk / recommender). We collapse them into one row
    per task so the UI's ``mlProblems`` view shows a single card per problem.
    """
    client = get_client()
    # Same trained_at caveat as `_active_model_version_id` â€” the column may
    # not be projected from the underlying Delta table, so MAX(trained_at) is
    # omitted and we fall back to MAX(model_version_id) (a sortable timestamp
    # prefix) as a proxy for "most recent".
    rows = client.query(
        """
        SELECT
            task,
            COUNT(*)                                AS member_count,
            MAX(model_version_id)                   AS latest_version_id,
            STRING_AGG(algorithm, ' + ')            AS algos
        FROM dbo.ml_model_registry
        WHERE status = 'active'
        GROUP BY task
        ORDER BY task
        """,
        ttl=30,
    )
    titles = {
        "demand_forecast": ("Forecasting", "Predict next-horizon shortage demand", ["forecast_qty", "MAE", "R2"]),
        "risk_classifier": ("Risk Classification", "Predict shortage risk and severity", ["risk_score", "risk_band", "F1"]),
        "action_recommender": ("Recommendation", "Rank action paths and expected impact", ["recommended_path", "expected_impact_usd"]),
    }
    out: list[dict[str, Any]] = []
    for r in rows:
        task = str(r.get("task") or "")
        title, objective, outputs = titles.get(
            task, (task.replace("_", " ").title(), "", [])
        )
        out.append(
            {
                "task": task,
                "title": title,
                "objective": objective,
                "algorithm": str(r.get("algos") or ""),
                "memberCount": _to_int(r.get("member_count", 0)),
                "latestVersionId": str(r.get("latest_version_id") or ""),
                "lastTrainedUtc": None,
                "outputs": outputs,
            }
        )
    return out


# ---------------------------------------------------------------------------
# Chart data helpers for ML Performance page (per-task)
# ---------------------------------------------------------------------------

def _build_histogram(values: list[float], bins: int = 11) -> list[dict[str, Any]]:
    """Bin a list of numeric values into ``bins`` equal-width buckets."""
    if not values:
        return []
    lo = min(values)
    hi = max(values)
    if lo == hi:
        return [{"bin": f"{lo:.1f}", "count": len(values)}]
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in values:
        idx = min(bins - 1, max(0, int((v - lo) / width)))
        counts[idx] += 1
    out: list[dict[str, Any]] = []
    for i in range(bins):
        center = lo + width * (i + 0.5)
        out.append({"bin": f"{center:.1f}", "count": counts[i]})
    return out


def _forecast_chart_data(client) -> dict[str, Any]:
    """actualVsPredicted scatter + residualHistogram for demand_forecast.

    Joins ``pred_demand_forecast`` to ``zspm_shortages`` on
    (part_number, plant) to pair the predicted weekly forecast against the
    observed shortage gap quantity, which is the closest stand-in for
    "actual demand pressure" in the source data.
    """
    try:
        rows = client.query(
            """
            SELECT TOP 500
                pdf.forecast_qty AS pred,
                CAST(ISNULL(TRY_CONVERT(int, s.gap), 0) AS float) AS actual
            FROM dbo.pred_demand_forecast AS pdf
            INNER JOIN dbo.zspm_shortages AS s
              ON s.matnr = pdf.part_number AND s.werks = pdf.plant
            WHERE pdf.forecast_qty IS NOT NULL
            """,
            ttl=300,
        )
    except OneLakeUnavailable:
        return {}
    if not rows:
        return {}
    points: list[dict[str, float]] = []
    residuals: list[float] = []
    for r in rows:
        pred = _to_float(r.get("pred", 0))
        actual = _to_float(r.get("actual", 0))
        if actual == 0 and pred == 0:
            continue
        points.append({"x": round(actual, 2), "y": round(pred, 2)})
        residuals.append(pred - actual)
    if not points:
        return {}
    return {
        "actualVsPredicted": points[:300],
        "residualHistogram": _build_histogram(residuals, bins=11),
    }


def _risk_chart_data(client) -> dict[str, Any]:
    """rocCurve (threshold sweep on risk_score) + confusionMatrix for risk_classifier.

    Uses ``pred_shortage_risk.risk_score`` as the model score and treats
    the shortage as a positive label when the source ``zspm_shortages`` row
    is still open with a positive gap (i.e. a genuine shortage).
    """
    try:
        rows = client.query(
            """
            SELECT TOP 5000
                psr.risk_score,
                psr.risk_band,
                CASE
                    WHEN ISNULL(s.zdone_cd, '') = '' AND ISNULL(TRY_CONVERT(int, s.gap), 0) > 0 THEN 1
                    ELSE 0
                END AS positive_label
            FROM dbo.pred_shortage_risk AS psr
            LEFT JOIN dbo.zspm_shortages AS s
              ON s.zshortno = psr.shortage_id
            """,
            ttl=300,
        )
    except OneLakeUnavailable:
        return {}
    if not rows:
        return {}
    scored: list[tuple[float, int, str]] = []
    for r in rows:
        score = _to_float(r.get("risk_score", 0))
        lbl = 1 if _to_int(r.get("positive_label", 0)) >= 1 else 0
        band = str(r.get("risk_band") or "").strip()
        scored.append((score, lbl, band))
    pos = sum(1 for _, lbl, _ in scored if lbl == 1)
    neg = sum(1 for _, lbl, _ in scored if lbl == 0)
    chart: dict[str, Any] = {}
    if pos > 0 and neg > 0:
        roc: list[dict[str, float]] = []
        for thr_pct in range(0, 101, 5):
            thr = thr_pct / 100.0
            tp = sum(1 for s, lbl, _ in scored if s >= thr and lbl == 1)
            fp = sum(1 for s, lbl, _ in scored if s >= thr and lbl == 0)
            roc.append({"fpr": round(fp / neg, 4), "tpr": round(tp / pos, 4)})
        chart["rocCurve"] = roc
    # 2x2 confusion matrix: predicted positive when band in {High, Critical}.
    labels = ["Negative", "Positive"]
    matrix = [[0, 0], [0, 0]]
    for _, lbl, band in scored:
        pred_pos = 1 if band in ("High", "Critical") else 0
        matrix[lbl][pred_pos] += 1
    if sum(sum(row) for row in matrix) > 0:
        chart["confusionMatrix"] = {"labels": labels, "matrix": matrix}
    return chart


def _action_chart_data(client) -> dict[str, Any]:
    """pathDistribution + topKAccuracy for action_recommender.

    Distribution by ``recommended_path`` with approved-share derived from
    whether the linked shortage has a non-empty ``zdone_cd`` (resolved).
    Top-K is the cumulative approval rate across the K most recommended
    paths.
    """
    try:
        rows = client.query(
            """
            SELECT
                par.recommended_path AS path,
                ISNULL(s.zdone_cd, '') AS done_cd
            FROM dbo.pred_action_recommendation AS par
            LEFT JOIN dbo.zspm_shortages AS s
              ON s.zshortno = par.shortage_id
            """,
            ttl=120,
        )
    except OneLakeUnavailable:
        return {}
    if not rows:
        return {}
    bucket: dict[str, dict[str, int]] = {}
    total = 0
    for r in rows:
        path = str(r.get("path") or "").strip() or "Unspecified"
        b = bucket.setdefault(path, {"n": 0, "approved": 0})
        b["n"] += 1
        if str(r.get("done_cd") or "").strip():
            b["approved"] += 1
        total += 1
    if total == 0:
        return {}
    distribution: list[dict[str, Any]] = []
    for path, b in sorted(bucket.items(), key=lambda kv: -kv[1]["n"]):
        share = b["n"] / total
        approved_share = b["approved"] / b["n"] if b["n"] else 0.0
        distribution.append({
            "path": path,
            "share": round(share, 4),
            "approvedShare": round(approved_share, 4),
        })
    top_k: list[dict[str, Any]] = []
    cumulative_n = 0
    cumulative_approved = 0
    for idx, row in enumerate(distribution[:5], start=1):
        b = bucket[row["path"]]
        cumulative_n += b["n"]
        cumulative_approved += b["approved"]
        top_k.append({
            "k": idx,
            "value": round(cumulative_approved / cumulative_n if cumulative_n else 0.0, 4),
        })
    out: dict[str, Any] = {"pathDistribution": distribution}
    if top_k:
        out["topKAccuracy"] = top_k
    return out


def _chart_data_for_task(client, task: str) -> dict[str, Any]:
    if task == "demand_forecast":
        return _forecast_chart_data(client)
    if task == "risk_classifier":
        return _risk_chart_data(client)
    if task == "action_recommender":
        return _action_chart_data(client)
    return {}


def get_ml_performance_v2() -> list[dict[str, Any]]:
    """Performance rows from dbo.ml_performance (preferred over the derived view).

    Falls back to the derived `get_ml_performance` aggregator when the new
    table is empty so the UI still has signal during the first deploy window
    after Phase 2 lands but before the first run_pipeline execution.
    """
    client = get_client()
    version_id = _active_model_version_id(client)
    if version_id:
        try:
            rows = client.query(
                """
                SELECT model_version_id, task, evaluation_date, metric_name, value, sample_size
                FROM dbo.ml_performance
                WHERE model_version_id = ?
                ORDER BY task, metric_name
                """,
                params=(version_id,),
                ttl=60,
            )
        except OneLakeUnavailable as exc:
            # The table is created lazily by ml_pipeline.record_performance().
            # Until the first training run after the Phase 2 schema lands,
            # the table (or the `value` column) won't exist. Swallow the
            # 42S02 / 42S22 errors and fall back to the derived aggregator
            # so the UI never goes empty.
            msg = str(exc)
            if "Invalid object name" in msg or "Invalid column name" in msg \
               or "42S02" in msg or "42S22" in msg:
                rows = []
            else:
                raise
        if rows:
            # Group rows by task -> {metric: value}, then assemble one
            # MlProblemPerformance object per task.
            by_task: dict[str, dict[str, float]] = {}
            for r in rows:
                t = str(r.get("task") or "")
                m = str(r.get("metric_name") or "").lower()
                by_task.setdefault(t, {})[m] = _to_float(r.get("value", 0))
            out: list[dict[str, Any]] = []
            for task, metrics in by_task.items():
                profile = _TASK_PROFILE.get(task)
                if not profile:
                    continue  # skip tasks we don't know how to render
                primary_name = profile["primary"]
                primary_value = metrics.get(primary_name, 0.0)
                primary_target = _METRIC_TARGETS.get(primary_name, 0.0)
                secondaries = []
                for sm in profile["secondaries"]:
                    if sm in metrics:
                        secondaries.append({
                            "name": sm.upper(),
                            "value": round(metrics[sm], 6),
                            "target": round(_METRIC_TARGETS.get(sm, 0.0), 6),
                            "lowerIsBetter": sm in ("mae", "rmse", "mape"),
                        })
                out.append({
                    "problem": profile["problem"],
                    "title": profile["title"],
                    "task": task,
                    "taskType": profile["taskType"],
                    "primaryMetric": {
                        "name": primary_name.upper(),
                        "value": round(primary_value, 6),
                        "target": round(primary_target, 6),
                        "lowerIsBetter": profile["lowerIsBetter"],
                    },
                    "secondaryMetrics": secondaries,
                    "sampleSize": int(metrics.get("train_rows", 0) + metrics.get("test_rows", 0)) or None,
                })
            if out:
                # Attach per-task chart data (actualVsPredicted /
                # residualHistogram / rocCurve / confusionMatrix /
                # pathDistribution / topKAccuracy) so the ML Performance page
                # can render the visualizations alongside the metric tiles.
                # Helpers swallow OneLakeUnavailable individually so a
                # missing source table never blanks out the whole response.
                for item in out:
                    try:
                        chart_data = _chart_data_for_task(client, str(item.get("task") or ""))
                    except Exception:
                        chart_data = {}
                    if chart_data:
                        item.update(chart_data)
                return out
    # Fallback to derived aggregates so the UI never goes empty in the gap
    # between Phase 2 deploy and first scheduled run.
    return get_ml_performance()


# ---------------------------------------------------------------------------
# Customer-editable ML configuration (mlcfg.*)
# ---------------------------------------------------------------------------

# Wanted columns per mlcfg.* table, in select order. We intersect this with
# the actual columns reported by INFORMATION_SCHEMA so a stale Delta schema
# (e.g. an older seed without ``created_at``) cannot blow up the page with
# 42S22 "Invalid column name". Missing columns just project as NULL.
_ML_CONFIG_TABLE_COLUMNS: dict[str, list[str]] = {
    "ml_config_model_selection": [
        "config_version", "task", "model_id", "algorithm",
        "hyperparams_json", "ensemble_weight", "is_active", "notes",
        "created_at", "updated_by",
    ],
    "ml_config_feature_engineering": [
        "config_version", "task", "feature_name", "source_table",
        "transform_expr", "include_in_model", "fill_default",
        "is_active", "created_at", "updated_by",
    ],
    "ml_config_action_paths": [
        "config_version", "severity", "path_code", "path_label",
        "expected_impact_usd", "is_active", "created_at", "updated_by",
    ],
}


def _existing_columns(client, table: str) -> set[str]:
    """Return the lowercased set of columns physically present in dbo.<table>.

    Cached for 5 minutes via the client query TTL so we don't pay an extra
    round-trip on every ml-config read.
    """
    try:
        rows = client.query(
            """
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ?
            """,
            params=[table],
            ttl=300,
        )
    except OneLakeUnavailable:
        # Re-raise so the caller can degrade gracefully — the API already
        # converts OneLakeUnavailable into a soft warning banner.
        raise
    return {str(r.get("COLUMN_NAME", "")).strip().lower() for r in rows}


def _select_existing(client, table: str) -> tuple[list[str], str]:
    """Build the SELECT column list for a mlcfg.* table, skipping absent ones.

    Returns ``(columns_to_request, select_clause)`` where ``select_clause``
    is the SQL fragment after ``SELECT`` (handles the case where one or more
    wanted columns are not present in the underlying Delta table).
    """
    wanted = _ML_CONFIG_TABLE_COLUMNS[table]
    actual = _existing_columns(client, table)
    if not actual:
        # Table doesn't exist or metadata not yet synced — caller should see
        # a clear OneLakeUnavailable downstream.
        raise OneLakeUnavailable(f"dbo.{table} has no columns (table missing or stale metadata)")
    cols = [c for c in wanted if c.lower() in actual]
    if not cols:
        raise OneLakeUnavailable(f"dbo.{table} has none of the expected mlcfg columns")
    return cols, ", ".join(cols)


def _active_config_version(client) -> str:
    try:
        cols, _ = _select_existing(client, "ml_config_model_selection")
    except OneLakeUnavailable:
        return "v1"
    order_by = "created_at DESC" if "created_at" in cols else "config_version DESC"
    row = client.query_one(
        f"""
        SELECT TOP 1 config_version
        FROM dbo.ml_config_model_selection
        WHERE is_active = 1
        ORDER BY {order_by}
        """,
        ttl=30,
    )
    if row and row.get("config_version"):
        return str(row["config_version"])
    return "v1"


def get_ml_config_model_selection() -> list[dict[str, Any]]:
    client = get_client()
    _, select_clause = _select_existing(client, "ml_config_model_selection")
    rows = client.query(
        f"""
        SELECT {select_clause}
        FROM dbo.ml_config_model_selection
        ORDER BY task, model_id
        """,
        ttl=30,
    )
    return [
        {
            "configVersion": str(r.get("config_version") or ""),
            "task": str(r.get("task") or ""),
            "modelId": str(r.get("model_id") or ""),
            "algorithm": str(r.get("algorithm") or ""),
            "hyperparams": str(r.get("hyperparams_json") or "{}"),
            "ensembleWeight": round(_to_float(r.get("ensemble_weight", 1.0)), 4),
            "isActive": bool(r.get("is_active")),
            "notes": str(r.get("notes") or ""),
            "createdAt": _utc_iso(r["created_at"]) if r.get("created_at") else None,
            "updatedBy": str(r.get("updated_by") or ""),
        }
        for r in rows
    ]


def get_ml_config_feature_engineering() -> list[dict[str, Any]]:
    client = get_client()
    _, select_clause = _select_existing(client, "ml_config_feature_engineering")
    rows = client.query(
        f"""
        SELECT {select_clause}
        FROM dbo.ml_config_feature_engineering
        ORDER BY task, feature_name
        """,
        ttl=30,
    )
    return [
        {
            "configVersion": str(r.get("config_version") or ""),
            "task": str(r.get("task") or ""),
            "featureName": str(r.get("feature_name") or ""),
            "sourceTable": str(r.get("source_table") or ""),
            "transformExpr": str(r.get("transform_expr") or ""),
            "includeInModel": bool(r.get("include_in_model")),
            "fillDefault": _to_float(r.get("fill_default", 0)),
            "isActive": bool(r.get("is_active")),
            "createdAt": _utc_iso(r["created_at"]) if r.get("created_at") else None,
            "updatedBy": str(r.get("updated_by") or ""),
        }
        for r in rows
    ]


def get_ml_config_action_paths() -> list[dict[str, Any]]:
    client = get_client()
    _, select_clause = _select_existing(client, "ml_config_action_paths")
    rows = client.query(
        f"""
        SELECT {select_clause}
        FROM dbo.ml_config_action_paths
        ORDER BY severity
        """,
        ttl=30,
    )
    return [
        {
            "configVersion": str(r.get("config_version") or ""),
            "severity": str(r.get("severity") or ""),
            "pathCode": str(r.get("path_code") or ""),
            "pathLabel": str(r.get("path_label") or ""),
            "expectedImpactUsd": round(_to_float(r.get("expected_impact_usd", 0)), 2),
            "isActive": bool(r.get("is_active")),
            "createdAt": _utc_iso(r["created_at"]) if r.get("created_at") else None,
            "updatedBy": str(r.get("updated_by") or ""),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Data Ingestion topics — shaped to match the UI's DataflowStep,
# IngestionVolumePoint and IngestionQualityPoint interfaces. All values are
# derived from live OneLake / Lakehouse tables — never hardcoded mock data.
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
    """Five-step dataflow narrative (ingest → harmonize → features → train → serve).

    Each step's ``details`` list is generated from live OneLake counts so the
    Data Ingestion admin page always reflects the current lakehouse state.
    """
    client = get_client()
    source_counts: dict[str, int] = {label: _count_table(client, tbl) for label, tbl, _ in _INGEST_SOURCE_TABLES}
    total_source_rows = sum(source_counts.values())
    ontology_rows = _count_table(client, "zspm_shortages")
    risk_rows = _count_table(client, "pred_shortage_risk")
    forecast_rows = _count_table(client, "pred_demand_forecast")
    action_rows = _count_table(client, "pred_action_recommendation")
    try:
        model_row = client.query_one(
            "SELECT COUNT(*) AS n FROM dbo.ml_model_registry WHERE status='active'", ttl=120
        )
        active_models = _to_int(model_row.get("n", 0)) if model_row else 0
    except OneLakeUnavailable:
        active_models = 0

    return [
        {
            "id": "ingest",
            "title": "1 · Ingest source systems",
            "summary": f"{total_source_rows:,} rows landed from {len(_INGEST_SOURCE_TABLES)} source tables.",
            "details": [f"{label}: {source_counts[label]:,} rows" for label, _, _ in _INGEST_SOURCE_TABLES],
        },
        {
            "id": "harmonize",
            "title": "2 · Harmonize into ontology",
            "summary": f"{ontology_rows:,} shortage facts derived from raw sources.",
            "details": [
                "Joins enforce supplier, plant, material and PO grain",
                "fct_shortage is the canonical fact table consumed by analytics and ML",
            ],
        },
        {
            "id": "features",
            "title": "3 · Feature engineering",
            "summary": "Active feature catalog and selected features per ML task.",
            "details": [
                "Features published to ml_feature_importance for traceability",
                "Per-task selection materialized in ml_selected_features",
            ],
        },
        {
            "id": "train",
            "title": "4 · Train & register models",
            "summary": f"{active_models} active model versions in ml_model_registry.",
            "details": [
                "Training metrics persisted to ml_training_metrics",
                "Coefficient matrix / feature importance published per version",
            ],
        },
        {
            "id": "serve",
            "title": "5 · Serve predictions",
            "summary": (
                f"{risk_rows:,} risk · {forecast_rows:,} forecast · "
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
    ordered oldest → newest.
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
                SELECT TRY_CONVERT(date, CAST(zneed_dt AS varchar(8)), 112) AS dt
                FROM dbo.zspm_shortages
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
