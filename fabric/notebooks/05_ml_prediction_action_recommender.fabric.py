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

# # ML Prediction - action_recommender  (Lakehouse-only, distributed Spark)
#
# Scores the **action_recommender** multiclass model against today's open
# shortages using the latest `status=active` model_version_id from
# `ml.ml_model_registry` (filtered to task='action_recommender').
#
# **Outputs**:
#   - `ml.pred_action_recommendation` (Delta, overwrite) -- one row per
#     scored shortage with `recommended_path` + `action_confidence` +
#     `impact_usd` (from mlcfg.ml_config_action_paths.expected_impact_usd).
#
# Sibling notebooks:
# Sibling notebooks (numeric prefix = execution order across all 6):
#   - 01_ml_design_risk_classifier
#   - 02_ml_design_action_recommender (trains this model)
#   - 03_ml_design_demand_forecast
#   - 04_ml_prediction_risk_classifier (overwrites ml.pred_shortage_risk)
#   - 06_ml_prediction_demand_forecast (overwrites ml.pred_demand_forecast + ml.pred_shortage_insights) -- MUST RUN LAST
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
TASK_NAME            = "action_recommender"
dry_run              = False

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
from pyspark.ml.functions import vector_to_array

from synapse.ml.lightgbm import (  # noqa: F401  (registers Py<->JVM mapping)
    LightGBMClassifier, LightGBMClassificationModel,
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


# action_recommender DOES need mlcfg.ml_config_action_paths at score time
# to translate path_label -> expected_impact_usd (the model's prediction
# is a class index; the USD impact comes from the config table).
def _read_delta_config(table: str, *, where_cv: str | None = None) -> list[dict]:
    df = spark.read.table(_qualified(table, schema=CONFIG_SCHEMA))
    if where_cv and "config_version" in df.columns:
        df = df.filter(
            (F.col("config_version") == F.lit(where_cv))
            | F.col("config_version").isNull()
            | (F.col("config_version") == F.lit(""))
        )
    return [r.asDict(recursive=True) for r in df.collect()]


paths_cfg = [p for p in _read_delta_config("ml_config_action_paths",
                                            where_cv=config_version)
             if _truthy(p.get("is_active"))]
if not paths_cfg:
    raise RuntimeError(
        f"mlcfg.ml_config_action_paths empty for config_version={config_version!r}. "
        "Seed via scripts/seed_mlcfg_delta_tables.py.")

PATH_TO_IMPACT_USD: dict[str, float] = {}
def _path_value(r: dict) -> str:
    v = r.get("path_label") or r.get("action_path") or r.get("path_code") or ""
    return str(v).strip().upper()
for p in paths_cfg:
    ap = _path_value(p)
    if not ap:
        continue
    try:
        PATH_TO_IMPACT_USD[ap] = float(p.get("expected_impact_usd", 0.0) or 0.0)
    except Exception:
        PATH_TO_IMPACT_USD[ap] = 0.0
print(f"PATH_TO_IMPACT_USD ({len(PATH_TO_IMPACT_USD)}): {PATH_TO_IMPACT_USD}")
_bread("20_mlcfg_loaded", n_paths=len(PATH_TO_IMPACT_USD))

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
    action_model = PipelineModel.load(artifact_path)
    _bread("31_model_loaded", path=artifact_path)
except Exception as exc:
    _bread("31_model_load_FAILED", ok=False, path=artifact_path,
           err=str(exc), tb=_tb.format_exc()[:2000])
    raise

# Pull the per-class label vocabulary out of the saved StringIndexer
# (the label encoder is the stage with outputCol == "label").
label_indexer_stage = next(
    s for s in action_model.stages
    if hasattr(s, "labelsArray") and "label" in (getattr(s, "getOutputCol", lambda: "")() or "")
)
labels_for_action = list(label_indexer_stage.labelsArray[0])
print(f"[predict_{TASK_NAME}]   action labels: {labels_for_action}")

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
    print(f"[predict_{TASK_NAME}] no open shortages in window - nothing to score. Exiting cleanly.")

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
# Score + write pred_action_recommendation
# ============================================================================
if not skip_scoring:
    print(f"[predict_{TASK_NAME}] scoring...")
    t0 = time.time()
    action_scored = action_model.transform(features_df).select(
        "shortage_id", "matnr", "werks",
        "supplier_name", "description",
        F.col("prediction").alias("action_class_idx"),
        F.col("probability").alias("action_probability_vec"),
    )
    # Map index -> string label via a literal lookup. labels_for_action
    # was extracted from the StringIndexer's labelsArray earlier; we
    # rebuild the array literal inline (no Python UDF).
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
            "impact_usd",
            F.coalesce(path_impact_lookup[F.upper(F.col("recommended_path"))],
                       F.lit(0.0)))
    else:
        action_scored = action_scored.withColumn("impact_usd", F.lit(0.0))

    action_scored = (action_scored
                     .withColumn("model_version_id", F.lit(version_id))
                     .withColumn("scored_at",
                                 F.lit(datetime.now(timezone.utc).isoformat())))
    action_scored = action_scored.cache()
    n_scored = action_scored.count()
    print(f"[predict_{TASK_NAME}]   scored {n_scored:,} rows in {time.time()-t0:.1f}s")
    _bread("60_scored", n_scored=n_scored, elapsed_s=round(time.time()-t0, 1))

    if not dry_run:
        print(f"[predict_{TASK_NAME}] writing ml.pred_action_recommendation...")
        t_write = time.time()
        try:
            (action_scored.select(
                "shortage_id",
                F.col("matnr").alias("part_number"),
                F.col("werks").alias("plant"),
                "supplier_name", "description",
                "recommended_path", "action_confidence", "impact_usd",
                "model_version_id", "scored_at",
            ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
               .saveAsTable(f"{OUTPUT_SCHEMA}.pred_action_recommendation"))
            print(f"[predict_{TASK_NAME}]   write elapsed: {time.time()-t_write:.1f}s")
            _bread("70_pred_action_recommendation_written",
                   elapsed_s=round(time.time()-t_write, 1),
                   n_rows=int(n_scored))
        except Exception as exc:
            _bread("70_pred_write_FAILED", ok=False, err=str(exc),
                   tb=_tb.format_exc()[:2000])
            raise
    else:
        print(f"[predict_{TASK_NAME}]   dry_run=True -> skipping Delta write")
        _bread("70_pred_skipped_dry_run")

print(f"[predict_{TASK_NAME}] DONE. model_version_id = {version_id}")
_bread("99_done", version_id=version_id)
