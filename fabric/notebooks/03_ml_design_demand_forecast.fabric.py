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

# # ML Design - demand_forecast  (Lakehouse-only, distributed Spark)
#
# Trains the **demand_forecast** regression LightGBM model that predicts
# the next-period `demand_qty` for an open shortage.
#
# **Workflow** (NO external services -- 100% Fabric lakehouse):
#   1. Read `mlcfg.*` snapshot from Lakehouse Delta
#   2. Load source tables from Lakehouse Delta with date-column pushdown
#   3. Build a feature DataFrame via distributed joins + aggregations
#   4. Train LightGBMRegressor with sensible defaults
#   5. Save fitted PipelineModel to lakehouse Files/models/demand_forecast/<vid>
#   6. Upsert a row in `ml.ml_model_registry` (archive prior active row
#      for THIS task only -- other tasks' rows are preserved)
#   7. Append RMSE / MAE / R2 to `ml.ml_training_metrics`
#   8. Append per-feature importance to `ml.ml_feature_importance`
#
# Sibling notebooks:
# Sibling notebooks (numeric prefix = execution order across all 6):
#   - 01_ml_design_risk_classifier    (binary at-risk classifier)
#   - 02_ml_design_action_recommender (multiclass action path)
#   - 04_ml_prediction_risk_classifier
#   - 05_ml_prediction_action_recommender
#   - 06_ml_prediction_demand_forecast (scores this model + rebuilds pred_shortage_insights)
#
# Each task is INDEPENDENT -- no shared helper files. All code is inline.

# CELL ********************

# --- Parameters (Fabric notebook parameter cell; override via run-time params) ---
config_version       = "v2"
date_from            = None
date_to              = None
sample_fraction      = 1.0
random_seed          = 42
do_tuning            = False
cv_folds             = 3
parallelism          = 4
aggregate_children   = True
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
MODELS_FILES_ROOT    = "Files/models"
TASK_NAME            = "demand_forecast"
dry_run              = False

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# !!! CRITICAL: Disable MLflow autolog BEFORE importing SynapseML !!!
try:
    import mlflow
    mlflow.autolog(disable=True, silent=True)
    try:
        import mlflow.pyspark.ml as _mlflow_pyspark_ml
        _mlflow_pyspark_ml.autolog(disable=True, silent=True)
    except Exception:
        pass
    print(f"[{TASK_NAME}] mlflow autolog disabled")
except Exception as _e:
    print(f"[{TASK_NAME}] mlflow not present (ok): {_e}")

import json
import time
from datetime import datetime, timezone
from typing import Any

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import (
    StructType, StructField, StringType, DoubleType, LongType,
)
from pyspark.ml import Pipeline, PipelineModel
from pyspark.ml.feature import Imputer, StringIndexer, VectorAssembler
from pyspark.ml.tuning import CrossValidator, ParamGridBuilder
from pyspark.ml.evaluation import RegressionEvaluator
from synapse.ml.lightgbm import LightGBMRegressor

# --- Diagnostic breadcrumbs ---
import json as _json
import notebookutils as _nu
_BREAD_PATH = f"Files/_diagnostics/design_{TASK_NAME}.json"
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

def _path_exists(p: str) -> bool:
    try:
        return bool(_nu.fs.ls(p))
    except Exception:
        return False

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
print(f"Spark version       : {spark.version}")
print(f"config_version      : {config_version}")
print(f"sample_fraction     : {sample_fraction}")
print(f"do_tuning           : {do_tuning}")
_bread("10_spark_ready", spark_version=spark.version,
       config_version=config_version, do_tuning=do_tuning,
       sample_fraction=float(sample_fraction))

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
    df = spark.read.table(_qualified(table, schema=CONFIG_SCHEMA))
    if where_cv and "config_version" in df.columns:
        df = df.filter(
            (F.col("config_version") == F.lit(where_cv))
            | F.col("config_version").isNull()
            | (F.col("config_version") == F.lit(""))
        )
    return [r.asDict(recursive=True) for r in df.collect()]


# demand_forecast doesn't depend on action_paths or severity vocab, but
# we still verify mlcfg is seeded so a misconfigured environment fails
# fast (instead of silently producing a model trained on a stale config).
models_cfg   = [m for m in _read_delta_config("ml_config_model_selection",     where_cv=config_version) if _truthy(m.get("is_active"))]
features_cfg = [f for f in _read_delta_config("ml_config_feature_engineering", where_cv=config_version) if _truthy(f.get("is_active"))]
paths_cfg    = [p for p in _read_delta_config("ml_config_action_paths",        where_cv=config_version) if _truthy(p.get("is_active"))]
params_cfg   = [p for p in _read_delta_config("ml_config_training_params",     where_cv=config_version) if _truthy(p.get("is_active"))]
if not models_cfg or not features_cfg or not paths_cfg:
    raise RuntimeError(
        f"mlcfg tables empty for config_version={config_version!r}. "
        "Seed via scripts/seed_mlcfg_delta_tables.py.")

print(f"Loaded mlcfg v={config_version}: "
      f"{len(models_cfg)} model rows, {len(features_cfg)} feature rows, "
      f"{len(paths_cfg)} action paths, {len(params_cfg)} training-param rows.")
_bread("20_mlcfg_loaded", n_models=len(models_cfg),
       n_features=len(features_cfg), n_paths=len(paths_cfg),
       n_params=len(params_cfg))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def _read_with_date(table: str, *, date_col: str | None = None) -> DataFrame:
    df = spark.read.table(_qualified(table))
    if date_col and (date_from or date_to):
        if date_col not in df.columns:
            print(f"  warning: {date_col!r} not in {table}, skipping date filter")
            return df
        if date_from:
            df = df.filter(F.col(date_col) >= F.lit(str(date_from)))
        if date_to:
            df = df.filter(F.col(date_col) <= F.lit(str(date_to)))
    return df


def _good_partitions(n_rows: int, target_per_part: int = 500_000,
                     floor_: int = 8, ceiling_: int = 400) -> int:
    return max(floor_, min(ceiling_, max(1, n_rows // target_per_part)))


print(f"[{TASK_NAME}] loading source tables from Lakehouse Delta...")
t0 = time.time()

shortages = _read_with_date("zspm_shortages", date_col="shortdate")
if sample_fraction < 1.0:
    print(f"[{TASK_NAME}]   sampling shortages at fraction={sample_fraction}")
    shortages = shortages.sample(withReplacement=False,
                                  fraction=float(sample_fraction),
                                  seed=int(random_seed))
shortages = shortages.cache()
n_shortages = shortages.count()
n_parts = _good_partitions(n_shortages)
if n_parts != shortages.rdd.getNumPartitions():
    shortages = shortages.repartition(n_parts).cache()
    shortages.count()
print(f"[{TASK_NAME}]   zspm_shortages: {n_shortages:,} rows  partitions={n_parts}  ({time.time()-t0:.1f}s)")
_bread("30_shortages_loaded", n_rows=n_shortages, partitions=n_parts)

supplier    = _read_with_date("supplier")
marc        = _read_with_date("marc")
mbew        = _read_with_date("mbew")
zmmforecast = _read_with_date("zmmforecast")

if aggregate_children:
    print(f"[{TASK_NAME}]   pre-aggregating rpt_purchase_orders + rpt_nci_legacy at Spark...")
    po_agg = (_read_with_date("rpt_purchase_orders")
              .groupBy("po_number", "po_line")
              .agg(F.count(F.lit(1)).alias("open_po_count"),
                   F.max("po_final_create_date").alias("po_latest_create_date"),
                   F.min("po_final_create_date").alias("po_earliest_create_date")))
    nci_agg = (_read_with_date("rpt_nci_legacy")
               .groupBy(F.col("part_number").alias("matnr"))
               .agg(F.count(F.lit(1)).alias("nci_count")))
else:
    po_agg = _read_with_date("rpt_purchase_orders")
    nci_agg = _read_with_date("rpt_nci_legacy")

supplier_b = F.broadcast(supplier)
mbew_b     = F.broadcast(mbew)
zmm_b      = F.broadcast(zmmforecast)
po_b       = F.broadcast(po_agg) if aggregate_children else po_agg
nci_b      = F.broadcast(nci_agg) if aggregate_children else nci_agg

print(f"[{TASK_NAME}] source-load elapsed: {time.time()-t0:.1f}s")
_bread("31_sources_loaded", elapsed_s=round(time.time()-t0, 1),
       aggregate_children=aggregate_children)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

NUMERIC_FEATS = [
    "shrt_qty", "gap_qty", "demand_qty", "supply_qty", "lead_time_days",
    "stock_qty", "forecast_cons", "safety_stock", "reorder_point", "max_stock",
    "open_po_count", "nci_count", "eindt_days", "po_avg_age_days",
]
CATEGORICAL_FEATS = ["buyer_group", "buyer_group_name", "supplier_commodity", "werks"]

print(f"[{TASK_NAME}] building feature frame...")
t0 = time.time()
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
    """v2 lakehouse has eindt/po_final_create_date as `timestamp`/`date`;
    v1 had them as INT yyyymmdd. Single helper handles both transparently."""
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
    F.upper(F.coalesce(F.col("s.ztype"), F.lit(""))).alias("ztype_raw"),
    F.coalesce(F.col("s.zdone_cd"), F.lit("")).alias("zdone_cd"),
    F.coalesce(F.col("s.shrt_qty").cast("double"), F.lit(0.0)).alias("shrt_qty"),
    F.coalesce(F.col("s.gap").cast("double"),       F.lit(0.0)).alias("gap_qty"),
    F.coalesce(F.col("s.menge").cast("double"),     F.lit(0.0)).alias("demand_qty"),
    F.coalesce(F.col("s.sup_qty").cast("double"),   F.lit(0.0)).alias("supply_qty"),
    F.coalesce(F.col("s.plifz").cast("double"),     F.lit(0.0)).alias("lead_time_days"),
    F.coalesce(F.col("mb.lbkum").cast("double"),    F.lit(0.0)).alias("stock_qty"),
    F.coalesce(F.col("zf.cons").cast("double"),     F.lit(0.0)).alias("forecast_cons"),
    F.coalesce(F.col("ma.eisbe").cast("double"),    F.lit(0.0)).alias("safety_stock"),
    F.coalesce(F.col("ma.minbe").cast("double"),    F.lit(0.0)).alias("reorder_point"),
    F.coalesce(F.col("ma.mabst").cast("double"),    F.lit(0.0)).alias("max_stock"),
    F.coalesce(F.col("sup.commodity_head_text"), F.lit("UNK")).alias("supplier_commodity"),
    F.coalesce(F.col("s.ekgrp"), F.lit("UNK")).alias("buyer_group"),
    F.coalesce(F.col("s.eknam"), F.lit("UNK")).alias("buyer_group_name"),
    F.coalesce(F.col("po.open_po_count").cast("double"), F.lit(0.0)).alias("open_po_count"),
    po_latest_d.alias("po_latest_create_date_d"),
    F.coalesce(F.col("nci.nci_count").cast("double"), F.lit(0.0)).alias("nci_count"),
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

features_df = feats.cache()
n_features = features_df.count()
n_parts = _good_partitions(n_features)
features_df = features_df.repartition(n_parts).cache()
features_df.count()
print(f"[{TASK_NAME}]   feature frame: {n_features:,} rows x {len(features_df.columns)} cols  "
      f"partitions={n_parts}  ({time.time()-t0:.1f}s)")
_bread("40_features_built", n_rows=n_features, n_cols=len(features_df.columns),
       partitions=n_parts, elapsed_s=round(time.time()-t0, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Train demand_forecast  -  LightGBMRegressor
# ============================================================================
print(f"[{TASK_NAME}] >>> training <<<")
t_task = time.time()

# demand_forecast only learns from rows where the target is meaningful
# (demand_qty > 0). Zero/negative demand rows would dominate the regression
# loss and bias the model toward predicting 0.
fcst_src = features_df.filter(F.col("demand_qty") > 0.0).select(
    *NUMERIC_FEATS, *CATEGORICAL_FEATS,
    F.col("demand_qty").cast("double").alias("label"),
)

fcst_train, fcst_test = fcst_src.randomSplit([0.8, 0.2], seed=random_seed)
fcst_train = fcst_train.repartition(200).cache()
fcst_test  = fcst_test.repartition(40).cache()
n_train = fcst_train.count(); n_test = fcst_test.count()
print(f"[{TASK_NAME}]   train={n_train:,}  test={n_test:,}")

# 1. Categorical encoding
stages: list[Any] = []
for c in CATEGORICAL_FEATS:
    stages.append(StringIndexer(inputCol=c, outputCol=f"{c}_idx", handleInvalid="keep"))
# 2. Median imputation. Use the numeric features MINUS demand_qty since
#    demand_qty is the label (would create target leakage if used as input).
_input_numeric_feats = [c for c in NUMERIC_FEATS if c != "demand_qty"]
stages.append(Imputer(strategy="median",
                      inputCols=_input_numeric_feats,
                      outputCols=[f"{c}_imp" for c in _input_numeric_feats]))
# 3. Vector assembly
feature_cols = [f"{c}_imp" for c in _input_numeric_feats] + [f"{c}_idx" for c in CATEGORICAL_FEATS]
stages.append(VectorAssembler(inputCols=feature_cols, outputCol="features",
                               handleInvalid="keep"))
# 4. The learner
fcst_learner = LightGBMRegressor(
    featuresCol="features", labelCol="label",
    objective="regression",
    numIterations=500, learningRate=0.05, numLeaves=63,
    featureFraction=0.9, baggingFraction=0.9, baggingFreq=5,
    minDataInLeaf=50, lambdaL2=1.0, verbosity=-1,
    dataTransferMode="bulk",
)
stages.append(fcst_learner)
fcst_pipe = Pipeline(stages=stages)
fcst_eval = RegressionEvaluator(labelCol="label", predictionCol="prediction",
                                 metricName="rmse")

if do_tuning:
    fcst_grid = (ParamGridBuilder()
        .addGrid(fcst_learner.numIterations, [300, 500])
        .addGrid(fcst_learner.numLeaves,    [31, 63])
        .build())
    cv = CrossValidator(estimator=fcst_pipe, estimatorParamMaps=fcst_grid,
                        evaluator=fcst_eval, numFolds=cv_folds,
                        parallelism=parallelism, seed=random_seed)
    fcst_best = cv.fit(fcst_train).bestModel
else:
    fcst_best = fcst_pipe.fit(fcst_train)

fcst_preds = fcst_best.transform(fcst_test)
fcst_rmse = float(fcst_eval.evaluate(fcst_preds))
fcst_mae  = float(RegressionEvaluator(
    labelCol="label", predictionCol="prediction",
    metricName="mae").evaluate(fcst_preds))
fcst_r2   = float(RegressionEvaluator(
    labelCol="label", predictionCol="prediction",
    metricName="r2").evaluate(fcst_preds))

print(f"[{TASK_NAME}]   RMSE={fcst_rmse:.4f}  MAE={fcst_mae:.4f}  R2={fcst_r2:.4f}")
print(f"[{TASK_NAME}]   elapsed: {time.time()-t_task:.1f}s")
_bread("50_trained", rmse=fcst_rmse, mae=fcst_mae, r2=fcst_r2,
       n_train=int(n_train), n_test=int(n_test),
       elapsed_s=round(time.time()-t_task, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Persist fitted PipelineModel to Lakehouse Files
# ============================================================================
version_id = datetime.now(timezone.utc).strftime("v%Y%m%d-%H%M%S")
artifact_path = f"{MODELS_FILES_ROOT}/{TASK_NAME}/{version_id}"
print(f"[{TASK_NAME}] new model_version_id = {version_id}")
print(f"[{TASK_NAME}] artifact_path = {artifact_path}")
_bread("80_save_starting", version_id=version_id, artifact_path=artifact_path,
       dry_run=dry_run)

if not dry_run:
    print(f"[{TASK_NAME}] saving model ...")
    t0 = time.time()
    try:
        fcst_best.write().overwrite().save(artifact_path)
        _bread("81_saved", path=artifact_path,
               exists_after_save=_path_exists(artifact_path))
    except Exception as exc:
        import traceback as _tb
        _bread("81_save_FAILED", ok=False, err=str(exc),
               trace=_tb.format_exc()[:2000])
        raise
    print(f"[{TASK_NAME}]   model write: {time.time()-t0:.1f}s")
else:
    print(f"[{TASK_NAME}] dry_run=True -> skipping model write")
    _bread("80_save_skipped_dry_run")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Upsert this task's row in `ml.ml_model_registry`
# ============================================================================
print(f"[{TASK_NAME}] updating ml.ml_model_registry ...")
now_iso = datetime.now(timezone.utc).isoformat()

new_row = {
    "model_version_id":  version_id,
    "task":              TASK_NAME,
    "model_id":          "lgbm_spark",
    "algorithm":         "LightGBMRegressor(Spark)",
    "ensemble_weight":   1.0,
    "artifact_path":     artifact_path,
    "trained_at":        now_iso,
    "trained_rows":      int(n_features),
    "config_version":    config_version,
    "metrics_json":      json.dumps({
        "test_rmse": fcst_rmse, "test_mae": fcst_mae, "test_r2": fcst_r2,
    }),
    "status":            "active",
    "parent_version_id": None,
}

_registry_schema = StructType([
    StructField("model_version_id",  StringType(), False),
    StructField("task",              StringType(), False),
    StructField("model_id",          StringType(), True),
    StructField("algorithm",         StringType(), True),
    StructField("ensemble_weight",   DoubleType(), True),
    StructField("artifact_path",     StringType(), True),
    StructField("trained_at",        StringType(), True),
    StructField("trained_rows",      LongType(),   True),
    StructField("config_version",    StringType(), True),
    StructField("metrics_json",      StringType(), True),
    StructField("status",            StringType(), True),
    StructField("parent_version_id", StringType(), True),
])
new_df = spark.createDataFrame([new_row], schema=_registry_schema)

registry_qname = f"{OUTPUT_SCHEMA}.ml_model_registry"
_bread("90_registry_writing", table=registry_qname)

if not dry_run:
    try:
        if spark.catalog.tableExists(registry_qname):
            spark.sql(
                f"UPDATE {registry_qname} SET status='archived' "
                f"WHERE task='{TASK_NAME}' AND status='active'"
            )
            (new_df.write.format("delta").mode("append")
                   .option("mergeSchema", "true")
                   .saveAsTable(registry_qname))
            _bread("91_registry_upserted", table=registry_qname)
        else:
            (new_df.write.format("delta").mode("overwrite")
                   .option("overwriteSchema", "true")
                   .saveAsTable(registry_qname))
            _bread("91_registry_created", table=registry_qname)
        n_wrote = spark.read.table(registry_qname).count()
        print(f"[{TASK_NAME}]   {registry_qname} now has {n_wrote} rows")
    except Exception as exc:
        import traceback as _tb
        _bread("91_registry_FAILED", ok=False, err=str(exc),
               trace=_tb.format_exc()[:2000])
        raise
else:
    print(f"[{TASK_NAME}]   dry_run=True -> skipping registry write")
    _bread("91_registry_skipped_dry_run")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Persist per-run training metrics + feature importance to Delta (append)
# ============================================================================
print(f"[{TASK_NAME}] writing training metrics + feature importance to Delta ...")

metrics_rows = [
    {"model_version_id": version_id, "task": TASK_NAME,
     "metric_name": "test_rmse", "metric_value": fcst_rmse, "trained_at": now_iso},
    {"model_version_id": version_id, "task": TASK_NAME,
     "metric_name": "test_mae",  "metric_value": fcst_mae,  "trained_at": now_iso},
    {"model_version_id": version_id, "task": TASK_NAME,
     "metric_name": "test_r2",   "metric_value": fcst_r2,   "trained_at": now_iso},
]

if not dry_run:
    try:
        _metrics_schema = StructType([
            StructField("model_version_id", StringType(), False),
            StructField("task",             StringType(), False),
            StructField("metric_name",      StringType(), False),
            StructField("metric_value",     DoubleType(), True),
            StructField("trained_at",       StringType(), True),
        ])
        (spark.createDataFrame(metrics_rows, schema=_metrics_schema)
              .write.format("delta")
              .mode("append")
              .option("mergeSchema", "true")
              .saveAsTable(f"{OUTPUT_SCHEMA}.ml_training_metrics"))
        print(f"[{TASK_NAME}]   appended {len(metrics_rows)} metric rows")
        _bread("92_metrics_written", n_rows=len(metrics_rows))
    except Exception as exc:
        import traceback as _tb
        _bread("92_metrics_FAILED", ok=False, err=str(exc),
               trace=_tb.format_exc()[:2000])
        raise

importance_rows: list[dict] = []
_learner = fcst_best.stages[-1]
if hasattr(_learner, "getFeatureImportances"):
    try:
        _imps = list(_learner.getFeatureImportances())
        _feat_cols = [f"{c}_imp" for c in _input_numeric_feats] + [f"{c}_idx" for c in CATEGORICAL_FEATS]
        _imps = _imps[:len(_feat_cols)]
        importance_rows = [
            {"model_version_id": version_id, "task": TASK_NAME,
             "feature_name": col, "importance": float(imp),
             "trained_at": now_iso}
            for col, imp in zip(_feat_cols, _imps)
        ]
    except Exception as exc:
        print(f"[{TASK_NAME}]   featureImportances unavailable ({exc})")

if not dry_run and importance_rows:
    try:
        _imp_schema = StructType([
            StructField("model_version_id", StringType(), False),
            StructField("task",             StringType(), False),
            StructField("feature_name",     StringType(), False),
            StructField("importance",       DoubleType(), True),
            StructField("trained_at",       StringType(), True),
        ])
        (spark.createDataFrame(importance_rows, schema=_imp_schema)
              .write.format("delta")
              .mode("append")
              .option("mergeSchema", "true")
              .saveAsTable(f"{OUTPUT_SCHEMA}.ml_feature_importance"))
        print(f"[{TASK_NAME}]   appended {len(importance_rows)} importance rows")
        _bread("93_importance_written", n_rows=len(importance_rows))
    except Exception as exc:
        import traceback as _tb
        _bread("93_importance_FAILED", ok=False, err=str(exc),
               trace=_tb.format_exc()[:2000])
        raise
elif not dry_run:
    _bread("93_importance_skipped_empty")

print(f"[{TASK_NAME}] DONE. model_version_id = {version_id}")
_bread("99_done", version_id=version_id, artifact_path=artifact_path,
       artifact_path_exists=_path_exists(artifact_path))
