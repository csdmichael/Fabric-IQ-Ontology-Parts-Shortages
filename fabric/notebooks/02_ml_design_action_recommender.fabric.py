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

# # ML Design - action_recommender  (Lakehouse-only, distributed Spark)
#
# Trains the **action_recommender** multiclass LightGBM model that picks
# the best action path (e.g., EXPEDITE_PO, ADD_BUFFER, ESCALATE_BUYER ...)
# for an open shortage.
#
# **Workflow** (NO external services -- 100% Fabric lakehouse):
#   1. Read `mlcfg.*` snapshot from Lakehouse Delta (action paths give the
#      class vocabulary + per-class expected impact in USD)
#   2. Load source tables from Lakehouse Delta with date-column pushdown
#   3. Build a feature DataFrame via distributed joins + aggregations
#   4. Train LightGBMClassifier (multiclass) with sensible defaults
#   5. Save fitted PipelineModel to lakehouse Files/models/action_recommender/<vid>
#   6. Upsert a row in `ml.ml_model_registry` (archive prior active row
#      for THIS task only -- other tasks' rows are preserved)
#   7. Append F1 / accuracy / weighted-prec / weighted-recall to `ml.ml_training_metrics`
#   8. Append per-feature importance to `ml.ml_feature_importance`
#
# Sibling notebooks:
# Sibling notebooks (numeric prefix = execution order across all 6):
#   - 01_ml_design_risk_classifier    (binary at-risk classifier)
#   - 03_ml_design_demand_forecast    (regression on demand_qty)
#   - 04_ml_prediction_risk_classifier
#   - 05_ml_prediction_action_recommender (scores this model)
#   - 06_ml_prediction_demand_forecast (also rebuilds pred_shortage_insights)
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
TASK_NAME            = "action_recommender"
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
from pyspark.ml.evaluation import MulticlassClassificationEvaluator
from synapse.ml.lightgbm import LightGBMClassifier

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


models_cfg   = [m for m in _read_delta_config("ml_config_model_selection",     where_cv=config_version) if _truthy(m.get("is_active"))]
features_cfg = [f for f in _read_delta_config("ml_config_feature_engineering", where_cv=config_version) if _truthy(f.get("is_active"))]
paths_cfg    = [p for p in _read_delta_config("ml_config_action_paths",        where_cv=config_version) if _truthy(p.get("is_active"))]
params_cfg   = [p for p in _read_delta_config("ml_config_training_params",     where_cv=config_version) if _truthy(p.get("is_active"))]
if not models_cfg or not features_cfg or not paths_cfg:
    raise RuntimeError(
        f"mlcfg tables empty for config_version={config_version!r}. "
        "Seed via scripts/seed_mlcfg_delta_tables.py.")

# --- Severity -> action-path mapping derived from mlcfg.ml_config_action_paths ---
# Seeder schema uses `path_label` (with `path_code` as a short form); legacy
# code referenced `action_path`. Accept any of the three so the notebook is
# robust regardless of which seeder version populated the table.
SEVERITY_TO_PATH:       dict[str, str]   = {}
PATH_TO_IMPACT_USD:     dict[str, float] = {}
ACTION_PATH_LABELS:     list[str]        = []
_seen_paths: set[str] = set()
def _path_value(r: dict) -> str:
    v = r.get("path_label") or r.get("action_path") or r.get("path_code") or ""
    return str(v).strip().upper()
for row in sorted(paths_cfg, key=lambda r: float(r.get("polarity_order", 999) or 999)):
    sev = str(row["severity"]).strip().upper()
    ap  = _path_value(row)
    if not ap:
        continue
    SEVERITY_TO_PATH[sev] = ap
    try:
        PATH_TO_IMPACT_USD[ap] = float(row.get("expected_impact_usd", 0.0) or 0.0)
    except Exception:
        PATH_TO_IMPACT_USD[ap] = 0.0
    if ap not in _seen_paths:
        ACTION_PATH_LABELS.append(ap)
        _seen_paths.add(ap)

if not ACTION_PATH_LABELS:
    raise RuntimeError(
        "ACTION_PATH_LABELS is empty -- check ml_config_action_paths. "
        "Cannot train action_recommender with no class vocabulary.")

print(f"Loaded mlcfg v={config_version}: "
      f"{len(models_cfg)} model rows, {len(features_cfg)} feature rows, "
      f"{len(paths_cfg)} action paths, {len(params_cfg)} training-param rows.")
print(f"Action-path vocabulary ({len(ACTION_PATH_LABELS)}): {ACTION_PATH_LABELS}")
_bread("20_mlcfg_loaded", n_models=len(models_cfg),
       n_features=len(features_cfg), n_paths=len(paths_cfg),
       n_params=len(params_cfg),
       n_action_classes=len(ACTION_PATH_LABELS))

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

# severity -> action_path translation via map literal
sev_keys = list(SEVERITY_TO_PATH.keys())
sev_vals = [SEVERITY_TO_PATH[k] for k in sev_keys]
_kv_pairs: list = []
for k, v in zip(sev_keys, sev_vals):
    _kv_pairs.append(F.lit(k))
    _kv_pairs.append(F.lit(v))
sev_map = F.create_map(*_kv_pairs) if _kv_pairs else None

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

# action_path label: lookup via map; defaults to first label for unmapped severities
_default_path = ACTION_PATH_LABELS[0]
if sev_map is not None:
    feats = feats.withColumn(
        "action_path",
        F.coalesce(sev_map[F.col("ztype_raw")], F.lit(_default_path)),
    )
else:
    feats = feats.withColumn("action_path", F.lit(_default_path))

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
# Train action_recommender  -  LightGBMClassifier (multiclass)
# ============================================================================
print(f"[{TASK_NAME}] >>> training <<<")
t_task = time.time()

action_src = features_df.select(
    *NUMERIC_FEATS, *CATEGORICAL_FEATS,
    F.col("action_path").alias("label_str"),
)
# Guarantee every class appears at least once so StringIndexer's vocabulary
# is the full ACTION_PATH_LABELS regardless of data distribution. This
# matters at score-time when we expand labelsArray to a class index map.
existing_classes = {r["label_str"] for r in action_src.select("label_str").distinct().collect()}
missing_classes  = [c for c in ACTION_PATH_LABELS if c not in existing_classes]
if missing_classes:
    print(f"[{TASK_NAME}]   backfilling absent classes with synthetic UNK rows: {missing_classes}")
    _backfill_rows = []
    for c in missing_classes:
        _backfill_rows.append({**{n: 0.0 for n in NUMERIC_FEATS},
                                **{n: "UNK" for n in CATEGORICAL_FEATS},
                                "label_str": c})
    _backfill_schema = StructType(
        [StructField(n, DoubleType(), True) for n in NUMERIC_FEATS]
        + [StructField(n, StringType(), True) for n in CATEGORICAL_FEATS]
        + [StructField("label_str", StringType(), True)]
    )
    action_src = action_src.unionByName(
        spark.createDataFrame(_backfill_rows, schema=_backfill_schema)
    )

action_train, action_test = action_src.randomSplit([0.8, 0.2], seed=random_seed)
action_train = action_train.repartition(200).cache()
action_test  = action_test.repartition(40).cache()
n_train = action_train.count(); n_test = action_test.count()
print(f"[{TASK_NAME}]   train={n_train:,}  test={n_test:,}  classes={len(ACTION_PATH_LABELS)}")

# 1. Label encoder
stages: list[Any] = [
    StringIndexer(inputCol="label_str", outputCol="label",
                  handleInvalid="keep"),
]
# 2. Categorical encoders
for c in CATEGORICAL_FEATS:
    stages.append(StringIndexer(inputCol=c, outputCol=f"{c}_idx", handleInvalid="keep"))
# 3. Median imputation
stages.append(Imputer(strategy="median",
                      inputCols=NUMERIC_FEATS,
                      outputCols=[f"{c}_imp" for c in NUMERIC_FEATS]))
# 4. Vector assembly
feature_cols = [f"{c}_imp" for c in NUMERIC_FEATS] + [f"{c}_idx" for c in CATEGORICAL_FEATS]
stages.append(VectorAssembler(inputCols=feature_cols, outputCol="features",
                               handleInvalid="keep"))
# 5. The learner
action_learner = LightGBMClassifier(
    featuresCol="features", labelCol="label",
    objective="multiclass",
    numIterations=500, learningRate=0.05, numLeaves=63,
    featureFraction=0.9, baggingFraction=0.9, baggingFreq=5,
    minDataInLeaf=50, lambdaL2=1.0, verbosity=-1,
    dataTransferMode="bulk",
)
stages.append(action_learner)
action_pipe = Pipeline(stages=stages)
action_eval_f1 = MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction", metricName="f1")

if do_tuning:
    action_grid = (ParamGridBuilder()
        .addGrid(action_learner.numIterations, [300, 500])
        .addGrid(action_learner.numLeaves,    [31, 63])
        .build())
    cv = CrossValidator(estimator=action_pipe, estimatorParamMaps=action_grid,
                        evaluator=action_eval_f1, numFolds=cv_folds,
                        parallelism=parallelism, seed=random_seed)
    action_best = cv.fit(action_train).bestModel
else:
    action_best = action_pipe.fit(action_train)

action_preds = action_best.transform(action_test)
action_f1  = float(action_eval_f1.evaluate(action_preds))
action_acc = float(MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction",
    metricName="accuracy").evaluate(action_preds))
action_wp  = float(MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction",
    metricName="weightedPrecision").evaluate(action_preds))
action_wr  = float(MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction",
    metricName="weightedRecall").evaluate(action_preds))

print(f"[{TASK_NAME}]   F1={action_f1:.4f}  Acc={action_acc:.4f}  "
      f"WPrec={action_wp:.4f}  WRec={action_wr:.4f}")
print(f"[{TASK_NAME}]   elapsed: {time.time()-t_task:.1f}s")
_bread("50_trained", f1=action_f1, acc=action_acc, w_prec=action_wp, w_rec=action_wr,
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
        action_best.write().overwrite().save(artifact_path)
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
    "algorithm":         "LightGBMClassifier(Spark,multiclass)",
    "ensemble_weight":   1.0,
    "artifact_path":     artifact_path,
    "trained_at":        now_iso,
    "trained_rows":      int(n_features),
    "config_version":    config_version,
    "metrics_json":      json.dumps({
        "test_f1": action_f1, "test_acc": action_acc,
        "test_weighted_precision": action_wp,
        "test_weighted_recall":    action_wr,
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
     "metric_name": "test_f1",                  "metric_value": action_f1, "trained_at": now_iso},
    {"model_version_id": version_id, "task": TASK_NAME,
     "metric_name": "test_acc",                 "metric_value": action_acc, "trained_at": now_iso},
    {"model_version_id": version_id, "task": TASK_NAME,
     "metric_name": "test_weighted_precision",  "metric_value": action_wp, "trained_at": now_iso},
    {"model_version_id": version_id, "task": TASK_NAME,
     "metric_name": "test_weighted_recall",     "metric_value": action_wr, "trained_at": now_iso},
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
_learner = action_best.stages[-1]
if hasattr(_learner, "getFeatureImportances"):
    try:
        _imps = list(_learner.getFeatureImportances())
        _feat_cols = [f"{c}_imp" for c in NUMERIC_FEATS] + [f"{c}_idx" for c in CATEGORICAL_FEATS]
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
