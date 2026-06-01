# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   },
# META   "dependencies": {
# META     "lakehouse": {
# META       "default_lakehouse": "d487748c-006e-4945-a2ac-9ddb26c999f1",
# META       "default_lakehouse_name": "lh_part_shortages_v2",
# META       "default_lakehouse_workspace_id": "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
# META     }
# META   }
# META }

# MARKDOWN ********************

# # ML Prediction Pipeline - Distributed Scoring at Scale (Lakehouse-only)
#
# Scores all three production tasks against today's open shortages using the
# latest `status=active` model_version_id from the Lakehouse Delta
# `ml.ml_model_registry`.
#
#   - `risk_classifier`    - returns `risk_score` (P(at_risk=1))
#   - `action_recommender` - returns `recommended_path` + confidence + impact USD
#   - `demand_forecast`    - returns `forecast_demand` per shortage
#
# **Write strategy** (single source of truth = Delta; NO Cosmos hot store):
#   - Full predictions  -> Lakehouse Delta `ml.pred_*` (every row, overwrite)
#   - The API reads via the lakehouse SQL endpoint, so sub-second UI queries
#     come from Delta directly. Less moving parts than the old dual-write.
#
# **Runtime**: ~1-3 min on a small Spark pool for a 30-day window of open
# shortages. Tied to scoring window, not to total dataset size.
#
# **Schedule**: hourly (or every 15 min during business hours) via Fabric
# Data Factory pipeline.
#
# **No Cosmos. No %pip install. No external auth.** Everything reads and
# writes through the default lakehouse the notebook is attached to.

# CELL ********************

# --- Parameters (Fabric notebook parameter cell; override via run-time params) ---
config_version       = "v2"
date_from            = None            # YYYYMMDD - scoring window start; None = today - scoring_window_days
date_to              = None            # YYYYMMDD - scoring window end;  None = today
# Default window is intentionally wide (~100 years) so the first scoring
# run after `ml_design_pipeline` lands picks up every open shortage
# regardless of when the generator produced the rows. In production the
# scheduler should pass scoring_window_days=30 (or use date_from/date_to)
# to keep each hourly run cheap.
scoring_window_days  = 36500
random_seed          = 42
# Schema-enabled lakehouse: each source table lives under a domain-specific
# schema. Output pred_* tables write to the 'ml' schema (mirrors ontology).
INPUT_TABLE_SCHEMAS  = {
    "zspm_shortages":      "ecc",
    "marc":                "ecc",
    "mbew":                "ecc",
    "mdkp":                "ecc",
    "zmmforecast":         "ecc",
    "supplier":            "mdm",
    "rpt_purchase_orders": "scm",
    "rpt_nci_legacy":      "quality",
}
CONFIG_SCHEMA        = "mlcfg"         # source of ml_config_* Delta tables
OUTPUT_SCHEMA        = "ml"            # destination for pred_*/ml_* Delta tables
dry_run              = False

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Fabric Spark pools come pre-installed with PySpark + SynapseML + Delta.
# We deliberately install nothing here -- previous attempts at
# `%pip install azure-cosmos azure-identity` were the most likely cause of
# the 13-24s session-startup failures that ended in
# System_Cancelled_Session_Statements_Failed.
#
# !!! CRITICAL: Disable MLflow autolog BEFORE PipelineModel.load !!!
# Fabric's runtime enables mlflow.pyspark.ml.autolog by default. That
# autologger wraps Spark ML transform/fit calls and breaks SynapseML
# LightGBM with "Feature (Column_) appears more than one time" (the
# Spark session is then killed with System_Cancelled_Session_Statements_Failed).
# Same fix as in ml_design_pipeline.fabric.py.
try:
    import mlflow
    mlflow.autolog(disable=True, silent=True)
    try:
        import mlflow.pyspark.ml as _mlflow_pyspark_ml
        _mlflow_pyspark_ml.autolog(disable=True, silent=True)
    except Exception:
        pass
    print("[predict] mlflow autolog disabled")
except Exception as _e:
    print(f"[predict] mlflow not present (ok): {_e}")

import time
from datetime import datetime, timedelta, timezone
from typing import Any

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.ml import PipelineModel
from pyspark.ml.functions import vector_to_array

# SynapseML LightGBM model classes MUST be imported before PipelineModel.load
# even though we never instantiate them directly here. PySpark's
# JavaParams._from_java() walks the saved metadata, sees stages with JVM
# class `com.microsoft.azure.synapse.ml.lightgbm.LightGBMClassificationModel`,
# and tries to import that path as a Python module. Without these imports
# it raises `ModuleNotFoundError: No module named 'com.microsoft.azure'`
# and crashes the whole notebook session.
from synapse.ml.lightgbm import (  # noqa: F401  (registers Py<->JVM mapping)
    LightGBMClassifier, LightGBMClassificationModel,
    LightGBMRegressor, LightGBMRegressionModel,
)

# --- Diagnostic breadcrumbs (Fabric does not expose cell logs via REST) ---
import json as _json
import notebookutils as _nu
_BREAD_PATH = "Files/_diagnostics/prediction.json"
_progress = {"started_at": datetime.now(timezone.utc).isoformat(), "steps": []}
def _bread(step: str, ok: bool = True, **extra):
    _progress["steps"].append({
        "ts": datetime.now(timezone.utc).isoformat(),
        "step": step, "ok": ok, **extra,
    })
    try:
        _nu.fs.put(_BREAD_PATH, _json.dumps(_progress, indent=2), overwrite=True)
    except Exception as e:
        print(f"[bread] failed to write breadcrumb: {e}")
_bread("00_imports_ok")
print("breadcrumb path:", _BREAD_PATH)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

spark = SparkSession.builder.getOrCreate()
spark.conf.set("spark.sql.execution.arrow.pyspark.enabled", "true")
spark.conf.set("spark.sql.adaptive.enabled", "true")
spark.conf.set("spark.sql.adaptive.coalescePartitions.enabled", "true")
spark.conf.set("spark.sql.adaptive.skewJoin.enabled", "true")
spark.conf.set("spark.sql.shuffle.partitions", "400")

print(f"Spark version  : {spark.version}")
print(f"config_version : {config_version}")
_bread("10_spark_ready", spark_version=spark.version)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in {"1", "true", "t", "yes"}


def _qualified(table: str, *, schema: str | None = None) -> str:
    s = schema if schema is not None else INPUT_TABLE_SCHEMAS.get(table, "dbo")
    return f"{s}.{table}"


def _read_delta_config(table: str, *, where_cv: str | None = None) -> list[dict]:
    """Read every active row from a lakehouse mlcfg.* table. Same helper as
    in the design notebook so behaviour stays in lockstep."""
    df = spark.read.table(_qualified(table, schema=CONFIG_SCHEMA))
    if where_cv and "config_version" in df.columns:
        df = df.filter(
            (F.col("config_version") == F.lit(where_cv))
            | F.col("config_version").isNull()
            | (F.col("config_version") == F.lit(""))
        )
    return [r.asDict(recursive=True) for r in df.collect()]


def load_ml_config(cv: str) -> dict[str, Any]:
    models   = _read_delta_config("ml_config_model_selection",     where_cv=cv)
    features = _read_delta_config("ml_config_feature_engineering", where_cv=cv)
    paths    = _read_delta_config("ml_config_action_paths",        where_cv=cv)
    params   = _read_delta_config("ml_config_training_params",     where_cv=cv)
    models   = [m for m in models   if _truthy(m.get("is_active"))]
    features = [f for f in features if _truthy(f.get("is_active"))]
    paths    = [p for p in paths    if _truthy(p.get("is_active"))]
    params   = [p for p in params   if _truthy(p.get("is_active"))]
    if not models or not features or not paths:
        raise RuntimeError(
            f"mlcfg tables empty for config_version={cv!r}. "
            "Seed via scripts/seed_mlcfg_delta_tables.py and run the design "
            "notebook before scoring.")
    return {
        "models":   models,
        "features": features,
        "paths":    paths,
        "params":   {p["task"]: p for p in params},
    }


ml_cfg = load_ml_config(config_version)
SEVERITY_TO_PATH: dict[str, str] = {
    str(p["severity"]).lower(): str(p["path_label"]) for p in ml_cfg["paths"]
}
PATH_TO_IMPACT_USD: dict[str, float] = {
    str(p["path_label"]): float(p.get("expected_impact_usd") or 0.0) for p in ml_cfg["paths"]
}
ACTION_PATH_LABELS = sorted(set(SEVERITY_TO_PATH.values()))

print(f"Loaded mlcfg v={config_version}: "
      f"{len(ml_cfg['models'])} model rows, "
      f"{len(ml_cfg['features'])} feature rows, "
      f"{len(ml_cfg['paths'])} action paths, "
      f"{len(ml_cfg['params'])} training-param rows.")
print(f"Action-path universe ({len(ACTION_PATH_LABELS)}): {ACTION_PATH_LABELS}")
_bread("20_mlcfg_loaded", n_models=len(ml_cfg["models"]), n_paths=len(ACTION_PATH_LABELS))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Resolve the latest active model_version_id from Delta ml.ml_model_registry
# and load each of the 3 Spark PipelineModels from Files/models/<task>/<id>.
# ============================================================================
print(f"[predict] resolving active models for config_version={config_version!r}...")

import traceback as _tb
registry_qname = f"{OUTPUT_SCHEMA}.ml_model_registry"
try:
    registry_rows = [
        r.asDict(recursive=True)
        for r in spark.read.table(registry_qname).collect()
    ]
    _bread("21_registry_read", n_rows=len(registry_rows), table=registry_qname)
except Exception as exc:
    _bread("21_registry_read_FAILED", ok=False, table=registry_qname,
           err=str(exc), tb=_tb.format_exc())
    raise RuntimeError(
        f"Cannot read {registry_qname}. Run ml_design_pipeline.fabric.py "
        f"first to populate the registry. Underlying error: {exc}")

active_rows = [r for r in registry_rows
                if str(r.get("status", "")).lower() == "active"
                and str(r.get("config_version", "")) == config_version]
_bread("22_active_filtered", n_active=len(active_rows),
       all_statuses=sorted({str(r.get("status", "")) for r in registry_rows}),
       all_cvs=sorted({str(r.get("config_version", "")) for r in registry_rows}))
if not active_rows:
    raise RuntimeError(
        f"No active model rows in {registry_qname} for "
        f"config_version={config_version!r}. Run ml_design_pipeline.fabric.py.")

# All 3 task rows should share the same model_version_id (a design run
# writes them atomically). Pick the most recent if there's drift.
active_rows.sort(key=lambda r: str(r.get("trained_at", "")), reverse=True)
version_id = active_rows[0]["model_version_id"]
print(f"[predict] active model_version_id = {version_id}")

by_task = {r["task"]: r for r in active_rows if r["model_version_id"] == version_id}
required_tasks = ("risk_classifier", "action_recommender", "demand_forecast")
missing = [t for t in required_tasks if t not in by_task]
if missing:
    raise RuntimeError(f"Active version {version_id!r} missing tasks: {missing}")

print("[predict] loading models from lakehouse Files...")
_bread("30_resolved_version", version_id=version_id, tasks=list(by_task.keys()),
       paths={t: by_task[t]["artifact_path"] for t in required_tasks})

for _task in required_tasks:
    _p = by_task[_task]["artifact_path"]
    print(f"[predict]   loading {_task} <- {_p}")
    try:
        _m = PipelineModel.load(_p)
        _bread(f"30_loaded_{_task}", path=_p)
        if _task == "risk_classifier":   risk_model = _m
        elif _task == "action_recommender": action_model = _m
        else: fcst_model = _m
    except Exception as exc:
        _bread(f"30_load_FAILED_{_task}", ok=False, path=_p,
               err=str(exc), tb=_tb.format_exc())
        raise
print(f"[predict]   risk_classifier    : {by_task['risk_classifier']['artifact_path']}")
print(f"[predict]   action_recommender : {by_task['action_recommender']['artifact_path']}")
print(f"[predict]   demand_forecast    : {by_task['demand_forecast']['artifact_path']}")
_bread("31_models_loaded")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Load scoring frame from Lakehouse Delta (date-window pushdown)
# ============================================================================
# Resolve the scoring window:
#   - explicit date_from/date_to wins
#   - otherwise score the last `scoring_window_days` days of shortages
# v2 lakehouse stores date columns as `datetime2` (NOT INT yyyymmdd as v1
# did), so we build the window bounds as Python `date` objects and pass
# them through F.lit(...).cast("date"). Spark's implicit timestamp->date
# cast on the column side then makes the comparison work for both int and
# datetime source columns.
from datetime import date as _date

def _parse_yyyymmdd(s: Any) -> _date:
    s = str(s)
    return _date(int(s[0:4]), int(s[4:6]), int(s[6:8]))

if date_from is None:
    date_from_eff_d = (datetime.now(timezone.utc).date()
                       - timedelta(days=int(scoring_window_days)))
else:
    date_from_eff_d = _parse_yyyymmdd(date_from)
date_to_eff_d = _parse_yyyymmdd(date_to) if date_to else datetime.now(timezone.utc).date()
date_from_eff = date_from_eff_d.strftime("%Y%m%d")
date_to_eff   = date_to_eff_d.strftime("%Y%m%d")
print(f"[predict] scoring window: shortdate >= {date_from_eff}  AND  shortdate <= {date_to_eff}")


def _read_with_date(table: str, *, date_col: str | None = None,
                     date_from_v: _date | None = None,
                     date_to_v: _date | None = None) -> DataFrame:
    df = spark.read.table(_qualified(table))
    if date_col and date_col in df.columns:
        # Cast the source column to DateType so the comparison works for
        # both INT yyyymmdd (legacy v1) and datetime/timestamp (v2). For
        # an INT column F.to_date(col.cast("string"), "yyyyMMdd") is
        # required; for a timestamp/date column F.to_date(col) is enough
        # and tolerates an explicit format being passed.
        src_t = dict(df.dtypes).get(date_col, "string")
        if src_t in {"int", "integer", "bigint", "long", "short"}:
            col_d = F.to_date(F.col(date_col).cast("string"), "yyyyMMdd")
        else:
            col_d = F.to_date(F.col(date_col))
        if date_from_v is not None:
            df = df.filter(col_d >= F.lit(date_from_v))
        if date_to_v is not None:
            df = df.filter(col_d <= F.lit(date_to_v))
    return df


print("[predict] loading source tables...")
t0 = time.time()

# Score only OPEN shortages within the window
_raw_shortages = _read_with_date("zspm_shortages", date_col="shortdate",
                                  date_from_v=date_from_eff_d, date_to_v=date_to_eff_d)
_n_in_window = _raw_shortages.count()
_bread("39_pre_open_filter", n_in_window=_n_in_window,
       date_from=date_from_eff, date_to=date_to_eff)
shortages = _raw_shortages.filter(
    (F.col("zdone_cd").isNull()) | (F.col("zdone_cd") == "")
)
shortages = shortages.repartition(200).cache()
n_shortages = shortages.count()
print(f"[predict]   open shortages in window: {n_shortages:,}  (raw in-window: {_n_in_window:,})")
_bread("40_shortages_loaded", n_shortages=n_shortages,
       date_from=date_from_eff, date_to=date_to_eff,
       n_in_window=_n_in_window)

if n_shortages == 0:
    print("[predict] no open shortages in window - nothing to score. Exiting cleanly.")
    skip_scoring = True
else:
    skip_scoring = False

supplier    = _read_with_date("supplier")
marc        = _read_with_date("marc")
mbew        = _read_with_date("mbew")
zmmforecast = _read_with_date("zmmforecast")

# v2 rpt_purchase_orders has no matnr - aggregate by (po_number, po_line)
# so the join on the shortage's (ebeln, ebelp) keys works. Date column is
# po_final_create_date in v2.
po_agg = (_read_with_date("rpt_purchase_orders").groupBy("po_number", "po_line").agg(
    F.count(F.lit(1)).alias("open_po_count"),
    F.max("po_final_create_date").alias("po_latest_create_date"),
    F.min("po_final_create_date").alias("po_earliest_create_date")))
# v2 rpt_nci_legacy uses `part_number` instead of `matnr`; rename at agg
# time so the downstream join key matches.
nci_agg = (_read_with_date("rpt_nci_legacy").groupBy(F.col("part_number").alias("matnr"))
            .agg(F.count(F.lit(1)).alias("nci_count")))

supplier_b = F.broadcast(supplier)
mbew_b     = F.broadcast(mbew)
zmm_b      = F.broadcast(zmmforecast)
po_b       = F.broadcast(po_agg)
nci_b      = F.broadcast(nci_agg)

print(f"[predict]   source-load elapsed: {time.time()-t0:.1f}s")
_bread("41_source_loaded", elapsed_s=round(time.time()-t0, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Build feature frame  -  IDENTICAL transformations to design notebook
# ============================================================================
# v2 lakehouse drops mbew.salk3 (stock_value) and marc.mtart/beskz
# (material/procurement type). We replace them with marc.eisbe/minbe/mabst
# (safety stock / reorder point / max stock - real v2 columns) and pull
# categoricals from the shortage row itself (ekgrp, eknam) + the supplier
# dim's commodity head text.
NUMERIC_FEATS = [
    "shrt_qty", "gap_qty", "demand_qty", "supply_qty", "lead_time_days",
    "stock_qty", "forecast_cons", "safety_stock", "reorder_point", "max_stock",
    "open_po_count", "nci_count", "eindt_days", "po_avg_age_days",
]
CATEGORICAL_FEATS = ["buyer_group", "buyer_group_name", "supplier_commodity", "werks"]


def build_feature_frame() -> DataFrame:
    today_d = F.lit(datetime.now(timezone.utc).date())  # DateType literal
    df = shortages.alias("s")
    df = df.join(supplier_b.alias("sup"),
                 F.col("s.lifnr") == F.col("sup.supplier_code"), "left")
    df = df.join(marc.alias("ma"),
                 (F.col("s.matnr") == F.col("ma.matnr")) & (F.col("s.werks") == F.col("ma.werks")),
                 "left")
    df = df.join(mbew_b.alias("mb"),
                 (F.col("s.matnr") == F.col("mb.matnr")) & (F.col("s.werks") == F.col("mb.bwkey")),
                 "left")
    df = df.join(zmm_b.alias("zf"),
                 (F.col("s.matnr") == F.col("zf.matnr")) & (F.col("s.werks") == F.col("zf.werks")),
                 "left")
    # v2 rpt_purchase_orders has no matnr - join on the PO key pair.
    df = df.join(po_b.alias("po"),
                 (F.col("s.ebeln") == F.col("po.po_number")) &
                 (F.col("s.ebelp") == F.col("po.po_line")),
                 "left")
    # nci_agg already renamed part_number -> matnr so the join key matches.
    df = df.join(nci_b.alias("nci"), F.col("s.matnr") == F.col("nci.matnr"), "left")

    # Build date-typed columns from whatever the source columns are.
    # v2 lakehouse has these as `timestamp`/`date`; v1 had them as INT
    # yyyymmdd. _to_date_from_any handles both transparently.
    def _to_date_from_any(col, src_type: str):
        t = (src_type or "string").lower()
        if t in {"int", "integer", "bigint", "long", "short"}:
            return F.to_date(col.cast("string"), "yyyyMMdd")
        if t.startswith("timestamp") or t == "date":
            return F.to_date(col)
        # string fallback: try yyyyMMdd
        return F.to_date(col, "yyyyMMdd")

    _eindt_type = shortages.schema["eindt"].dataType.simpleString() if "eindt" in shortages.columns else "string"
    _po_date_type = po_agg.schema["po_latest_create_date"].dataType.simpleString() if "po_latest_create_date" in po_agg.columns else "string"
    eindt_d = _to_date_from_any(F.col("s.eindt"), _eindt_type)
    po_latest_d = _to_date_from_any(F.col("po.po_latest_create_date"), _po_date_type)

    feats = df.select(
        F.col("s.zshortno").alias("shortage_id"),
        F.col("s.matnr").alias("matnr"),
        F.col("s.werks").alias("werks"),
        F.col("s.lifnr").alias("lifnr"),
        F.coalesce(F.col("s.name1"), F.lit("")).alias("supplier_name"),
        F.coalesce(F.col("s.maktx"), F.lit("")).alias("description"),
        F.upper(F.coalesce(F.col("s.ztype"), F.lit(""))).alias("ztype_raw"),
        F.coalesce(F.col("s.zdone_cd"), F.lit("")).alias("zdone_cd"),
        F.coalesce(F.col("s.shrt_qty").cast("double"), F.lit(0.0)).alias("shrt_qty"),
        F.coalesce(F.col("s.gap").cast("double"),       F.lit(0.0)).alias("gap_qty"),
        F.coalesce(F.col("s.menge").cast("double"),     F.lit(0.0)).alias("demand_qty"),
        F.coalesce(F.col("s.sup_qty").cast("double"),   F.lit(0.0)).alias("supply_qty"),
        F.coalesce(F.col("s.plifz").cast("double"),     F.lit(0.0)).alias("lead_time_days"),
        F.coalesce(F.col("mb.lbkum").cast("double"), F.lit(0.0)).alias("stock_qty"),
        F.coalesce(F.col("zf.cons").cast("double"),  F.lit(0.0)).alias("forecast_cons"),
        F.coalesce(F.col("ma.eisbe").cast("double"), F.lit(0.0)).alias("safety_stock"),
        F.coalesce(F.col("ma.minbe").cast("double"), F.lit(0.0)).alias("reorder_point"),
        F.coalesce(F.col("ma.mabst").cast("double"), F.lit(0.0)).alias("max_stock"),
        F.coalesce(F.col("sup.commodity_head_text"), F.lit("UNK")).alias("supplier_commodity"),
        F.coalesce(F.col("s.ekgrp"), F.lit("UNK")).alias("buyer_group"),
        F.coalesce(F.col("s.eknam"), F.lit("UNK")).alias("buyer_group_name"),
        F.coalesce(F.col("po.open_po_count").cast("double"), F.lit(0.0)).alias("open_po_count"),
        po_latest_d.alias("po_latest_create_date_d"),
        F.coalesce(F.col("nci.nci_count").cast("double"), F.lit(0.0)).alias("nci_count"),
        F.coalesce(F.date_format(eindt_d, "yyyyMMdd"), F.lit("")).alias("eindt"),
        eindt_d.alias("eindt_d"),
    )
    feats = feats.withColumn(
        "eindt_days",
        F.coalesce(F.datediff(F.col("eindt_d"), today_d), F.lit(0)).cast("double"),
    )
    feats = feats.withColumn(
        "po_avg_age_days",
        F.coalesce(F.datediff(today_d, F.col("po_latest_create_date_d")), F.lit(0)).cast("double"),
    )
    feats = feats.drop("eindt_d", "po_latest_create_date_d")
    return feats


if not skip_scoring:
    print("[predict] building feature frame...")
    t0 = time.time()
    features_df = build_feature_frame()
    features_df = features_df.repartition(200).cache()
    n_features = features_df.count()
    print(f"[predict]   feature frame: {n_features:,} rows  ({time.time()-t0:.1f}s)")
    _bread("50_features_built", n_features=n_features, elapsed_s=round(time.time()-t0, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Score all 3 tasks (distributed model.transform)
# ============================================================================
if not skip_scoring:
    print("[predict] scoring all 3 tasks...")
    t0 = time.time()

    # risk_classifier  ->  prediction (0/1) + probability vector
    risk_scored = risk_model.transform(features_df).select(
        "shortage_id", "matnr", "werks", "lifnr", "supplier_name",
        "description", "ztype_raw", "shrt_qty", "gap_qty", "demand_qty",
        "lead_time_days", "eindt", "eindt_days",
        F.col("prediction").alias("predicted_is_at_risk"),
        F.col("probability").alias("risk_probability_vec"),
    )
    # Extract P(at_risk=1) from the probability vector (class 1 is the
    # second element). Use vector_to_array to avoid Python UDFs.
    risk_scored = risk_scored.withColumn(
        "risk_score",
        vector_to_array(F.col("risk_probability_vec")).getItem(1)
    ).drop("risk_probability_vec")

    # action_recommender -> prediction (class index) + probability vector
    action_scored = action_model.transform(features_df).select(
        "shortage_id",
        F.col("prediction").alias("action_class_idx"),
        F.col("probability").alias("action_probability_vec"),
    )
    # Recover the string label from the indexer in the action_model.
    # The label StringIndexer is the stage with outputCol == "label".
    label_indexer_stage = next(
        s for s in action_model.stages
        if hasattr(s, "labelsArray") and "label" in (getattr(s, "getOutputCol", lambda: "")() or "")
    )
    labels_for_action = list(label_indexer_stage.labelsArray[0])
    print(f"[predict]   action labels: {labels_for_action}")

    # Map index -> string label via a literal lookup
    action_label_expr = F.element_at(
        F.array(*[F.lit(lbl) for lbl in labels_for_action]),
        (F.col("action_class_idx").cast("int") + F.lit(1))  # 1-based
    )
    action_scored = action_scored.withColumn("recommended_path", action_label_expr) \
                                  .drop("action_class_idx")
    # Confidence = max(prob vector)
    action_scored = action_scored.withColumn(
        "action_confidence",
        F.array_max(vector_to_array(F.col("action_probability_vec")))
    ).drop("action_probability_vec")
    # Impact USD via path_to_impact map
    path_impact_lookup = F.create_map(*[
        x for pair in [[F.lit(k), F.lit(float(v))] for k, v in PATH_TO_IMPACT_USD.items()]
        for x in pair
    ]) if PATH_TO_IMPACT_USD else None
    if path_impact_lookup is not None:
        action_scored = action_scored.withColumn(
            "impact_usd", F.coalesce(path_impact_lookup[F.col("recommended_path")], F.lit(0.0)))
    else:
        action_scored = action_scored.withColumn("impact_usd", F.lit(0.0))

    # demand_forecast -> prediction (regression)
    fcst_scored = fcst_model.transform(features_df).select(
        "shortage_id", "matnr", "werks",
        F.col("prediction").alias("forecast_demand"),
    )

    # Combined view used for the joined narrative table
    combined = (risk_scored
                .join(action_scored, "shortage_id", "left")
                .join(fcst_scored.select("shortage_id", "forecast_demand"),
                      "shortage_id", "left")
                .withColumn("model_version_id", F.lit(version_id))
                .withColumn("scored_at", F.lit(datetime.now(timezone.utc).isoformat())))

    combined = combined.cache()
    n_scored = combined.count()
    print(f"[predict]   scored {n_scored:,} rows in {time.time()-t0:.1f}s")
    _bread("60_scored", n_scored=n_scored, elapsed_s=round(time.time()-t0, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Write full predictions to Delta tables (single source of truth -- ALL rows)
# ============================================================================
# At tens-of-millions scale we keep Delta as the single store. The API/UI
# read via the lakehouse SQL endpoint -- no Cosmos hot store, no dual write.
if not skip_scoring and not dry_run:
    print("[predict] writing prediction tables to Lakehouse Delta...")
    t0 = time.time()

    # pred_shortage_risk -- aligned with the seeded schema
    # (part_number, plant, supplier_id, shortage_id, risk_score, risk_band,
    #  days_until_need, gap_qty, scored_at, model_version_id)
    risk_band_expr = (
        F.when(F.col("risk_score") >= 0.80, F.lit("very_high"))
         .when(F.col("risk_score") >= 0.60, F.lit("high"))
         .when(F.col("risk_score") >= 0.40, F.lit("medium"))
         .when(F.col("risk_score") >= 0.20, F.lit("low"))
         .otherwise(F.lit("very_low"))
    )
    (combined.select(
        F.col("matnr").alias("part_number"),
        F.col("werks").alias("plant"),
        F.col("lifnr").alias("supplier_id"),
        F.col("shortage_id"),
        F.col("risk_score"),
        risk_band_expr.alias("risk_band"),
        F.col("eindt_days").alias("days_until_need"),
        F.col("gap_qty"),
        F.col("scored_at"),
        F.col("model_version_id"),
    ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
       .saveAsTable(f"{OUTPUT_SCHEMA}.pred_shortage_risk"))

    # pred_action_recommendation
    (combined.select(
        "shortage_id",
        F.col("matnr").alias("part_number"),
        F.col("werks").alias("plant"),
        "supplier_name", "description",
        "recommended_path", "action_confidence", "impact_usd",
        "model_version_id", "scored_at",
    ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
       .saveAsTable(f"{OUTPUT_SCHEMA}.pred_action_recommendation"))

    # pred_demand_forecast
    (combined.select(
        "shortage_id",
        F.col("matnr").alias("part_number"),
        F.col("werks").alias("plant"),
        "forecast_demand",
        "model_version_id", "scored_at",
    ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
       .saveAsTable(f"{OUTPUT_SCHEMA}.pred_demand_forecast"))

    # pred_shortage_insights (joined narrative view used by the dashboard)
    (combined.select(
        "shortage_id",
        F.col("matnr").alias("part_number"),
        F.col("werks").alias("plant"),
        F.col("lifnr").alias("supplier_id"),
        "supplier_name", "description",
        "ztype_raw", "shrt_qty", "gap_qty",
        "eindt", F.col("eindt_days").alias("days_until_need"),
        "risk_score", "predicted_is_at_risk",
        "recommended_path", "action_confidence", "impact_usd",
        "forecast_demand",
        "model_version_id", "scored_at",
    ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
       .saveAsTable(f"{OUTPUT_SCHEMA}.pred_shortage_insights"))

    print(f"[predict]   delta writes elapsed: {time.time()-t0:.1f}s")
    _bread("70_delta_writes_done", elapsed_s=round(time.time()-t0, 1))

print(f"[predict] DONE. model_version_id = {version_id}")
_bread("99_done", version_id=version_id)
