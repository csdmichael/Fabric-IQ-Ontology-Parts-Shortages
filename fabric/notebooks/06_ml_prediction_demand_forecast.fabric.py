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

# # ML Prediction - demand_forecast  (Lakehouse-only, distributed Spark)
#
# Scores the **demand_forecast** regression model against today's open
# shortages using the latest `status=active` model_version_id from
# `ml.ml_model_registry` (filtered to task='demand_forecast').
#
# **Outputs**:
#   - `ml.pred_demand_forecast` (Delta, overwrite) -- one row per scored
#     shortage with `forecast_demand`.
#   - `ml.pred_shortage_insights` (Delta, overwrite) -- the joined
#     narrative view used by the dashboard. Reads `ml.pred_shortage_risk`
#     and `ml.pred_action_recommendation` fresh from Delta and joins on
#     `shortage_id`. **This notebook MUST run AFTER the other two
#     prediction notebooks** because of that dependency.
#
# Sibling notebooks (numeric prefix = execution order across all 6):
#   - 01_ml_design_risk_classifier
#   - 02_ml_design_action_recommender
#   - 03_ml_design_demand_forecast (trains this model)
#   - 04_ml_prediction_risk_classifier    (overwrites ml.pred_shortage_risk)     -- MUST RUN BEFORE this notebook
#   - 05_ml_prediction_action_recommender (overwrites ml.pred_action_recommendation) -- MUST RUN BEFORE this notebook
#
# Each task is INDEPENDENT -- no shared helper files. All code is inline.

# CELL ********************

# --- Parameters (Fabric notebook parameter cell; override via run-time params) ---
config_version       = "v2"
date_from            = None
date_to              = None
scoring_window_days  = 36500
random_seed          = 42
INPUT_TABLE_SCHEMAS  = {
    "zspm_shortages":      "ecc",
    "marc":                "ecc",
    "mbew":                "ecc",
    "zmmforecast":         "ecc",
    "supplier":            "mdm",
    "rpt_purchase_orders": "scm",
    "rpt_nci_legacy":      "quality",
}
CONFIG_SCHEMA        = "mlcfg"
OUTPUT_SCHEMA        = "ml"
TASK_NAME            = "demand_forecast"
# If True (default), also rebuild ml.pred_shortage_insights at the end of
# this notebook by joining the 3 pred_* tables on shortage_id. Set False
# to skip the insights rebuild (useful for debugging just the forecast).
build_shortage_insights = True
dry_run                 = False

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# !!! CRITICAL: Disable MLflow autolog BEFORE PipelineModel.load !!!
try:
    import mlflow
    mlflow.autolog(disable=True, silent=True)
    try:
        import mlflow.pyspark.ml as _mlflow_pyspark_ml
        _mlflow_pyspark_ml.autolog(disable=True, silent=True)
    except Exception:
        pass
    print(f"[predict_{TASK_NAME}] mlflow autolog disabled")
except Exception as _e:
    print(f"[predict_{TASK_NAME}] mlflow not present (ok): {_e}")

import time
import traceback as _tb
from datetime import datetime, timedelta, timezone, date as _date
from typing import Any

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.ml import PipelineModel

# Regression flavor of LightGBM model classes -- must be imported before
# PipelineModel.load even though never instantiated directly.
from synapse.ml.lightgbm import (  # noqa: F401
    LightGBMRegressor, LightGBMRegressionModel,
)

# --- Diagnostic breadcrumbs ---
import json as _json
import notebookutils as _nu
_BREAD_PATH = f"Files/_diagnostics/predict_{TASK_NAME}.json"
_progress = {"task": TASK_NAME,
             "started_at": datetime.now(timezone.utc).isoformat(),
             "steps": []}
def _bread(step: str, ok: bool = True, **extra):
    _progress["steps"].append({
        "ts": datetime.now(timezone.utc).isoformat(),
        "step": step, "ok": ok, **extra,
    })
    try:
        _nu.fs.put(_BREAD_PATH, _json.dumps(_progress, indent=2, default=str), overwrite=True)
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


# demand_forecast scoring does not need mlcfg lookups at score time.
_bread("20_mlcfg_skipped_not_needed")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Resolve THIS task's active model and load the PipelineModel
# ============================================================================
print(f"[predict_{TASK_NAME}] resolving active model for "
      f"task={TASK_NAME!r} config_version={config_version!r}...")
registry_qname = f"{OUTPUT_SCHEMA}.ml_model_registry"
try:
    registry_rows = [
        r.asDict(recursive=True)
        for r in spark.read.table(registry_qname).collect()
    ]
    _bread("21_registry_read", n_rows=len(registry_rows), table=registry_qname)
except Exception as exc:
    _bread("21_registry_read_FAILED", ok=False, table=registry_qname,
           err=str(exc), tb=_tb.format_exc()[:2000])
    raise RuntimeError(
        f"Cannot read {registry_qname}. Run ml_design_{TASK_NAME}.fabric.py "
        f"first. Underlying error: {exc}")

active_rows = [
    r for r in registry_rows
    if str(r.get("task", "")) == TASK_NAME
    and str(r.get("status", "")).lower() == "active"
    and str(r.get("config_version", "")) == config_version
]
_bread("22_active_filtered", n_active=len(active_rows))
if not active_rows:
    raise RuntimeError(
        f"No active row in {registry_qname} for task={TASK_NAME!r}, "
        f"config_version={config_version!r}. Run ml_design_{TASK_NAME}.fabric.py.")

active_rows.sort(key=lambda r: str(r.get("trained_at", "")), reverse=True)
active_row = active_rows[0]
version_id = active_row["model_version_id"]
artifact_path = active_row["artifact_path"]
print(f"[predict_{TASK_NAME}] active model_version_id = {version_id}")
print(f"[predict_{TASK_NAME}]   loading model from {artifact_path}")
_bread("30_resolved_version", version_id=version_id, artifact_path=artifact_path)

try:
    fcst_model = PipelineModel.load(artifact_path)
    _bread("31_model_loaded", path=artifact_path)
except Exception as exc:
    _bread("31_model_load_FAILED", ok=False, path=artifact_path,
           err=str(exc), tb=_tb.format_exc()[:2000])
    raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Load scoring frame from Lakehouse Delta (date-window pushdown)
# ============================================================================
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
print(f"[predict_{TASK_NAME}] scoring window: shortdate >= {date_from_eff}  AND  shortdate <= {date_to_eff}")


def _read_with_date(table: str, *, date_col: str | None = None,
                     date_from_v: _date | None = None,
                     date_to_v: _date | None = None) -> DataFrame:
    df = spark.read.table(_qualified(table))
    if date_col and date_col in df.columns:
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


print(f"[predict_{TASK_NAME}] loading source tables...")
t0 = time.time()

_raw_shortages = _read_with_date("zspm_shortages", date_col="shortdate",
                                  date_from_v=date_from_eff_d, date_to_v=date_to_eff_d)
_n_in_window = _raw_shortages.count()
shortages = _raw_shortages.filter(
    (F.col("zdone_cd").isNull()) | (F.col("zdone_cd") == "")
).repartition(200).cache()
n_shortages = shortages.count()
print(f"[predict_{TASK_NAME}]   open shortages in window: {n_shortages:,}  (raw in-window: {_n_in_window:,})")
_bread("40_shortages_loaded", n_shortages=n_shortages,
       date_from=date_from_eff, date_to=date_to_eff,
       n_in_window=_n_in_window)

skip_scoring = (n_shortages == 0)
if skip_scoring:
    print(f"[predict_{TASK_NAME}] no open shortages in window - nothing to score.")

supplier    = _read_with_date("supplier")
marc        = _read_with_date("marc")
mbew        = _read_with_date("mbew")
zmmforecast = _read_with_date("zmmforecast")

po_agg = (_read_with_date("rpt_purchase_orders").groupBy("po_number", "po_line").agg(
    F.count(F.lit(1)).alias("open_po_count"),
    F.max("po_final_create_date").alias("po_latest_create_date"),
    F.min("po_final_create_date").alias("po_earliest_create_date")))
nci_agg = (_read_with_date("rpt_nci_legacy").groupBy(F.col("part_number").alias("matnr"))
            .agg(F.count(F.lit(1)).alias("nci_count")))

supplier_b = F.broadcast(supplier)
mbew_b     = F.broadcast(mbew)
zmm_b      = F.broadcast(zmmforecast)
po_b       = F.broadcast(po_agg)
nci_b      = F.broadcast(nci_agg)

print(f"[predict_{TASK_NAME}]   source-load elapsed: {time.time()-t0:.1f}s")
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
NUMERIC_FEATS = [
    "shrt_qty", "gap_qty", "demand_qty", "supply_qty", "lead_time_days",
    "stock_qty", "forecast_cons", "safety_stock", "reorder_point", "max_stock",
    "open_po_count", "nci_count", "eindt_days", "po_avg_age_days",
]
CATEGORICAL_FEATS = ["buyer_group", "buyer_group_name", "supplier_commodity", "werks"]


def build_feature_frame() -> DataFrame:
    today_d = F.lit(datetime.now(timezone.utc).date())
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
    df = df.join(po_b.alias("po"),
                 (F.col("s.ebeln") == F.col("po.po_number")) &
                 (F.col("s.ebelp") == F.col("po.po_line")),
                 "left")
    df = df.join(nci_b.alias("nci"), F.col("s.matnr") == F.col("nci.matnr"), "left")

    def _to_date_from_any(col, src_type: str):
        t = (src_type or "string").lower()
        if t in {"int", "integer", "bigint", "long", "short"}:
            return F.to_date(col.cast("string"), "yyyyMMdd")
        if t.startswith("timestamp") or t == "date":
            return F.to_date(col)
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
    print(f"[predict_{TASK_NAME}] building feature frame...")
    t0 = time.time()
    features_df = build_feature_frame()
    features_df = features_df.repartition(200).cache()
    n_features = features_df.count()
    print(f"[predict_{TASK_NAME}]   feature frame: {n_features:,} rows  ({time.time()-t0:.1f}s)")
    _bread("50_features_built", n_features=n_features,
           elapsed_s=round(time.time()-t0, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Score + write pred_demand_forecast
# ============================================================================
if not skip_scoring:
    print(f"[predict_{TASK_NAME}] scoring...")
    t0 = time.time()
    fcst_scored = fcst_model.transform(features_df).select(
        "shortage_id", "matnr", "werks",
        F.col("prediction").alias("forecast_demand"),
    )
    fcst_scored = (fcst_scored
                   .withColumn("model_version_id", F.lit(version_id))
                   .withColumn("scored_at",
                               F.lit(datetime.now(timezone.utc).isoformat())))
    fcst_scored = fcst_scored.cache()
    n_scored = fcst_scored.count()
    print(f"[predict_{TASK_NAME}]   scored {n_scored:,} rows in {time.time()-t0:.1f}s")
    _bread("60_scored", n_scored=n_scored, elapsed_s=round(time.time()-t0, 1))

    if not dry_run:
        print(f"[predict_{TASK_NAME}] writing ml.pred_demand_forecast...")
        t_write = time.time()
        try:
            (fcst_scored.select(
                "shortage_id",
                F.col("matnr").alias("part_number"),
                F.col("werks").alias("plant"),
                "forecast_demand",
                "model_version_id", "scored_at",
            ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
               .saveAsTable(f"{OUTPUT_SCHEMA}.pred_demand_forecast"))
            print(f"[predict_{TASK_NAME}]   write elapsed: {time.time()-t_write:.1f}s")
            _bread("70_pred_demand_forecast_written",
                   elapsed_s=round(time.time()-t_write, 1),
                   n_rows=int(n_scored))
        except Exception as exc:
            _bread("70_pred_write_FAILED", ok=False, err=str(exc),
                   tb=_tb.format_exc()[:2000])
            raise
    else:
        print(f"[predict_{TASK_NAME}]   dry_run=True -> skipping Delta write")
        _bread("70_pred_skipped_dry_run")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Rebuild ml.pred_shortage_insights (joined narrative view)
# ----------------------------------------------------------------------------
# Reads the 3 prediction tables fresh from Delta and joins on shortage_id.
# This is the table the API/UI consumes for the per-row narrative.
# Runs LAST because the 3 inputs must already have been written by the
# corresponding ml_prediction_* notebooks.
# ============================================================================
if build_shortage_insights and not dry_run and not skip_scoring:
    print(f"[predict_{TASK_NAME}] rebuilding ml.pred_shortage_insights...")
    t0 = time.time()

    risk_q   = f"{OUTPUT_SCHEMA}.pred_shortage_risk"
    action_q = f"{OUTPUT_SCHEMA}.pred_action_recommendation"
    fcst_q   = f"{OUTPUT_SCHEMA}.pred_demand_forecast"

    missing = [q for q in (risk_q, action_q, fcst_q) if not spark.catalog.tableExists(q)]
    if missing:
        msg = (f"cannot build pred_shortage_insights -- missing input tables: "
               f"{missing}. Run 04_ml_prediction_risk_classifier and "
               f"05_ml_prediction_action_recommender BEFORE this notebook.")
        print(f"[predict_{TASK_NAME}] WARN: {msg}")
        _bread("80_insights_skipped_missing_inputs", ok=False, missing=missing)
    else:
        try:
            risk_df = spark.read.table(risk_q).select(
                F.col("shortage_id"),
                F.col("part_number"),
                F.col("plant"),
                F.col("supplier_id"),
                F.col("risk_score"),
                F.col("risk_band"),
                F.col("days_until_need"),
                F.col("gap_qty"),
                F.col("model_version_id").alias("risk_model_version_id"),
                F.col("scored_at").alias("risk_scored_at"),
            )
            action_df = spark.read.table(action_q).select(
                F.col("shortage_id"),
                F.col("supplier_name"),
                F.col("description"),
                F.col("recommended_path"),
                F.col("action_confidence"),
                F.col("impact_usd"),
                F.col("model_version_id").alias("action_model_version_id"),
                F.col("scored_at").alias("action_scored_at"),
            )
            fcst_df = spark.read.table(fcst_q).select(
                F.col("shortage_id"),
                F.col("forecast_demand"),
                F.col("model_version_id").alias("forecast_model_version_id"),
                F.col("scored_at").alias("forecast_scored_at"),
            )

            insights = (risk_df
                        .join(action_df, "shortage_id", "left")
                        .join(fcst_df,   "shortage_id", "left")
                        .withColumn("scored_at",
                                    F.lit(datetime.now(timezone.utc).isoformat())))

            (insights.write.format("delta").mode("overwrite")
                     .option("overwriteSchema", "true")
                     .saveAsTable(f"{OUTPUT_SCHEMA}.pred_shortage_insights"))
            n_insights = spark.read.table(f"{OUTPUT_SCHEMA}.pred_shortage_insights").count()
            print(f"[predict_{TASK_NAME}]   pred_shortage_insights: {n_insights:,} rows  ({time.time()-t0:.1f}s)")
            _bread("80_insights_written", n_rows=int(n_insights),
                   elapsed_s=round(time.time()-t0, 1))
        except Exception as exc:
            _bread("80_insights_FAILED", ok=False, err=str(exc),
                   tb=_tb.format_exc()[:2000])
            raise
elif not build_shortage_insights:
    _bread("80_insights_disabled_by_flag")
elif skip_scoring:
    _bread("80_insights_skipped_no_shortages")
elif dry_run:
    _bread("80_insights_skipped_dry_run")

print(f"[predict_{TASK_NAME}] DONE. model_version_id = {version_id}")
_bread("99_done", version_id=version_id)
