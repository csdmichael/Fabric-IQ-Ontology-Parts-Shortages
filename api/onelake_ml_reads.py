"""OneLake-backed implementations of the ML output / config readers.

The 11 ML output tables and the 4 customer-editable ML config tables live
in the Fabric Lakehouse (schemas ``[ml]`` and ``[mlcfg]``), populated by
the design-bread / ML notebooks. This module owns the readers that surface
those tables to the API in the exact UI shapes the front-end expects.

Public functions mirror the equivalent helpers in ``onelake_queries`` so the
``api.main`` module can keep its import surface stable; ``onelake_queries``
just delegates to us for these 13 functions while continuing to own the
20 OneLake input tables.

Chart helpers (forecast / risk / action) JOIN predictions against
``[ecc].[zspm_shortages]`` (also in OneLake) by pulling the small set of
needed shortage rows on demand and doing the join in Python over the
in-memory result set.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from onelake_sql import OneLakeUnavailable, get_client

logger = logging.getLogger("fabriciq.onelake_ml_reads")


# ---------------------------------------------------------------------------
# Small numeric / datetime coercers (kept local so onelake_queries doesn't
# need to expose its private helpers).
# ---------------------------------------------------------------------------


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


def _utc_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        except ValueError:
            return value
    return str(value)


# ---------------------------------------------------------------------------
# Lakehouse accessors (replace the former Cosmos discriminated-table reads)
# ---------------------------------------------------------------------------


def _lakehouse_rows(schema: str, table: str) -> list[dict[str, Any]]:
    """Return every row from ``[schema].[table]`` in the lakehouse.

    Fails closed: an offline SQL endpoint or a missing table returns an
    empty list rather than raising. Callers already tolerate empty results
    (the UI shows "no data" panels).
    """
    try:
        client = get_client()
        rows = client.query(f"SELECT * FROM [{schema}].[{table}]", ttl=60)
    except OneLakeUnavailable as exc:
        logger.debug("lakehouse read failed for [%s].[%s]: %s", schema, table, exc)
        return []
    return [dict(r) for r in rows]


def _ml_rows(table: str) -> list[dict[str, Any]]:
    """Return all rows for a logical ``ml.<table>`` lakehouse table."""
    return _lakehouse_rows("ml", table)


def _cfg_rows(table: str) -> list[dict[str, Any]]:
    """Return all rows for a logical ``mlcfg.<table>`` lakehouse table."""
    return _lakehouse_rows("mlcfg", table)


def _active_model_version_id(task: str | None = None) -> str | None:
    """Latest active ``model_version_id`` from the registry.

    Mirrors ``onelake_queries._active_model_version_id`` semantics. The
    model_version_id is a sortable timestamp prefix
    (``YYYYMMDDTHHMMSSZ-...``) so descending lexical sort = newest first.
    """
    rows = _ml_rows("ml_model_registry")
    candidates = [r for r in rows if str(r.get("status") or "").lower() == "active"]
    if task:
        candidates = [r for r in candidates if str(r.get("task") or "") == task]
    if not candidates:
        return None
    candidates.sort(key=lambda r: str(r.get("model_version_id") or ""), reverse=True)
    return str(candidates[0].get("model_version_id") or "") or None


def _active_model_version_ids() -> set[str]:
    """Set of latest active ``model_version_id`` values, one per task.

    The shortages solution trains three models in parallel
    (``demand_forecast``, ``risk_classifier``, ``action_recommender``) and
    each task gets its own ``model_version_id`` per training run. Returning
    the latest active version per task keeps ``ml.*`` reads scoped to the
    current production snapshot without hiding two of the three tasks.
    """
    rows = _ml_rows("ml_model_registry")
    latest_by_task: dict[str, str] = {}
    for r in rows:
        if str(r.get("status") or "").lower() != "active":
            continue
        task = str(r.get("task") or "")
        ver = str(r.get("model_version_id") or "")
        if not task or not ver:
            continue
        if ver > latest_by_task.get(task, ""):
            latest_by_task[task] = ver
    return set(latest_by_task.values())


def _ml_version_timestamp_iso(version_id: str) -> str | None:
    if not version_id or "-" not in version_id:
        return None
    prefix = version_id.split("-", 1)[0]
    if len(prefix) != 16 or prefix[8] != "T" or not prefix.endswith("Z"):
        return None
    try:
        dt = datetime.strptime(prefix, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return _utc_iso(dt)


# ---------------------------------------------------------------------------
# Display + metric defaults (shared with onelake_queries shapes)
# ---------------------------------------------------------------------------

_TASK_DISPLAY_NAME: dict[str, str] = {
    "demand_forecast": "Demand Forecast",
    "risk_classifier": "Shortage Risk",
    "action_recommender": "Action Recommender",
}

_METRIC_TARGETS: dict[str, float] = {
    "accuracy": 0.80, "f1": 0.70, "precision": 0.75, "recall": 0.70,
    "roc_auc": 0.80, "r2": 0.70, "mae": 1.0, "rmse": 1.5, "mape": 0.20,
}

_TASK_PROFILE: dict[str, dict[str, Any]] = {
    "demand_forecast": {
        "problem": "forecasting", "title": "Demand Forecast",
        "taskType": "regression", "primary": "mae",
        "lowerIsBetter": True, "secondaries": ["r2"],
    },
    "risk_classifier": {
        "problem": "risk_classification", "title": "Shortage Risk Classifier",
        "taskType": "classification", "primary": "f1",
        "lowerIsBetter": False, "secondaries": ["accuracy"],
    },
    "action_recommender": {
        "problem": "recommender", "title": "Action Recommender",
        "taskType": "ranking", "primary": "accuracy",
        "lowerIsBetter": False, "secondaries": ["f1"],
    },
}


def _task_display(task: str) -> str:
    key = (task or "").strip().lower()
    if key in _TASK_DISPLAY_NAME:
        return _TASK_DISPLAY_NAME[key]
    return key.replace("_", " ").title() if key else "Model"


# ---------------------------------------------------------------------------
# 1. Predictions Insights (joins 3 lakehouse tables: ml.* + ecc.zspm_shortages)
# ---------------------------------------------------------------------------


def get_predictions_insights(
    part_number: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Per-part risk + recommendation insights, one row per part_number.

    Joins ``ml.pred_shortage_insights`` with ``ml.pred_demand_forecast``
    for forecast magnitude and ``[ecc].[zspm_shortages]`` for the
    ``zneed_dt`` time-to-need signal -- all in the Fabric Lakehouse.
    """
    safe_limit = max(1, min(500, int(limit)))
    insights = _ml_rows("pred_shortage_insights")
    if part_number:
        target = part_number.strip()
        insights = [r for r in insights if str(r.get("part_number") or "") == target]
    if not insights:
        return []

    # Per-part: keep only the highest-risk shortage row.
    by_part: dict[str, dict[str, Any]] = {}
    for r in insights:
        part = str(r.get("part_number") or "")
        if not part:
            continue
        cur = by_part.get(part)
        if cur is None or _to_float(r.get("risk_score", 0)) > _to_float(cur.get("risk_score", 0)):
            by_part[part] = r
    ranked = sorted(by_part.values(), key=lambda r: -_to_float(r.get("risk_score", 0)))[:safe_limit]

    # Demand-forecast aggregation per (part, plant): avg + max forecast_qty.
    forecast_rows = _ml_rows("pred_demand_forecast")
    forecast_agg: dict[tuple[str, str], dict[str, float]] = {}
    for fr in forecast_rows:
        key = (str(fr.get("part_number") or ""), str(fr.get("plant") or ""))
        bucket = forecast_agg.setdefault(key, {"sum": 0.0, "n": 0, "max": 0.0})
        qty = _to_float(fr.get("forecast_qty", 0))
        bucket["sum"] += qty
        bucket["n"] += 1
        if qty > bucket["max"]:
            bucket["max"] = qty

    # Pull shortage need-date for each shortage_id we care about (still OneLake).
    shortage_ids = [str(r.get("shortage_id") or "") for r in ranked if r.get("shortage_id")]
    need_date_by_id: dict[str, int] = {}
    if shortage_ids:
        try:
            client = get_client()
            placeholders = ",".join("?" for _ in shortage_ids)
            sql = f"SELECT zshortno, zneed_dt FROM [ecc].[zspm_shortages] WHERE zshortno IN ({placeholders})"
            for row in client.query(sql, params=tuple(shortage_ids), ttl=60):
                need_date_by_id[str(row.get("zshortno") or "")] = _to_int(row.get("zneed_dt", 0))
        except OneLakeUnavailable as exc:
            logger.warning("zspm_shortages lookup failed; impactDays will fall back to risk-based estimate: %s", exc)

    today_int = int(datetime.now(UTC).strftime("%Y%m%d"))
    out: list[dict[str, Any]] = []
    for r in ranked:
        risk = round(_to_float(r.get("risk_score", 0)), 3)
        part = str(r.get("part_number") or "")
        plant = str(r.get("plant") or "")
        f = forecast_agg.get((part, plant), {"sum": 0.0, "n": 0, "max": 0.0})
        avg_fc = f["sum"] / f["n"] if f["n"] > 0 else 0.0
        max_fc = f["max"]
        if max_fc > 0:
            forecast_rate = round(min(1.0, (avg_fc / max_fc) * 0.6 + risk * 0.4), 3)
        else:
            forecast_rate = round(min(1.0, risk * 0.85), 3)
        need_int = need_date_by_id.get(str(r.get("shortage_id") or ""), 0)
        if need_int and need_int >= 19000000:
            try:
                need_dt = datetime.strptime(str(need_int), "%Y%m%d")
                today_dt = datetime.strptime(str(today_int), "%Y%m%d")
                impact_days = max(0, (need_dt - today_dt).days)
            except ValueError:
                impact_days = max(1, int(round(risk * 14)))
        else:
            impact_days = max(1, int(round(risk * 14)))
        out.append({
            "partNumber": part,
            "plant": plant,
            "risk": risk,
            "forecastRate": forecast_rate,
            "recommendation": str(r.get("recommended_path") or "Path B: Materials Pull-in"),
            "impactDays": impact_days,
            "expectedImpactUsd": round(_to_float(r.get("expected_impact_usd", 0)), 2),
        })
    return out


# ---------------------------------------------------------------------------
# 2. ML Performance (v1) -- derived aggregates from prediction tables
# ---------------------------------------------------------------------------


def get_ml_performance() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    risk = _ml_rows("pred_shortage_risk")
    by_band: dict[str, dict[str, float]] = {}
    for r in risk:
        band = str(r.get("risk_band") or "Unknown")
        b = by_band.setdefault(band, {"n": 0, "sum_score": 0.0})
        b["n"] += 1
        b["sum_score"] += _to_float(r.get("risk_score", 0))
    risk_total = max(1, sum(int(b["n"]) for b in by_band.values()))
    for band, b in sorted(by_band.items(), key=lambda kv: -int(kv[1]["n"])):
        n = int(b["n"])
        rows.append({
            "category": "risk",
            "label": band,
            "metric": "shareOfShortages",
            "value": round(n / risk_total, 3),
            "secondaryMetric": "avgRiskScore",
            "secondaryValue": round(b["sum_score"] / n if n else 0.0, 3),
            "count": n,
        })

    actions = _ml_rows("pred_action_recommendation")
    by_path: dict[str, dict[str, float]] = {}
    for r in actions:
        path = str(r.get("recommended_path") or "Unknown")
        b = by_path.setdefault(path, {"n": 0, "sum_impact": 0.0})
        b["n"] += 1
        b["sum_impact"] += _to_float(r.get("expected_impact_usd", 0))
    action_total = max(1, sum(int(b["n"]) for b in by_path.values()))
    for path, b in sorted(by_path.items(), key=lambda kv: -int(kv[1]["n"])):
        n = int(b["n"])
        rows.append({
            "category": "action",
            "label": path,
            "metric": "shareOfRecommendations",
            "value": round(n / action_total, 3),
            "secondaryMetric": "avgExpectedImpactUsd",
            "secondaryValue": round(b["sum_impact"] / n if n else 0.0, 2),
            "count": n,
        })

    forecasts = _ml_rows("pred_demand_forecast")
    if forecasts:
        qtys = [_to_float(r.get("forecast_qty", 0)) for r in forecasts]
        unique_parts = len({str(r.get("part_number") or "") for r in forecasts})
        rows.append({
            "category": "forecast",
            "label": "next4Weeks",
            "metric": "avgWeeklyForecastQty",
            "value": round(sum(qtys) / len(qtys) if qtys else 0.0, 2),
            "secondaryMetric": "peakWeeklyForecastQty",
            "secondaryValue": round(max(qtys) if qtys else 0.0, 2),
            "count": len(forecasts),
            "uniqueParts": unique_parts,
        })

    return rows


# ---------------------------------------------------------------------------
# 3. Model registry
# ---------------------------------------------------------------------------


def get_model_registry(limit: int = 50) -> list[dict[str, Any]]:
    rows = _ml_rows("ml_model_registry")
    rows.sort(key=lambda r: str(r.get("model_version_id") or ""), reverse=True)
    out: list[dict[str, Any]] = []
    for r in rows[: max(1, int(limit))]:
        out.append({
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "modelId": str(r.get("model_id") or ""),
            "algorithm": str(r.get("algorithm") or ""),
            "hyperparams": str(r.get("hyperparams_json") or "{}"),
            "ensembleWeight": round(_to_float(r.get("ensemble_weight", 1.0)), 4),
            "artifactPath": str(r.get("artifact_path") or ""),
            "trainedAt": _utc_iso(r.get("trained_at")) if r.get("trained_at") else None,
            "trainedRows": _to_int(r.get("trained_rows", 0)),
            "configVersion": str(r.get("config_version") or ""),
            "metricsJson": str(r.get("metrics_json") or "{}"),
            "status": str(r.get("status") or ""),
            "parentVersionId": str(r.get("parent_version_id") or "") or None,
        })
    return out


# ---------------------------------------------------------------------------
# 4. Feature importance
# ---------------------------------------------------------------------------


def get_feature_importance(top_n: int = 25) -> list[dict[str, Any]]:
    versions = _active_model_version_ids()
    if not versions:
        return []
    rows = [r for r in _ml_rows("ml_feature_importance") if str(r.get("model_version_id") or "") in versions]
    rows.sort(key=lambda r: -_to_float(r.get("importance_score", 0)))
    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "feature": str(r.get("feature_name") or ""),
            "score": round(_to_float(r.get("importance_score", 0)), 6),
            "rank": _to_int(r.get("rank", 0)),
        }
        for r in rows[: max(1, int(top_n))]
    ]


# ---------------------------------------------------------------------------
# 5. Coefficient matrix
# ---------------------------------------------------------------------------


def get_coefficient_matrix(limit: int = 200) -> list[dict[str, Any]]:
    versions = _active_model_version_ids()
    if not versions:
        return []
    rows = [r for r in _ml_rows("ml_coefficient_matrix") if str(r.get("model_version_id") or "") in versions]
    rows.sort(key=lambda r: -abs(_to_float(r.get("coefficient_value", 0))))
    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "xFeature": str(r.get("feature_name") or ""),
            "yFeature": str(r.get("target_class") or ""),
            "coefficient": round(_to_float(r.get("coefficient_value", 0)), 6),
        }
        for r in rows[: max(1, int(limit))]
    ]


# ---------------------------------------------------------------------------
# 6. Selected features (joins ml_selected_features + ml_config_feature_engineering + ml_feature_importance)
# ---------------------------------------------------------------------------


def get_selected_features() -> list[dict[str, Any]]:
    versions = _active_model_version_ids()
    if not versions:
        return []
    selected = [r for r in _ml_rows("ml_selected_features") if str(r.get("model_version_id") or "") in versions]
    if not selected:
        return []
    cfe_by_key = {
        (str(r.get("task") or ""), str(r.get("feature_name") or "")): r
        for r in _cfg_rows("ml_config_feature_engineering")
    }
    fi_by_key = {
        (str(r.get("task") or ""), str(r.get("feature_name") or "")): r
        for r in _ml_rows("ml_feature_importance")
        if str(r.get("model_version_id") or "") in versions
    }

    def _infer_type(fill_default: Any, feature: str) -> str:
        if isinstance(fill_default, (int, float)) and fill_default == 0.0:
            if feature.endswith(("_flag", "_bool")) or feature in {"zsoft"}:
                return "boolean"
            return "numeric"
        if isinstance(fill_default, (int, float)):
            return "numeric"
        return "categorical"

    selected.sort(key=lambda r: (str(r.get("task") or ""), str(r.get("feature_name") or "")))
    out: list[dict[str, Any]] = []
    for r in selected:
        key = (str(r.get("task") or ""), str(r.get("feature_name") or ""))
        cfe = cfe_by_key.get(key, {})
        fi = fi_by_key.get(key, {})
        out.append({
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "name": str(r.get("feature_name") or ""),
            "feature": str(r.get("feature_name") or ""),
            "retained": bool(r.get("retained")),
            "reason": str(r.get("reason") or ""),
            "source": str(cfe.get("source_table") or ""),
            "transformation": str(cfe.get("transform_expr") or ""),
            "dataType": _infer_type(cfe.get("fill_default"), key[1]),
            "importance": round(_to_float(fi.get("importance_score", 0)), 6),
            "model": str(r.get("task") or ""),
        })
    return out


# ---------------------------------------------------------------------------
# 7. Training metrics (averaged per task/metric across ensemble members)
# ---------------------------------------------------------------------------


def get_training_metrics() -> list[dict[str, Any]]:
    versions = _active_model_version_ids()
    if not versions:
        return []
    rows = [r for r in _ml_rows("ml_training_metrics") if str(r.get("model_version_id") or "") in versions]
    if not rows:
        return []
    rows.sort(key=lambda r: (str(r.get("task") or ""), str(r.get("metric_name") or "")))
    # Bucket key keeps the per-task version so the UI can still distinguish rows.
    bucket: dict[tuple[str, str], list[tuple[float, float, str, str]]] = {}
    for r in rows:
        metric = str(r.get("metric_name") or "")
        if metric.lower() in ("train_rows", "test_rows"):
            continue
        task = str(r.get("task") or "")
        observed = _to_float(r.get("observed_value", 0))
        target = _to_float(r.get("target_value", 0))
        split = str(r.get("split") or "")
        ver = str(r.get("model_version_id") or "")
        bucket.setdefault((task, metric), []).append((observed, target, split, ver))
    out: list[dict[str, Any]] = []
    for (task, metric), entries in bucket.items():
        values = [e[0] for e in entries]
        targets = [e[1] for e in entries if e[1] > 0]
        target_value = (sum(targets) / len(targets)) if targets else _METRIC_TARGETS.get(metric.lower())
        item: dict[str, Any] = {
            "modelVersionId": entries[0][3],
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


# ---------------------------------------------------------------------------
# 8. Chart helpers (lakehouse ml.pred_* + ecc.zspm_shortages)
# ---------------------------------------------------------------------------


def _build_histogram(values: list[float], bins: int = 11) -> list[dict[str, Any]]:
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


def _shortages_lookup(shortage_ids: list[str], extra_cols: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    if not shortage_ids:
        return {}
    try:
        client = get_client()
        cols = ", ".join(("zshortno",) + extra_cols)
        placeholders = ",".join("?" for _ in shortage_ids)
        sql = f"SELECT {cols} FROM [ecc].[zspm_shortages] WHERE zshortno IN ({placeholders})"
        rows = client.query(sql, params=tuple(shortage_ids), ttl=120)
    except OneLakeUnavailable:
        return {}
    return {str(r.get("zshortno") or ""): r for r in rows}


def _shortages_by_part_plant(extra_cols: tuple[str, ...]) -> list[dict[str, Any]]:
    try:
        client = get_client()
        cols = ", ".join(("matnr", "werks") + extra_cols)
        rows = client.query(f"SELECT {cols} FROM [ecc].[zspm_shortages]", ttl=300)
    except OneLakeUnavailable:
        return []
    return list(rows)


def _forecast_chart_data() -> dict[str, Any]:
    pdf = _ml_rows("pred_demand_forecast")
    if not pdf:
        return {}
    # Index zspm_shortages by (matnr, werks) for the join.
    shortages = _shortages_by_part_plant(("gap",))
    gap_by_key: dict[tuple[str, str], int] = {}
    for s in shortages:
        try:
            gap_val = int(s.get("gap") or 0)
        except (TypeError, ValueError):
            gap_val = 0
        gap_by_key[(str(s.get("matnr") or ""), str(s.get("werks") or ""))] = gap_val
    points: list[dict[str, float]] = []
    residuals: list[float] = []
    for r in pdf:
        if r.get("forecast_qty") is None:
            continue
        key = (str(r.get("part_number") or ""), str(r.get("plant") or ""))
        if key not in gap_by_key:
            continue
        pred = _to_float(r.get("forecast_qty", 0))
        actual = float(gap_by_key[key])
        if actual == 0 and pred == 0:
            continue
        points.append({"x": round(actual, 2), "y": round(pred, 2)})
        residuals.append(pred - actual)
        if len(points) >= 500:
            break
    if not points:
        return {}
    return {
        "actualVsPredicted": points[:300],
        "residualHistogram": _build_histogram(residuals, bins=11),
    }


def _risk_chart_data() -> dict[str, Any]:
    psr = _ml_rows("pred_shortage_risk")
    if not psr:
        return {}
    shortage_ids = [str(r.get("shortage_id") or "") for r in psr if r.get("shortage_id")][:5000]
    shortage_lookup = _shortages_lookup(shortage_ids, ("zdone_cd", "gap"))
    scored: list[tuple[float, int, str]] = []
    for r in psr[:5000]:
        score = _to_float(r.get("risk_score", 0))
        s = shortage_lookup.get(str(r.get("shortage_id") or ""), {})
        try:
            gap_val = int(s.get("gap") or 0)
        except (TypeError, ValueError):
            gap_val = 0
        positive_label = 1 if (not str(s.get("zdone_cd") or "").strip() and gap_val > 0) else 0
        band = str(r.get("risk_band") or "").strip()
        scored.append((score, positive_label, band))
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
    labels = ["Negative", "Positive"]
    matrix = [[0, 0], [0, 0]]
    for _, lbl, band in scored:
        pred_pos = 1 if band in ("High", "Critical") else 0
        matrix[lbl][pred_pos] += 1
    if sum(sum(row) for row in matrix) > 0:
        chart["confusionMatrix"] = {"labels": labels, "matrix": matrix}
    return chart


def _action_chart_data() -> dict[str, Any]:
    par = _ml_rows("pred_action_recommendation")
    if not par:
        return {}
    shortage_ids = [str(r.get("shortage_id") or "") for r in par if r.get("shortage_id")]
    shortage_lookup = _shortages_lookup(shortage_ids, ("zdone_cd",))
    bucket: dict[str, dict[str, int]] = {}
    total = 0
    for r in par:
        path = str(r.get("recommended_path") or "").strip() or "Unspecified"
        b = bucket.setdefault(path, {"n": 0, "approved": 0})
        b["n"] += 1
        done_cd = str(shortage_lookup.get(str(r.get("shortage_id") or ""), {}).get("zdone_cd") or "").strip()
        if done_cd:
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


def _chart_data_for_task(task: str) -> dict[str, Any]:
    if task == "demand_forecast":
        return _forecast_chart_data()
    if task == "risk_classifier":
        return _risk_chart_data()
    if task == "action_recommender":
        return _action_chart_data()
    return {}


# ---------------------------------------------------------------------------
# 9. ML Performance v2 (preferred — falls back to v1 derived)
# ---------------------------------------------------------------------------


def get_ml_performance_v2() -> list[dict[str, Any]]:
    versions = _active_model_version_ids()
    if versions:
        rows = [r for r in _ml_rows("ml_performance") if str(r.get("model_version_id") or "") in versions]
        if rows:
            by_task: dict[str, dict[str, float]] = {}
            ver_by_task: dict[str, str] = {}
            for r in rows:
                t = str(r.get("task") or "")
                m = str(r.get("metric_name") or "").lower()
                by_task.setdefault(t, {})[m] = _to_float(r.get("value", 0))
                ver_by_task[t] = str(r.get("model_version_id") or "")
            out: list[dict[str, Any]] = []
            for task, metrics in by_task.items():
                profile = _TASK_PROFILE.get(task)
                if not profile:
                    continue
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
                    "modelVersionId": ver_by_task.get(task, ""),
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
                for item in out:
                    try:
                        chart = _chart_data_for_task(str(item.get("task") or ""))
                    except Exception as exc:  # pragma: no cover - defensive
                        logger.warning("chart data failed for %s: %s", item.get("task"), exc)
                        chart = {}
                    if chart:
                        item.update(chart)
                return out
    return get_ml_performance()


# ---------------------------------------------------------------------------
# 10. ML Efficiency
# ---------------------------------------------------------------------------


def get_ml_efficiency() -> list[dict[str, Any]]:
    versions = _active_model_version_ids()
    if not versions:
        return []
    eff_rows = [r for r in _ml_rows("ml_efficiency") if str(r.get("model_version_id") or "") in versions]
    perf_rows = [
        r for r in _ml_rows("ml_performance")
        if str(r.get("model_version_id") or "") in versions
        and str(r.get("metric_name") or "") in ("train_rows", "test_rows")
    ]
    samples: dict[str, dict[str, float]] = {}
    for r in perf_rows:
        samples.setdefault(str(r.get("task") or ""), {})[str(r.get("metric_name") or "")] = _to_float(r.get("value", 0))
    eff_rows.sort(key=lambda r: str(r.get("task") or ""))
    out: list[dict[str, Any]] = []
    for r in eff_rows:
        task = str(r.get("task") or "")
        profile = _TASK_PROFILE.get(task, {"problem": task, "title": _task_display(task)})
        s = samples.get(task, {})
        version_id = str(r.get("model_version_id") or "")
        out.append({
            "problem": profile["problem"],
            "title": profile["title"],
            "task": task,
            "modelVersionId": version_id,
            "inferenceLatencyMsP50": round(_to_float(r.get("latency_p50_ms", 0)), 3),
            "inferenceLatencyMsP95": round(_to_float(r.get("latency_p95_ms", 0)), 3),
            "throughputPredPerSec": round(_to_float(r.get("throughput_rps", 0)), 2),
            "trainingTimeSec": 0,
            "modelSizeMb": 0,
            "lastTrainedUtc": _ml_version_timestamp_iso(version_id),
            "samplesTrain": int(s.get("train_rows", 0)),
            "samplesValidation": int(s.get("test_rows", 0)),
            "evaluationDate": _utc_iso(r.get("evaluation_date")) if r.get("evaluation_date") else None,
        })
    return out


# ---------------------------------------------------------------------------
# 11. ML Problems (derived from registry)
# ---------------------------------------------------------------------------


def get_ml_problems() -> list[dict[str, Any]]:
    rows = [r for r in _ml_rows("ml_model_registry") if str(r.get("status") or "").lower() == "active"]
    by_task: dict[str, dict[str, Any]] = {}
    for r in rows:
        task = str(r.get("task") or "")
        b = by_task.setdefault(task, {"member_count": 0, "latest_version_id": "", "algos": set()})
        b["member_count"] += 1
        ver = str(r.get("model_version_id") or "")
        if ver > b["latest_version_id"]:
            b["latest_version_id"] = ver
        algo = str(r.get("algorithm") or "")
        if algo:
            b["algos"].add(algo)
    titles = {
        "demand_forecast": ("Forecasting", "Predict next-horizon shortage demand", ["forecast_qty", "MAE", "R2"]),
        "risk_classifier": ("Risk Classification", "Predict shortage risk and severity", ["risk_score", "risk_band", "F1"]),
        "action_recommender": ("Recommendation", "Rank action paths and expected impact", ["recommended_path", "expected_impact_usd"]),
    }
    out: list[dict[str, Any]] = []
    for task in sorted(by_task.keys()):
        b = by_task[task]
        title, objective, outputs = titles.get(task, (task.replace("_", " ").title(), "", []))
        out.append({
            "task": task,
            "title": title,
            "objective": objective,
            "algorithm": " + ".join(sorted(b["algos"])),
            "memberCount": int(b["member_count"]),
            "latestVersionId": str(b["latest_version_id"]),
            "lastTrainedUtc": None,
            "outputs": outputs,
        })
    return out


# ---------------------------------------------------------------------------
# 12-14. ML configuration tables
# ---------------------------------------------------------------------------


def get_ml_config_model_selection() -> list[dict[str, Any]]:
    rows = _cfg_rows("ml_config_model_selection")
    rows.sort(key=lambda r: (str(r.get("task") or ""), str(r.get("model_id") or "")))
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
            "createdAt": _utc_iso(r.get("created_at")) if r.get("created_at") else None,
            "updatedBy": str(r.get("updated_by") or r.get("lastEditedBy") or ""),
        }
        for r in rows
    ]


def get_ml_config_feature_engineering() -> list[dict[str, Any]]:
    rows = _cfg_rows("ml_config_feature_engineering")
    rows.sort(key=lambda r: (str(r.get("task") or ""), str(r.get("feature_name") or "")))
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
            "createdAt": _utc_iso(r.get("created_at")) if r.get("created_at") else None,
            "updatedBy": str(r.get("updated_by") or r.get("lastEditedBy") or ""),
        }
        for r in rows
    ]


def get_ml_config_action_paths() -> list[dict[str, Any]]:
    rows = _cfg_rows("ml_config_action_paths")
    rows.sort(key=lambda r: str(r.get("severity") or ""))
    return [
        {
            "configVersion": str(r.get("config_version") or ""),
            "severity": str(r.get("severity") or ""),
            "pathCode": str(r.get("path_code") or ""),
            "pathLabel": str(r.get("path_label") or ""),
            "expectedImpactUsd": round(_to_float(r.get("expected_impact_usd", 0)), 2),
            "isActive": bool(r.get("is_active")),
            "createdAt": _utc_iso(r.get("created_at")) if r.get("created_at") else None,
            "updatedBy": str(r.get("updated_by") or r.get("lastEditedBy") or ""),
        }
        for r in rows
    ]
