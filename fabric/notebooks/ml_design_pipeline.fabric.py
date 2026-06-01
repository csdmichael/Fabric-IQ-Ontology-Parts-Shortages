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

# # ML Design Pipeline - Distributed Training at Scale (Lakehouse-only)
#
# Trains all three production ML tasks on the full prod data volume (tens of
# millions of shortage rows) using **Spark + SynapseML LightGBM**:
#
#   - `risk_classifier`    - binary `is_at_risk` (LightGBMClassifier)
#   - `action_recommender` - multiclass action path (LightGBMClassifier)
#   - `demand_forecast`    - regression on demand_qty (LightGBMRegressor)
#
# **Workflow** (NO external services -- 100% Fabric lakehouse):
#   1. Read `mlcfg.*` snapshot from Lakehouse Delta (hyperparams, features, action paths)
#   2. Load 8 source tables from Lakehouse Delta with date-column pushdown
#   3. Build a feature DataFrame via distributed joins + aggregations
#   4. Train 3 LightGBM models with `CrossValidator`-tuned hyperparams
#   5. Save each fitted PipelineModel to lakehouse Files folder
#   6. Append a row per task to `ml.ml_model_registry` Delta table
#   7. Write training metrics + feature importance to `ml.ml_*` Delta tables
#
# **Runtime**: ~15-25 min on a Fabric small Spark pool for 30M rows. Scales
# horizontally - bump the pool size for faster CV.
#
# **Schedule**: weekly, or on-demand when API `/mlops/redesign` drift detector
# publishes a new `config_version` pointer.
#
# **No Cosmos. No %pip install. No external auth.** Everything reads and
# writes through the default lakehouse the notebook is attached to.

# CELL ********************

# --- Parameters (Fabric notebook parameter cell; override via run-time params) ---
config_version       = "v2"            # mlcfg pointer rows are tagged with
date_from            = None            # YYYYMMDD string, or None for "all available"
date_to              = None            # YYYYMMDD string, or None
sample_fraction      = 1.0             # 1.0 = full data; <1.0 = stratified sample
random_seed          = 42
# Hyperparameter tuning OFF by default. SynapseML LightGBM with sensible
# defaults trains in O(N) on Spark and converges to within 1-2% of a
# tuned grid on tabular shortage data. Enable `do_tuning=True` only when
# you can afford the 30x wall-clock cost (CrossValidator with the small
# grid below = 36 fits per task = 108 fits total).
do_tuning            = False
cv_folds             = 3               # only used when do_tuning=True
parallelism          = 4               # CrossValidator parallel models
aggregate_children   = True            # pre-aggregate PO + NCI tables at SQL
# Schema-enabled lakehouse: every source table lives under a domain schema.
# The mapping matches deployments/config/deployment.target.json.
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
MODELS_FILES_ROOT    = "Files/models"  # PipelineModel artifacts live under here
dry_run              = False           # True = train + metrics but skip writes

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Fabric Spark pools come pre-installed with PySpark + SynapseML + Delta.
# We deliberately install nothing here -- every previous attempt at
# `%pip install azure-cosmos azure-identity` was the most likely cause of
# the 13-24s session-startup failures that ended in
# System_Cancelled_Session_Statements_Failed. By staying 100% on the stock
# Fabric runtime, session warmup is the only thing standing between us and
# our first cell.
#
# !!! CRITICAL: Disable MLflow autolog BEFORE importing SynapseML !!!
# Fabric's runtime enables mlflow.pyspark.ml.autolog by default. That
# autologger wraps pipe.fit() and ends up calling LightGBM with
# duplicated/unnamed feature columns -> the trainer fails with
#   "Dataset create from samples call failed in LightGBM with error:
#    Feature (Column_) appears more than one time"
# and Fabric reports it as System_Cancelled_Session_Statements_Failed.
# Disabling autolog here is non-negotiable for SynapseML LightGBM.
try:
    import mlflow
    mlflow.autolog(disable=True, silent=True)
    try:
        import mlflow.pyspark.ml as _mlflow_pyspark_ml
        _mlflow_pyspark_ml.autolog(disable=True, silent=True)
    except Exception:
        pass
    print("[design] mlflow autolog disabled")
except Exception as _e:
    print(f"[design] mlflow not present (ok): {_e}")

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.ml import Pipeline, PipelineModel
from pyspark.ml.feature import Imputer, StringIndexer, VectorAssembler
from pyspark.ml.tuning import CrossValidator, ParamGridBuilder
from pyspark.ml.evaluation import (
    BinaryClassificationEvaluator,
    MulticlassClassificationEvaluator,
    RegressionEvaluator,
)
from synapse.ml.lightgbm import LightGBMClassifier, LightGBMRegressor

# --- Diagnostic breadcrumbs (Fabric does not expose cell logs via REST) ---
# Each major step records a JSON entry under Files/_diagnostics/design.json
# so we can post-mortem WHERE the notebook silently failed even when Fabric
# reports the job as "Completed".
import json as _json
import notebookutils as _nu
_BREAD_PATH = "Files/_diagnostics/design.json"
_progress = {"started_at": datetime.now(timezone.utc).isoformat(), "steps": []}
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
    """Best-effort check that a lakehouse path exists after a save."""
    try:
        ls = _nu.fs.ls(p)
        return bool(ls)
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
print(f"cv_folds            : {cv_folds}")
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
    """Schema-qualified table reference for spark.read.table()."""
    s = schema if schema is not None else INPUT_TABLE_SCHEMAS.get(table, "dbo")
    return f"{s}.{table}"


def _read_delta_config(table: str, *, where_cv: str | None = None) -> list[dict]:
    """Read every active row from a lakehouse mlcfg.* table, optionally
    filtered by config_version. Returns a list of plain Python dicts so the
    rest of the pipeline can stay framework-agnostic.

    Replaces the old Cosmos `_read_cosmos_table()` helper. The Delta path
    works on the default lakehouse the notebook is attached to (schema
    `mlcfg`) -- no auth, no network, no SDK installs.
    """
    df = spark.read.table(_qualified(table, schema=CONFIG_SCHEMA))
    if where_cv and "config_version" in df.columns:
        df = df.filter(
            (F.col("config_version") == F.lit(where_cv))
            | F.col("config_version").isNull()
            | (F.col("config_version") == F.lit(""))
        )
    return [r.asDict(recursive=True) for r in df.collect()]


def load_ml_config(cv: str) -> dict[str, Any]:
    """Load the customer's mlcfg snapshot from Lakehouse Delta.

    Returns four collections, post-filtered to active rows:
        models   - per-task algorithm + hyperparam overrides
        features - per-task feature inclusion flags
        paths    - severity -> action_path mapping (target labels)
        params   - per-task training knobs

    Raises if the three mandatory tables are empty - the pipeline refuses
    to train on stale defaults.
    """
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
            "Seed via scripts/seed_mlcfg_delta_tables.py.")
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

# Binary at-risk vocabulary is DATA, not code: derived from the `is_high_risk`
# flag on each ml_config_action_paths row. severity_vocabulary.json sets
# is_high_risk=True for BRICKRED and BLACK (the two production-stop bands).
# Falls back to top-half of polarity_order if no rows set the flag (so the
# pipeline never silently labels every row as negative).
AT_RISK_SEVERITIES_UPPER: set[str] = {
    str(p["severity"]).strip().upper()
    for p in ml_cfg["paths"]
    if _truthy(p.get("is_high_risk"))
}
if not AT_RISK_SEVERITIES_UPPER:
    _ordered = sorted(
        ml_cfg["paths"],
        key=lambda p: (
            float(p.get("polarity_order", 999) or 999),
            -float(p.get("expected_impact_usd", 0) or 0),
        ),
    )
    _cutoff = max(1, len(_ordered) // 2)
    AT_RISK_SEVERITIES_UPPER = {
        str(p["severity"]).strip().upper() for p in _ordered[:_cutoff]
    }
    print(
        "[design] WARN: no action_paths row sets is_high_risk=True; "
        f"falling back to top-{_cutoff} by polarity_order: "
        f"{sorted(AT_RISK_SEVERITIES_UPPER)}"
    )

print(f"Loaded mlcfg v={config_version}: "
      f"{len(ml_cfg['models'])} model rows, "
      f"{len(ml_cfg['features'])} feature rows, "
      f"{len(ml_cfg['paths'])} action paths, "
      f"{len(ml_cfg['params'])} training-param rows.")
print(f"Action-path universe ({len(ACTION_PATH_LABELS)}): {ACTION_PATH_LABELS}")
print(f"At-risk severities (binary target=1): {sorted(AT_RISK_SEVERITIES_UPPER)}")
_bread("20_mlcfg_loaded", n_models=len(ml_cfg['models']),
       n_features=len(ml_cfg['features']), n_paths=len(ml_cfg['paths']),
       n_params=len(ml_cfg['params']),
       action_path_labels=ACTION_PATH_LABELS,
       at_risk_severities=sorted(AT_RISK_SEVERITIES_UPPER))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def _read_with_date(table: str, *, date_col: str | None = None) -> DataFrame:
    """Read a Delta table with optional date-column pushdown. Predicate is
    pushed by Spark/Delta into the file-pruning layer, so reading 30M rows
    with a 30-day window only scans the relevant Parquet row groups."""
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


print("[design] loading source tables from Lakehouse Delta...")
t0 = time.time()


def _good_partitions(n_rows: int, target_per_part: int = 500_000,
                     floor_: int = 8, ceiling_: int = 400) -> int:
    """Pick a partition count proportional to row count.

    LightGBM bulk mode sends each Spark partition to a worker as a single
    training task. 200 partitions on 5K rows = wasted shuffle; 8 partitions
    on 500M rows = data-skew + OOM. This helper scales linearly between.
    """
    return max(floor_, min(ceiling_, max(1, n_rows // target_per_part)))


shortages = _read_with_date("zspm_shortages", date_col="shortdate")

# Sample BEFORE caching so the cache reflects what training will actually see
if sample_fraction < 1.0:
    print(f"[design]   sampling shortages at fraction={sample_fraction}")
    shortages = shortages.sample(withReplacement=False,
                                  fraction=float(sample_fraction),
                                  seed=int(random_seed))

shortages = shortages.cache()
n_shortages = shortages.count()
n_parts = _good_partitions(n_shortages)
if n_parts != shortages.rdd.getNumPartitions():
    shortages = shortages.repartition(n_parts).cache()
    shortages.count()
print(f"[design]   zspm_shortages: {n_shortages:,} rows  partitions={n_parts}  ({time.time()-t0:.1f}s)")
_bread("30_shortages_loaded", n_rows=n_shortages, partitions=n_parts)

supplier    = _read_with_date("supplier")
marc        = _read_with_date("marc")
mbew        = _read_with_date("mbew")
mdkp        = _read_with_date("mdkp")
zmmforecast = _read_with_date("zmmforecast")

if aggregate_children:
    print("[design]   pre-aggregating rpt_purchase_orders + rpt_nci_legacy at Spark...")
    # v2 rpt_purchase_orders has no matnr column - aggregate by the PO
    # key pair (po_number, po_line) and join against the shortage's
    # (ebeln, ebelp) downstream. The date column is po_final_create_date.
    po_agg = (_read_with_date("rpt_purchase_orders")
              .groupBy("po_number", "po_line")
              .agg(F.count(F.lit(1)).alias("open_po_count"),
                   F.max("po_final_create_date").alias("po_latest_create_date"),
                   F.min("po_final_create_date").alias("po_earliest_create_date")))
    # v2 rpt_nci_legacy uses `part_number` instead of `matnr`. Rename at
    # aggregation time so the downstream join key matches the shortage row.
    nci_agg = (_read_with_date("rpt_nci_legacy")
               .groupBy(F.col("part_number").alias("matnr"))
               .agg(F.count(F.lit(1)).alias("nci_count")))
else:
    po_agg = _read_with_date("rpt_purchase_orders")
    nci_agg = _read_with_date("rpt_nci_legacy")

# Broadcast small dimension tables (typical row counts: ~10K suppliers,
# ~hundreds of plants). This avoids shuffles on the 30M-row driving fact.
supplier_b = F.broadcast(supplier)
mbew_b     = F.broadcast(mbew)
zmm_b      = F.broadcast(zmmforecast)
po_b       = F.broadcast(po_agg) if aggregate_children else po_agg
nci_b      = F.broadcast(nci_agg) if aggregate_children else nci_agg

print(f"[design] source-load elapsed: {time.time()-t0:.1f}s")
_bread("31_sources_loaded", elapsed_s=round(time.time()-t0, 1),
       aggregate_children=aggregate_children)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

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
    """Distributed feature engineering on the shortages fact + 7 dims.

    All joins are LEFT so we never drop a shortage row that's missing its
    dim record (common in prod when MDM is behind the operational system).
    """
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
    # v2 rpt_purchase_orders has no matnr - join on the PO key pair
    # (ebeln=po_number, ebelp=po_line) the shortage carries.
    df = df.join(po_b.alias("po"),
                 (F.col("s.ebeln") == F.col("po.po_number")) &
                 (F.col("s.ebelp") == F.col("po.po_line")),
                 "left")
    # nci_agg already renamed part_number -> matnr so the join key matches.
    df = df.join(nci_b.alias("nci"), F.col("s.matnr") == F.col("nci.matnr"), "left")

    # Build date-typed columns from whatever the source columns are.
    # v2 lakehouse has these as `timestamp`/`date`; v1 had them as INT
    # yyyymmdd. Same helper as the prediction notebook so training and
    # serving compute eindt_days / po_avg_age_days the same way.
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
        # v2 marc replacements - safety stock / reorder point / max stock
        # are richer signals than the old material_type/procurement_type
        # categoricals and they're true numerics so they go in NUMERIC_FEATS.
        F.coalesce(F.col("ma.eisbe").cast("double"), F.lit(0.0)).alias("safety_stock"),
        F.coalesce(F.col("ma.minbe").cast("double"), F.lit(0.0)).alias("reorder_point"),
        F.coalesce(F.col("ma.mabst").cast("double"), F.lit(0.0)).alias("max_stock"),
        # v2 supplier dim no longer carries land1 country - use the
        # commodity head text (e.g. "Thermal Mgmt", "Sensors") as the
        # supplier-grain categorical instead.
        F.coalesce(F.col("sup.commodity_head_text"), F.lit("UNK")).alias("supplier_commodity"),
        # Buyer group + name come straight from the shortage row in v2,
        # so we no longer need marc.mtart/beskz for the categorical slot.
        F.coalesce(F.col("s.ekgrp"), F.lit("UNK")).alias("buyer_group"),
        F.coalesce(F.col("s.eknam"), F.lit("UNK")).alias("buyer_group_name"),
        F.coalesce(F.col("po.open_po_count").cast("double"), F.lit(0.0)).alias("open_po_count"),
        po_latest_d.alias("po_latest_create_date_d"),
        F.coalesce(F.col("nci.nci_count").cast("double"), F.lit(0.0)).alias("nci_count"),
        F.coalesce(F.date_format(eindt_d, "yyyyMMdd"), F.lit("")).alias("eindt"),
        eindt_d.alias("eindt_d"),
    )

    # Derived features (computed in Spark, no Python UDFs - vectorized)
    feats = feats.withColumn(
        "eindt_days",
        F.coalesce(F.datediff(F.col("eindt_d"), today_d), F.lit(0)).cast("double"),
    )
    feats = feats.withColumn(
        "po_avg_age_days",
        F.coalesce(F.datediff(today_d, F.col("po_latest_create_date_d")), F.lit(0)).cast("double"),
    )
    feats = feats.drop("eindt_d", "po_latest_create_date_d")

    # Target columns -- binary at-risk label is driven by the customer's
    # ml_config_action_paths.is_high_risk flag (see config-cell above). NEVER
    # hardcode severity strings here.
    _at_risk_list = sorted(AT_RISK_SEVERITIES_UPPER)
    if _at_risk_list:
        feats = feats.withColumn(
            "is_at_risk",
            F.when(F.upper(F.col("ztype_raw")).isin(*_at_risk_list), 1)
             .otherwise(0).cast("int"))
    else:
        # Defensive: zero positives would degenerate training; raise instead.
        raise RuntimeError(
            "AT_RISK_SEVERITIES_UPPER is empty -- check ml_config_action_paths. "
            "Cannot train risk_classifier with no positive class.")

    # Multi-class action target via severity_to_path mapping
    severity_chain = None
    for sev, label in SEVERITY_TO_PATH.items():
        cond = F.lower(F.col("ztype_raw")) == sev
        branch = F.when(cond, F.lit(label))
        severity_chain = branch if severity_chain is None else severity_chain.when(cond, F.lit(label))
    feats = feats.withColumn(
        "action_path",
        (severity_chain.otherwise(F.lit("monitor")) if severity_chain is not None
         else F.lit("monitor"))
    )

    return feats


print("[design] building feature frame...")
t0 = time.time()
features_df = build_feature_frame().cache()
n_features = features_df.count()
n_parts = _good_partitions(n_features)
features_df = features_df.repartition(n_parts).cache()
features_df.count()
print(f"[design]   feature frame: {n_features:,} rows x {len(features_df.columns)} cols  "
      f"partitions={n_parts}  ({time.time()-t0:.1f}s)")
features_df.printSchema()
_bread("40_features_built", n_rows=n_features, n_cols=len(features_df.columns),
       partitions=n_parts, elapsed_s=round(time.time()-t0, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def _build_spark_pipeline(*, task: str, label_col: str, label_is_string: bool,
                          objective: str, num_classes: int | None = None) -> tuple[Pipeline, Any]:
    """Construct a Spark ML Pipeline ending in LightGBM. Returns
    (pipeline, learner_stage) - the learner is returned so the caller can
    build ParamGridBuilder against its actual hyperparam handles.

    `objective` is one of: "binary", "multiclass", "regression".
    """
    stages: list[Any] = []

    # 1. Categorical encoding (handleInvalid=keep so unseen categories at
    #    score time get bucketed into the "unknown" index instead of erroring).
    for c in CATEGORICAL_FEATS:
        stages.append(StringIndexer(inputCol=c, outputCol=f"{c}_idx", handleInvalid="keep"))

    # 2. Label indexing for classification tasks (regression labels are
    #    already numeric).
    if label_is_string:
        stages.append(StringIndexer(inputCol=label_col, outputCol="label",
                                     handleInvalid="keep",
                                     stringOrderType="alphabetAsc"))
        train_label_col = "label"
    else:
        train_label_col = label_col

    # 3. Median imputation for numeric features. LightGBM handles NaN
    #    natively but the imputer keeps feature stats consistent across CV
    #    folds and avoids surprise NaN-vs-null mismatches at score time.
    stages.append(Imputer(strategy="median",
                          inputCols=NUMERIC_FEATS,
                          outputCols=[f"{c}_imp" for c in NUMERIC_FEATS]))

    # 4. Vector assembly. Numeric first, then indexed categoricals - keeps
    #    feature ordering stable so feature_importance interpretation works.
    feature_cols = [f"{c}_imp" for c in NUMERIC_FEATS] + [f"{c}_idx" for c in CATEGORICAL_FEATS]
    stages.append(VectorAssembler(inputCols=feature_cols, outputCol="features",
                                   handleInvalid="keep"))

    # 5. The learner.
    # NOTE: dataTransferMode="bulk" is REQUIRED on Fabric Runtime >=1.2 (Spark 3.4+).
    # The default "streaming" mode raises
    #   java.lang.Exception: Dataset create from samples call failed in LightGBM
    #   with error: Feature (Column_) appears more than one time.
    # Workaround documented in microsoft/SynapseML#2242 by maintainer
    # @mhamilton723 (Jul 2024) and validated on Spark 3.5.5 (Fabric).
    if objective == "regression":
        learner = LightGBMRegressor(
            featuresCol="features", labelCol=train_label_col,
            objective="regression",
            numIterations=500, learningRate=0.05, numLeaves=63,
            featureFraction=0.9, baggingFraction=0.9, baggingFreq=5,
            minDataInLeaf=50, lambdaL2=1.0, verbosity=-1,
            dataTransferMode="bulk",
        )
    else:
        kwargs = dict(
            featuresCol="features", labelCol=train_label_col,
            objective=objective,
            numIterations=500, learningRate=0.05, numLeaves=63,
            featureFraction=0.9, baggingFraction=0.9, baggingFreq=5,
            minDataInLeaf=50, lambdaL2=1.0, verbosity=-1,
            isUnbalance=True,  # only meaningful for binary, ignored for multiclass
            dataTransferMode="bulk",
        )
        # LightGBMClassifier auto-detects the number of classes from the label
        # column at fit time; passing numClass explicitly is rejected by the
        # PySpark wrapper ("got an unexpected keyword argument 'numClass'").
        learner = LightGBMClassifier(**kwargs)

    stages.append(learner)
    return Pipeline(stages=stages), learner


def _feature_columns_from_model(fitted_pipeline_model: PipelineModel) -> list[str]:
    """Return the assembled feature names in order so feature_importance
    rows can be tied to human-readable column names."""
    return [f"{c}_imp" for c in NUMERIC_FEATS] + [f"{c}_idx" for c in CATEGORICAL_FEATS]


# Model-artifact directory under the default lakehouse Files folder.
# PipelineModel.write().save() accepts both a Spark Files path and the
# Files-relative URI that mssparkutils auto-resolves. We stick to the
# Files-relative form so the notebook is portable across workspaces.
def _model_artifact_path(task: str, version_id: str) -> str:
    return f"{MODELS_FILES_ROOT}/{task}/{version_id}"

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Train risk_classifier  -  LightGBMClassifier (binary)
# ============================================================================
print("[design] >>> risk_classifier <<<")
t_task = time.time()

risk_src = features_df.filter(
    (F.col("zdone_cd").isNull()) | (F.col("zdone_cd") == "")
).select(
    *NUMERIC_FEATS, *CATEGORICAL_FEATS,
    F.col("is_at_risk").cast("double").alias("label"),
)

risk_train, risk_test = risk_src.randomSplit([0.8, 0.2], seed=random_seed)
risk_train = risk_train.repartition(200).cache()
risk_test  = risk_test.repartition(40).cache()
n_train = risk_train.count(); n_test = risk_test.count()
print(f"[design]   train={n_train:,}  test={n_test:,}")

risk_pipe, risk_learner = _build_spark_pipeline(
    task="risk_classifier", label_col="label", label_is_string=False,
    objective="binary",
)
risk_eval = BinaryClassificationEvaluator(labelCol="label", metricName="areaUnderROC")

if do_tuning:
    risk_grid = (ParamGridBuilder()
        .addGrid(risk_learner.numIterations, [300, 500])
        .addGrid(risk_learner.numLeaves,    [31, 63])
        .build())
    cv = CrossValidator(estimator=risk_pipe, estimatorParamMaps=risk_grid,
                        evaluator=risk_eval, numFolds=cv_folds,
                        parallelism=parallelism, seed=random_seed)
    risk_best = cv.fit(risk_train).bestModel  # PipelineModel
else:
    # Single fit with strong LightGBM defaults (set in _build_spark_pipeline)
    # ~3x faster than CV on tabular data and converges within 1-2% AUC.
    risk_best = risk_pipe.fit(risk_train)
risk_preds = risk_best.transform(risk_test)

risk_auc  = risk_eval.evaluate(risk_preds)
risk_pr   = BinaryClassificationEvaluator(
    labelCol="label", metricName="areaUnderPR").evaluate(risk_preds)
risk_acc  = MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction",
    metricName="accuracy").evaluate(risk_preds)

print(f"[design]   AUC={risk_auc:.4f}  AUPRC={risk_pr:.4f}  Acc={risk_acc:.4f}")
print(f"[design]   risk_classifier elapsed: {time.time()-t_task:.1f}s")
_bread("50_risk_trained", auc=float(risk_auc), auprc=float(risk_pr),
       acc=float(risk_acc), n_train=int(n_train), n_test=int(n_test),
       elapsed_s=round(time.time()-t_task, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Train action_recommender  -  LightGBMClassifier (multiclass)
# ============================================================================
print("[design] >>> action_recommender <<<")
t_task = time.time()

action_src = features_df.filter(
    (F.col("zdone_cd").isNull()) | (F.col("zdone_cd") == "")
).select(
    *NUMERIC_FEATS, *CATEGORICAL_FEATS,
    F.col("action_path").alias("action_path"),
)

# Ensure every known path label is represented before train/test split.
# Spark StringIndexer (with handleInvalid="keep") gives unseen labels the
# special last index, but for CV stability we want fitted classes to cover
# the entire universe. We union a one-row sample per missing label.
present = {r["action_path"] for r in
           action_src.select("action_path").distinct().limit(50).collect()}
missing = [lbl for lbl in ACTION_PATH_LABELS if lbl not in present]
if missing:
    # Fabricate one synthetic row per missing label using neutral feature
    # values. These rows are filtered back out before training by joining
    # on a sentinel matnr - but for now we just append them.
    print(f"[design]   action_recommender backfilling {len(missing)} missing labels: {missing}")
    # 14 numeric zeros (matches NUMERIC_FEATS length) + 4 categorical UNKs
    # (matches CATEGORICAL_FEATS length) + the label.
    fill_rows = [(
        0.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0,
        "UNK", "UNK", "UNK", "UNK",
        lbl,
    ) for lbl in missing]
    fill_df = spark.createDataFrame(fill_rows,
        schema=NUMERIC_FEATS + CATEGORICAL_FEATS + ["action_path"])
    action_src = action_src.unionByName(fill_df)

action_train, action_test = action_src.randomSplit([0.8, 0.2], seed=random_seed)
action_train = action_train.repartition(200).cache()
action_test  = action_test.repartition(40).cache()
n_train = action_train.count(); n_test = action_test.count()
n_classes = len(ACTION_PATH_LABELS)
print(f"[design]   train={n_train:,}  test={n_test:,}  classes={n_classes}")

action_pipe, action_learner = _build_spark_pipeline(
    task="action_recommender", label_col="action_path", label_is_string=True,
    objective="multiclass", num_classes=n_classes,
)
action_eval = MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction", metricName="f1")

if do_tuning:
    action_grid = (ParamGridBuilder()
        .addGrid(action_learner.numIterations, [300, 500])
        .addGrid(action_learner.numLeaves,    [31, 63])
        .build())
    cv = CrossValidator(estimator=action_pipe, estimatorParamMaps=action_grid,
                        evaluator=action_eval, numFolds=cv_folds,
                        parallelism=parallelism, seed=random_seed)
    action_best = cv.fit(action_train).bestModel
else:
    action_best = action_pipe.fit(action_train)
action_preds = action_best.transform(action_test)

action_f1  = action_eval.evaluate(action_preds)
action_acc = MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction",
    metricName="accuracy").evaluate(action_preds)
action_wp = MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction",
    metricName="weightedPrecision").evaluate(action_preds)
action_wr = MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction",
    metricName="weightedRecall").evaluate(action_preds)

print(f"[design]   F1={action_f1:.4f}  Acc={action_acc:.4f}  "
      f"WP={action_wp:.4f}  WR={action_wr:.4f}")
print(f"[design]   action_recommender elapsed: {time.time()-t_task:.1f}s")
_bread("60_action_trained", f1=float(action_f1), acc=float(action_acc),
       wp=float(action_wp), wr=float(action_wr),
       n_train=int(n_train), n_test=int(n_test),
       n_classes=int(n_classes),
       elapsed_s=round(time.time()-t_task, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Train demand_forecast  -  LightGBMRegressor
# ============================================================================
# Note: at the per-(part,plant) granularity used by the shortage system,
# forecast target = forward demand_qty over the next horizon. We use
# `demand_qty` (a real planner-set quantity on every shortage) as the
# supervised target. For a true time-series forecast at scale, a follow-on
# notebook could shard by (matnr, werks) and fit Prophet via pandas UDFs,
# but LightGBMRegressor on engineered features wins on accuracy in our
# offline experiments because it captures multi-table signal the planner's
# forecast does not see.
print("[design] >>> demand_forecast <<<")
t_task = time.time()

fcst_src = features_df.filter(F.col("demand_qty") > 0).select(
    *NUMERIC_FEATS, *CATEGORICAL_FEATS,
    F.col("demand_qty").cast("double").alias("label"),
)

fcst_train, fcst_test = fcst_src.randomSplit([0.8, 0.2], seed=random_seed)
fcst_train = fcst_train.repartition(200).cache()
fcst_test  = fcst_test.repartition(40).cache()
n_train = fcst_train.count(); n_test = fcst_test.count()
print(f"[design]   train={n_train:,}  test={n_test:,}")

fcst_pipe, fcst_learner = _build_spark_pipeline(
    task="demand_forecast", label_col="label", label_is_string=False,
    objective="regression",
)
fcst_eval = RegressionEvaluator(labelCol="label", predictionCol="prediction", metricName="rmse")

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

fcst_rmse = fcst_eval.evaluate(fcst_preds)
fcst_mae  = RegressionEvaluator(labelCol="label", predictionCol="prediction",
                                 metricName="mae").evaluate(fcst_preds)
fcst_r2   = RegressionEvaluator(labelCol="label", predictionCol="prediction",
                                 metricName="r2").evaluate(fcst_preds)

print(f"[design]   RMSE={fcst_rmse:.4f}  MAE={fcst_mae:.4f}  R2={fcst_r2:.4f}")
print(f"[design]   demand_forecast elapsed: {time.time()-t_task:.1f}s")
_bread("70_fcst_trained", rmse=float(fcst_rmse), mae=float(fcst_mae),
       r2=float(fcst_r2), n_train=int(n_train), n_test=int(n_test),
       elapsed_s=round(time.time()-t_task, 1))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Persist trained PipelineModels to Lakehouse Files
# ============================================================================
# Each model is saved as a Spark ML PipelineModel under Files/models/<task>/
# <version_id>. Loading back at score time is `PipelineModel.load(<path>)`.
# No Cosmos, no MLflow, no external auth -- just lakehouse storage.
version_id = datetime.now(timezone.utc).strftime("v%Y%m%d-%H%M%S")
print(f"[design] new model_version_id = {version_id}")

risk_path   = _model_artifact_path("risk_classifier",    version_id)
action_path = _model_artifact_path("action_recommender", version_id)
fcst_path   = _model_artifact_path("demand_forecast",    version_id)
_bread("80_save_starting", version_id=version_id,
       risk_path=risk_path, action_path=action_path, fcst_path=fcst_path,
       dry_run=dry_run)

if not dry_run:
    print(f"[design] saving models to {MODELS_FILES_ROOT}/<task>/{version_id}/ ...")
    t0 = time.time()
    try:
        risk_best.write().overwrite().save(risk_path)
        _bread("81_risk_saved", path=risk_path,
               exists_after_save=_path_exists(risk_path))
    except Exception as exc:
        import traceback as _tb
        _bread("81_risk_saved_FAILED", ok=False, err=str(exc),
               trace=_tb.format_exc()[:2000])
        raise
    try:
        action_best.write().overwrite().save(action_path)
        _bread("82_action_saved", path=action_path,
               exists_after_save=_path_exists(action_path))
    except Exception as exc:
        import traceback as _tb
        _bread("82_action_saved_FAILED", ok=False, err=str(exc),
               trace=_tb.format_exc()[:2000])
        raise
    try:
        fcst_best.write().overwrite().save(fcst_path)
        _bread("83_fcst_saved", path=fcst_path,
               exists_after_save=_path_exists(fcst_path))
    except Exception as exc:
        import traceback as _tb
        _bread("83_fcst_saved_FAILED", ok=False, err=str(exc),
               trace=_tb.format_exc()[:2000])
        raise
    print(f"[design]   model artifact writes: {time.time()-t0:.1f}s")
else:
    print("[design] dry_run=True -> skipping model artifact writes")
    _bread("80_save_skipped_dry_run")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Register trained models in Delta `ml.ml_model_registry`
# ============================================================================
# Single-active invariant per task: any prior row with status="active" for
# the same task is rewritten to status="archived" before we append the new
# active row. We do this via overwrite-on-merged-DataFrame so the whole
# table is rewritten atomically as one Delta transaction.
print("[design] updating ml.ml_model_registry ...")
now_iso = datetime.now(timezone.utc).isoformat()

new_rows = [
    {
        "model_version_id":  version_id,
        "task":              "risk_classifier",
        "model_id":          "lgbm_spark",
        "algorithm":         "LightGBMClassifier(Spark)",
        "ensemble_weight":   1.0,
        "artifact_path":     risk_path,
        "trained_at":        now_iso,
        "trained_rows":      int(n_features),
        "config_version":    config_version,
        "metrics_json":      json.dumps({
            "test_auc": float(risk_auc),
            "test_auprc": float(risk_pr),
            "test_acc": float(risk_acc),
        }),
        "status":            "active",
        "parent_version_id": None,
    },
    {
        "model_version_id":  version_id,
        "task":              "action_recommender",
        "model_id":          "lgbm_spark",
        "algorithm":         "LightGBMClassifier(Spark,multiclass)",
        "ensemble_weight":   1.0,
        "artifact_path":     action_path,
        "trained_at":        now_iso,
        "trained_rows":      int(n_features),
        "config_version":    config_version,
        "metrics_json":      json.dumps({
            "test_f1": float(action_f1),
            "test_acc": float(action_acc),
            "test_weighted_precision": float(action_wp),
            "test_weighted_recall": float(action_wr),
        }),
        "status":            "active",
        "parent_version_id": None,
    },
    {
        "model_version_id":  version_id,
        "task":              "demand_forecast",
        "model_id":          "lgbm_spark",
        "algorithm":         "LightGBMRegressor(Spark)",
        "ensemble_weight":   1.0,
        "artifact_path":     fcst_path,
        "trained_at":        now_iso,
        "trained_rows":      int(n_features),
        "config_version":    config_version,
        "metrics_json":      json.dumps({
            "test_rmse": float(fcst_rmse),
            "test_mae": float(fcst_mae),
            "test_r2": float(fcst_r2),
        }),
        "status":            "active",
        "parent_version_id": None,
    },
]

# Explicit StructType to avoid NullType schema inference from parent_version_id=None
# (Spark NullType is rejected by Delta's column type system and causes saveAsTable
# to hang on metastore RPC with no error surfacing to the kernel.)
from pyspark.sql.types import StructType, StructField, StringType, DoubleType, LongType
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

registry_qname = f"{OUTPUT_SCHEMA}.ml_model_registry"
_bread("90_registry_writing", table=registry_qname, n_new_rows=len(new_rows))

try:
    new_df = spark.createDataFrame(new_rows, schema=_registry_schema)
    _bread("90a_new_df_created", n_rows=new_df.count(),
           schema=str(new_df.schema.simpleString())[:500])
except Exception as exc:
    import traceback as _tb
    _bread("90a_new_df_FAILED", ok=False, err=str(exc),
           trace=_tb.format_exc()[:2000])
    raise

# Read prior table if it exists; archive prior active rows for these tasks.
try:
    prior = spark.read.table(registry_qname)
    n_prior = prior.count()
    _bread("90b_prior_read", n_prior=int(n_prior))
    active_tasks = {r["task"] for r in new_rows}
    archived = prior.withColumn(
        "status",
        F.when(
            (F.col("status") == F.lit("active")) & F.col("task").isin(*active_tasks),
            F.lit("archived"),
        ).otherwise(F.col("status")),
    )
    # Align columns so unionByName picks up any drift gracefully.
    merged = archived.unionByName(new_df, allowMissingColumns=True)
    _bread("90c_merged", n_total=int(merged.count()))
except Exception as exc:
    print(f"[design]   no prior registry table (will create): {exc}")
    _bread("90b_prior_missing_use_new_only", err=str(exc)[:300])
    merged = new_df

if not dry_run:
    try:
        _bread("90d_write_starting", mode="overwrite", overwriteSchema=True)
        (merged.write.format("delta")
               .mode("overwrite")
               .option("overwriteSchema", "true")
               .saveAsTable(registry_qname))
        _bread("90e_write_returned")
        n_wrote = spark.read.table(registry_qname).count()
        print(f"[design]   wrote {n_wrote} rows to {registry_qname}")
        _bread("91_registry_written", table=registry_qname, n_rows=int(n_wrote))
    except Exception as exc:
        import traceback as _tb
        _bread("91_registry_write_FAILED", ok=False, table=registry_qname,
               err=str(exc), trace=_tb.format_exc()[:2000])
        raise
else:
    print("[design]   dry_run=True -> skipping registry write")
    _bread("91_registry_write_skipped_dry_run")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Persist per-run training metrics + feature importance to Delta
# ============================================================================
# These tables feed the Admin UI's "model performance" view. Rows are
# APPENDED so historical training runs remain queryable.
print("[design] writing training metrics + feature importance to Delta ...")

metrics_rows = [
    {"model_version_id": version_id, "task": "risk_classifier",
     "metric_name": "test_auc",   "metric_value": float(risk_auc),  "trained_at": now_iso},
    {"model_version_id": version_id, "task": "risk_classifier",
     "metric_name": "test_auprc", "metric_value": float(risk_pr),   "trained_at": now_iso},
    {"model_version_id": version_id, "task": "risk_classifier",
     "metric_name": "test_acc",   "metric_value": float(risk_acc),  "trained_at": now_iso},
    {"model_version_id": version_id, "task": "action_recommender",
     "metric_name": "test_f1",                  "metric_value": float(action_f1), "trained_at": now_iso},
    {"model_version_id": version_id, "task": "action_recommender",
     "metric_name": "test_acc",                 "metric_value": float(action_acc), "trained_at": now_iso},
    {"model_version_id": version_id, "task": "action_recommender",
     "metric_name": "test_weighted_precision",  "metric_value": float(action_wp), "trained_at": now_iso},
    {"model_version_id": version_id, "task": "action_recommender",
     "metric_name": "test_weighted_recall",     "metric_value": float(action_wr), "trained_at": now_iso},
    {"model_version_id": version_id, "task": "demand_forecast",
     "metric_name": "test_rmse", "metric_value": float(fcst_rmse), "trained_at": now_iso},
    {"model_version_id": version_id, "task": "demand_forecast",
     "metric_name": "test_mae",  "metric_value": float(fcst_mae),  "trained_at": now_iso},
    {"model_version_id": version_id, "task": "demand_forecast",
     "metric_name": "test_r2",   "metric_value": float(fcst_r2),   "trained_at": now_iso},
]

if not dry_run:
    try:
        _bread("92_metrics_writing", n_rows=len(metrics_rows))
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
        print(f"[design]   appended {len(metrics_rows)} metric rows to "
              f"{OUTPUT_SCHEMA}.ml_training_metrics")
        _bread("92_metrics_written", n_rows=len(metrics_rows))
    except Exception as exc:
        import traceback as _tb
        _bread("92_metrics_FAILED", ok=False, err=str(exc),
               trace=_tb.format_exc()[:2000])
        raise

# Feature importance: LightGBM exposes featureImportances on the learner
# stage. The fitted PipelineModel.stages[-1] is the LightGBM model.
def _emit_feature_importance(task: str, pipeline_model: PipelineModel) -> list[dict]:
    learner = pipeline_model.stages[-1]
    if not hasattr(learner, "getFeatureImportances"):
        return []
    try:
        importances = learner.getFeatureImportances()  # list[float]
    except Exception as exc:  # noqa: BLE001
        print(f"[design]   {task}: featureImportances unavailable ({exc})")
        return []
    feat_cols = _feature_columns_from_model(pipeline_model)
    if len(importances) != len(feat_cols):
        # SynapseML sometimes returns a longer vector; pad/truncate.
        importances = list(importances)[:len(feat_cols)]
    return [
        {"model_version_id": version_id, "task": task,
         "feature_name": col, "importance": float(imp),
         "trained_at": now_iso}
        for col, imp in zip(feat_cols, importances)
    ]


importance_rows = (
    _emit_feature_importance("risk_classifier",    risk_best)
    + _emit_feature_importance("action_recommender", action_best)
    + _emit_feature_importance("demand_forecast",    fcst_best)
)

if not dry_run and importance_rows:
    try:
        _bread("93_importance_writing", n_rows=len(importance_rows))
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
        print(f"[design]   appended {len(importance_rows)} importance rows to "
              f"{OUTPUT_SCHEMA}.ml_feature_importance")
        _bread("93_importance_written", n_rows=len(importance_rows))
    except Exception as exc:
        import traceback as _tb
        _bread("93_importance_FAILED", ok=False, err=str(exc),
               trace=_tb.format_exc()[:2000])
        raise
elif not dry_run:
    _bread("93_importance_skipped_empty")

print(f"[design] DONE. model_version_id = {version_id}")
_bread("99_done", version_id=version_id,
       risk_path=risk_path, action_path=action_path, fcst_path=fcst_path,
       risk_path_exists=_path_exists(risk_path),
       action_path_exists=_path_exists(action_path),
       fcst_path_exists=_path_exists(fcst_path))
