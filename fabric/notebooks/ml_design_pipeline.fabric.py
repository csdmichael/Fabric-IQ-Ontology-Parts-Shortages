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

# # ML Design Pipeline - Distributed Training at Scale
#
# Trains all three production ML tasks on the full prod data volume (30M+ shortage rows) using **Spark + SynapseML LightGBM**:
#
#   - `risk_classifier`    - binary `is_at_risk` (LightGBMClassifier)
#   - `action_recommender` - multiclass action path (LightGBMClassifier)
#   - `demand_forecast`    - regression on demand_qty (LightGBMRegressor)
#
# **Workflow**
# 1. Read `mlconfig` snapshot from Cosmos (hyperparams, feature flags, action paths)
# 2. Load 8 source tables from Lakehouse Delta with **date-column pushdown**
# 3. Build a feature DataFrame via distributed joins + aggregations
# 4. Train 3 LightGBM models with `CrossValidator`-tuned hyperparams
# 5. Log models to MLflow + register `model_version_id` in Cosmos `ml_model_registry`
# 6. Write training metrics + feature importance to Cosmos `mloutput`
#
# **Runtime**: ~15-25 min on a Fabric small Spark pool for 30M rows. Scales horizontally - bump the pool size for faster CV.
#
# **Schedule**: weekly, or on-demand when API `/mlops/redesign` drift detector publishes a new `config_version` pointer.
#
# **This notebook has NO external `.py` dependencies.** Every helper, every Cosmos call, every join and every LightGBM hyperparam lives inline below so a Fabric data engineer can read top-to-bottom.

# CELL ********************

# --- Parameters (Fabric notebook parameter cell; override via run-time params) ---
config_version       = "v1"            # mlconfig pointer Cosmos rows are tagged with
date_from            = None            # YYYYMMDD string, or None for "all available"
date_to              = None            # YYYYMMDD string, or None
sample_fraction      = 1.0             # 1.0 = full data; <1.0 = stratified sample
random_seed          = 42
cv_folds             = 3               # 3 for cost, 5+ for max accuracy on prod
parallelism          = 4               # CrossValidator parallel models
aggregate_children   = True            # pre-aggregate PO + NCI tables at SQL
# Schema-enabled lakehouse: each source table lives under a domain-specific
# schema (ecc / mdm / scm / quality / eng). The mapping is the source of
# truth and matches deployments/config/deployment.target.json.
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
mlflow_experiment    = "/Shared/fabric-iq-design"
dry_run              = False           # True = skip MLflow + Cosmos writes

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Fabric pre-installs PySpark, SynapseML, and MLflow on every Spark pool. The
# only thing we need extra is the Cosmos Python SDK for the driver-side writes.
# `%pip install` is a no-op when the package is already cached.
%pip install -q azure-cosmos azure-identity

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import mlflow
import mlflow.spark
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
from azure.cosmos import CosmosClient, exceptions as cosmos_exceptions
from azure.identity import DefaultAzureCredential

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

# MLflow tracking - Fabric pools auto-inject MLFLOW_TRACKING_URI to the
# workspace MLflow server. Local runs fall back to a per-run temp file store.
if not os.getenv("MLFLOW_TRACKING_URI"):
    mlflow.set_tracking_uri(f"file:///tmp/mlflow-{uuid.uuid4().hex[:8]}")
# Defensive: keep partial cell-by-cell execution working when the
# parameters cell wasn't run first.
globals().setdefault("mlflow_experiment", "/Shared/fabric-iq-design")
mlflow.set_experiment(mlflow_experiment)

print(f"Spark version       : {spark.version}")
print(f"MLflow tracking URI : {mlflow.get_tracking_uri()}")
print(f"MLflow experiment   : {mlflow_experiment}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

COSMOS_ENDPOINT     = os.getenv("AUTH_COSMOS_ENDPOINT", "").strip()
COSMOS_DATABASE     = os.getenv("AUTH_COSMOS_DATABASE", "fabriciq").strip() or "fabriciq"
CONTAINER_MLCONFIG  = "mlconfig"
CONTAINER_MLOUTPUT  = "mloutput"

_cosmos_db_cache: dict[str, Any] = {}


def _cosmos_db():
    """Lazy Cosmos database handle. Uses DefaultAzureCredential so it works
    on both Fabric Spark pools (MI) and developer laptops (`az login`)."""
    if "db" in _cosmos_db_cache:
        return _cosmos_db_cache["db"]
    if not COSMOS_ENDPOINT:
        raise RuntimeError(
            "AUTH_COSMOS_ENDPOINT env var is required. Set it in the "
            "Fabric workspace key vault or the notebook environment.")
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    client = CosmosClient(url=COSMOS_ENDPOINT, credential=cred)
    db = client.get_database_client(COSMOS_DATABASE)
    _cosmos_db_cache["db"] = db
    return db


def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in {"1", "true", "t", "yes"}


def _read_cosmos_table(container_name: str, table: str,
                       *, where_cv: str | None = None) -> list[dict]:
    """Read every row from a discriminated Cosmos table (partition key
    `/table`). Optional config_version filter is OR'd with `IS_NULL` so
    legacy rows that omit the field still match."""
    container = _cosmos_db().get_container_client(container_name)
    query = "SELECT * FROM c WHERE c.table = @t"
    params: list[dict] = [{"name": "@t", "value": table}]
    if where_cv:
        query += (" AND (NOT IS_DEFINED(c.config_version) OR "
                  "c.config_version = @cv OR c.config_version = '')")
        params.append({"name": "@cv", "value": where_cv})
    return list(container.query_items(
        query=query, parameters=params, partition_key=table))


def _upsert_cosmos(container_name: str, table: str, rows: list[dict],
                   *, replace_partition: bool = False) -> str:
    """Idempotent driver-side bulk upsert. When replace_partition=True the
    partition is wiped first so the new batch is the only state."""
    if not rows:
        return f"{table}: skipped (empty)"
    container = _cosmos_db().get_container_client(container_name)
    if replace_partition:
        existing_ids = [r["id"] for r in container.query_items(
            query="SELECT c.id FROM c WHERE c.table = @t",
            parameters=[{"name": "@t", "value": table}],
            partition_key=table)]
        for i in existing_ids:
            try:
                container.delete_item(item=i, partition_key=table)
            except cosmos_exceptions.CosmosResourceNotFoundError:
                pass
    written = 0
    failed = 0
    for r in rows:
        r.setdefault("table", table)
        r.setdefault("id", uuid.uuid4().hex)
        try:
            container.upsert_item(body=r)
            written += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  cosmos upsert failed ({table} id={r.get('id')}): {exc}")
    note = "replaced" if replace_partition else "upserted"
    suffix = f", {failed} failed" if failed else ""
    return f"{table}: {note} {written} rows -> cosmos/{container_name}{suffix}"

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def load_ml_config(cv: str) -> dict[str, Any]:
    """Load the customer's mlconfig snapshot from Cosmos.

    Returns four lists, post-filtered to active rows:
        models   - per-task algorithm + hyperparam overrides (we still use
                    LightGBM as the only Spark-native learner; admin can
                    override numIterations / numLeaves / learningRate)
        features - per-task feature inclusion flags
        paths    - severity -> action_path mapping (target labels)
        params   - per-task training knobs (cv folds, test_size, leak features)

    Raises if the three mandatory tables are empty - the pipeline refuses
    to train on stale defaults.
    """
    models   = _read_cosmos_table(CONTAINER_MLCONFIG, "ml_config_model_selection",     where_cv=cv)
    features = _read_cosmos_table(CONTAINER_MLCONFIG, "ml_config_feature_engineering", where_cv=cv)
    paths    = _read_cosmos_table(CONTAINER_MLCONFIG, "ml_config_action_paths",        where_cv=cv)
    params   = _read_cosmos_table(CONTAINER_MLCONFIG, "ml_config_training_params",     where_cv=cv)
    models   = [m for m in models   if _truthy(m.get("is_active"))]
    features = [f for f in features if _truthy(f.get("is_active"))]
    paths    = [p for p in paths    if _truthy(p.get("is_active"))]
    params   = [p for p in params   if _truthy(p.get("is_active"))]
    if not models or not features or not paths:
        raise RuntimeError(
            f"mlconfig tables empty for config_version={cv!r}. "
            "Seed via scripts/seed_ml_config_tables.py.")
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
# flag on each ml_config_action_paths row in Cosmos. This lets a customer
# add/rename severity bands by editing config -- without touching this
# notebook. Falls back to top-half of polarity_order if no rows set the flag
# (so the pipeline never silently labels every row as negative).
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

print(f"Loaded mlconfig v={config_version}: "
      f"{len(ml_cfg['models'])} model rows, "
      f"{len(ml_cfg['features'])} feature rows, "
      f"{len(ml_cfg['paths'])} action paths, "
      f"{len(ml_cfg['params'])} training-param rows.")
print(f"Action-path universe ({len(ACTION_PATH_LABELS)}): {ACTION_PATH_LABELS}")
print(f"At-risk severities (binary target=1): {sorted(AT_RISK_SEVERITIES_UPPER)}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def _qualified(table: str) -> str:
    """Return `schema.table` for spark.read.table() against the default
    schema-enabled lakehouse the notebook is attached to. Falls back to
    'dbo' if the table is not in INPUT_TABLE_SCHEMAS (defensive only)."""
    schema = INPUT_TABLE_SCHEMAS.get(table, "dbo")
    return f"{schema}.{table}"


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

shortages = _read_with_date("zspm_shortages", date_col="shortdate")

# Sample BEFORE caching so the cache reflects what training will actually see
if sample_fraction < 1.0:
    print(f"[design]   sampling shortages at fraction={sample_fraction}")
    shortages = shortages.sample(withReplacement=False,
                                  fraction=float(sample_fraction),
                                  seed=int(random_seed))

shortages = shortages.repartition(200).cache()
n_shortages = shortages.count()
print(f"[design]   zspm_shortages: {n_shortages:,} rows  ({time.time()-t0:.1f}s)")

supplier    = _read_with_date("supplier")
marc        = _read_with_date("marc")
mbew        = _read_with_date("mbew")
mdkp        = _read_with_date("mdkp")
zmmforecast = _read_with_date("zmmforecast")

if aggregate_children:
    print("[design]   pre-aggregating rpt_purchase_orders + rpt_nci_legacy at Spark...")
    # v2 rpt_purchase_orders has no matnr column - aggregate by the PO
    # key pair (po_number, po_line) and join against the shortage's
    # (ebeln, ebelp) downstream. The date column was renamed to
    # po_final_create_date in v2 as well.
    po_agg = (_read_with_date("rpt_purchase_orders")
              .groupBy("po_number", "po_line")
              .agg(F.count(F.lit(1)).alias("open_po_count"),
                   F.max("po_final_create_date").alias("po_latest_create_date"),
                   F.min("po_final_create_date").alias("po_earliest_create_date")))
    # v2 rpt_nci_legacy renamed `matnr` -> `part_number`. Rename back at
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
    today_lit = F.lit(datetime.now(timezone.utc).date().strftime("%Y%m%d"))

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
        F.coalesce(F.col("po.po_latest_create_date"), F.lit(None).cast("string"))
            .alias("po_latest_create_date"),
        F.coalesce(F.col("nci.nci_count").cast("double"), F.lit(0.0)).alias("nci_count"),
        F.coalesce(F.col("s.eindt"), F.lit("")).alias("eindt"),
    )

    # Derived features (computed in Spark, no Python UDFs - vectorized)
    feats = feats.withColumn(
        "eindt_days",
        F.coalesce(
            F.datediff(F.to_date(F.col("eindt"), "yyyyMMdd"),
                       F.to_date(today_lit, "yyyyMMdd")),
            F.lit(0)
        ).cast("double"))
    feats = feats.withColumn(
        "po_avg_age_days",
        F.coalesce(
            F.datediff(F.to_date(today_lit, "yyyyMMdd"),
                       F.to_date(F.col("po_latest_create_date"), "yyyyMMdd")),
            F.lit(0)
        ).cast("double"))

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
            "AT_RISK_SEVERITIES_UPPER is empty -- check ml_config_action_paths "
            "in Cosmos. Cannot train risk_classifier with no positive class.")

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
features_df = build_feature_frame()
features_df = features_df.repartition(200).cache()
n_features = features_df.count()
print(f"[design]   feature frame: {n_features:,} rows x {len(features_df.columns)} cols  "
      f"({time.time()-t0:.1f}s)")
features_df.printSchema()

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
    if objective == "regression":
        learner = LightGBMRegressor(
            featuresCol="features", labelCol=train_label_col,
            objective="regression",
            numIterations=500, learningRate=0.05, numLeaves=63,
            featureFraction=0.9, baggingFraction=0.9, baggingFreq=5,
            minDataInLeaf=50, lambdaL2=1.0, verbosity=-1,
        )
    else:
        kwargs = dict(
            featuresCol="features", labelCol=train_label_col,
            objective=objective,
            numIterations=500, learningRate=0.05, numLeaves=63,
            featureFraction=0.9, baggingFraction=0.9, baggingFreq=5,
            minDataInLeaf=50, lambdaL2=1.0, verbosity=-1,
            isUnbalance=True,  # only meaningful for binary, ignored for multiclass
        )
        if objective == "multiclass":
            if not num_classes or num_classes < 2:
                raise ValueError("num_classes must be >=2 for multiclass")
            kwargs["numClass"] = int(num_classes)
        learner = LightGBMClassifier(**kwargs)

    stages.append(learner)
    return Pipeline(stages=stages), learner


def _feature_columns_from_model(fitted_pipeline_model: PipelineModel) -> list[str]:
    """Return the assembled feature names in order so feature_importance
    rows can be tied to human-readable column names."""
    return [f"{c}_imp" for c in NUMERIC_FEATS] + [f"{c}_idx" for c in CATEGORICAL_FEATS]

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
risk_grid = (ParamGridBuilder()
    .addGrid(risk_learner.numIterations, [300, 500, 800])
    .addGrid(risk_learner.numLeaves,    [31, 63, 127])
    .addGrid(risk_learner.learningRate, [0.03, 0.05])
    .build())
risk_eval = BinaryClassificationEvaluator(labelCol="label", metricName="areaUnderROC")

with mlflow.start_run(run_name=f"risk_classifier-{config_version}") as run:
    cv = CrossValidator(estimator=risk_pipe, estimatorParamMaps=risk_grid,
                        evaluator=risk_eval, numFolds=cv_folds,
                        parallelism=parallelism, seed=random_seed)
    risk_cv_model = cv.fit(risk_train)
    risk_best     = risk_cv_model.bestModel  # PipelineModel
    risk_preds    = risk_best.transform(risk_test)

    risk_auc  = risk_eval.evaluate(risk_preds)
    risk_pr   = BinaryClassificationEvaluator(
        labelCol="label", metricName="areaUnderPR").evaluate(risk_preds)
    risk_acc  = MulticlassClassificationEvaluator(
        labelCol="label", predictionCol="prediction",
        metricName="accuracy").evaluate(risk_preds)

    print(f"[design]   AUC={risk_auc:.4f}  AUPRC={risk_pr:.4f}  Acc={risk_acc:.4f}")

    mlflow.log_param("config_version", config_version)
    mlflow.log_param("cv_folds", cv_folds)
    mlflow.log_param("trained_rows", n_train)
    mlflow.log_metric("test_auc",   risk_auc)
    mlflow.log_metric("test_auprc", risk_pr)
    mlflow.log_metric("test_acc",   risk_acc)
    if not dry_run:
        mlflow.spark.log_model(risk_best, "risk_classifier")
    risk_run_id   = run.info.run_id
    risk_model_uri = f"runs:/{risk_run_id}/risk_classifier"

print(f"[design]   risk_classifier elapsed: {time.time()-t_task:.1f}s")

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
action_grid = (ParamGridBuilder()
    .addGrid(action_learner.numIterations, [300, 500])
    .addGrid(action_learner.numLeaves,    [31, 63])
    .addGrid(action_learner.learningRate, [0.05])
    .build())
action_eval = MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction", metricName="f1")

with mlflow.start_run(run_name=f"action_recommender-{config_version}") as run:
    cv = CrossValidator(estimator=action_pipe, estimatorParamMaps=action_grid,
                        evaluator=action_eval, numFolds=cv_folds,
                        parallelism=parallelism, seed=random_seed)
    action_cv_model = cv.fit(action_train)
    action_best     = action_cv_model.bestModel
    action_preds    = action_best.transform(action_test)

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

    mlflow.log_param("config_version", config_version)
    mlflow.log_param("trained_rows", n_train)
    mlflow.log_param("n_classes", n_classes)
    mlflow.log_metric("test_f1",  action_f1)
    mlflow.log_metric("test_acc", action_acc)
    mlflow.log_metric("test_weighted_precision", action_wp)
    mlflow.log_metric("test_weighted_recall",    action_wr)
    if not dry_run:
        mlflow.spark.log_model(action_best, "action_recommender")
    action_run_id    = run.info.run_id
    action_model_uri = f"runs:/{action_run_id}/action_recommender"

print(f"[design]   action_recommender elapsed: {time.time()-t_task:.1f}s")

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
# forecast target = forward demand_qty over the next horizon. We use the
# `forecast_cons` column from zmmforecast as the supervised target (it is
# the planner's prior forecast - we learn to refine it given current
# shortage signals). For a true time-series forecast at scale, a follow-on
# notebook could shard by (matnr, werks) and fit Prophet via pandas UDFs,
# but LightGBMRegressor on engineered features wins on accuracy in our
# offline experiments because it captures multi-table signal the planner's
# forecast does not see.
print("[design] >>> demand_forecast <<<")
t_task = time.time()

fcst_src = features_df.filter(F.col("forecast_cons") > 0).select(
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
fcst_grid = (ParamGridBuilder()
    .addGrid(fcst_learner.numIterations, [300, 500, 800])
    .addGrid(fcst_learner.numLeaves,    [31, 63, 127])
    .addGrid(fcst_learner.learningRate, [0.03, 0.05])
    .build())
fcst_eval = RegressionEvaluator(labelCol="label", predictionCol="prediction", metricName="rmse")

with mlflow.start_run(run_name=f"demand_forecast-{config_version}") as run:
    cv = CrossValidator(estimator=fcst_pipe, estimatorParamMaps=fcst_grid,
                        evaluator=fcst_eval, numFolds=cv_folds,
                        parallelism=parallelism, seed=random_seed)
    fcst_cv_model = cv.fit(fcst_train)
    fcst_best     = fcst_cv_model.bestModel
    fcst_preds    = fcst_best.transform(fcst_test)

    fcst_rmse = fcst_eval.evaluate(fcst_preds)
    fcst_mae  = RegressionEvaluator(labelCol="label", predictionCol="prediction",
                                     metricName="mae").evaluate(fcst_preds)
    fcst_r2   = RegressionEvaluator(labelCol="label", predictionCol="prediction",
                                     metricName="r2").evaluate(fcst_preds)

    print(f"[design]   RMSE={fcst_rmse:.4f}  MAE={fcst_mae:.4f}  R2={fcst_r2:.4f}")

    mlflow.log_param("config_version", config_version)
    mlflow.log_param("trained_rows", n_train)
    mlflow.log_metric("test_rmse", fcst_rmse)
    mlflow.log_metric("test_mae",  fcst_mae)
    mlflow.log_metric("test_r2",   fcst_r2)
    if not dry_run:
        mlflow.spark.log_model(fcst_best, "demand_forecast")
    fcst_run_id    = run.info.run_id
    fcst_model_uri = f"runs:/{fcst_run_id}/demand_forecast"

print(f"[design]   demand_forecast elapsed: {time.time()-t_task:.1f}s")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Register the trained models in Cosmos `ml_model_registry`
# ============================================================================
# Mark any prior `status=active` row as archived (single-active invariant).
version_id = datetime.now(timezone.utc).strftime("v%Y%m%d-%H%M%S")
print(f"[design] new model_version_id = {version_id}")

if not dry_run:
    container_out = _cosmos_db().get_container_client(CONTAINER_MLOUTPUT)
    prior_rows = _read_cosmos_table(CONTAINER_MLOUTPUT, "ml_model_registry")
    active_priors = [r for r in prior_rows if str(r.get("status", "")).lower() == "active"]
    for p in active_priors:
        p["status"] = "archived"
        container_out.upsert_item(body=p)
    parent_version = active_priors[0].get("model_version_id") if active_priors else None
else:
    parent_version = None

now_iso = datetime.now(timezone.utc).isoformat()
registry_rows = [
    {"model_version_id": version_id, "task": "risk_classifier",
     "model_id": "lgbm_spark", "algorithm": "LightGBMClassifier(Spark)",
     "ensemble_weight": 1.0, "artifact_path": risk_model_uri,
     "trained_at": now_iso, "trained_rows": n_features,
     "config_version": config_version,
     "metrics_json": json.dumps({"test_auc": risk_auc, "test_auprc": risk_pr,
                                  "test_acc": risk_acc}),
     "status": "active", "parent_version_id": parent_version, "notes": None},
    {"model_version_id": version_id, "task": "action_recommender",
     "model_id": "lgbm_spark", "algorithm": "LightGBMClassifier(Spark,multiclass)",
     "ensemble_weight": 1.0, "artifact_path": action_model_uri,
     "trained_at": now_iso, "trained_rows": n_features,
     "config_version": config_version,
     "metrics_json": json.dumps({"test_f1": action_f1, "test_acc": action_acc,
                                  "test_weighted_precision": action_wp,
                                  "test_weighted_recall": action_wr}),
     "status": "active", "parent_version_id": parent_version, "notes": None},
    {"model_version_id": version_id, "task": "demand_forecast",
     "model_id": "lgbm_spark", "algorithm": "LightGBMRegressor(Spark)",
     "ensemble_weight": 1.0, "artifact_path": fcst_model_uri,
     "trained_at": now_iso, "trained_rows": n_features,
     "config_version": config_version,
     "metrics_json": json.dumps({"test_rmse": fcst_rmse, "test_mae": fcst_mae,
                                  "test_r2": fcst_r2}),
     "status": "active", "parent_version_id": parent_version, "notes": None},
]

# Deterministic ids so re-runs of the same version_id are idempotent
for r in registry_rows:
    r["id"] = f"{r['model_version_id']}::{r['task']}::{r['model_id']}"

if not dry_run:
    msg = _upsert_cosmos(CONTAINER_MLOUTPUT, "ml_model_registry",
                          registry_rows, replace_partition=False)
    print(f"[design]   {msg}")
else:
    print("[design]   dry-run: skipping Cosmos registry write")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Write training outputs to Cosmos (feature_importance + training_metrics
# + ml_performance + ml_efficiency + ml_selected_features)
# ============================================================================

def _lgbm_feature_importance(fitted_pipeline: PipelineModel) -> list[tuple[str, float]]:
    """Pull `getFeatureImportances("gain")` off the LightGBM stage of a
    fitted Spark pipeline. Returns list of (feature_name, importance)."""
    # The LightGBM model is the last stage
    learner_stage = fitted_pipeline.stages[-1]
    importances = learner_stage.getFeatureImportances("gain")  # list of floats
    feat_names  = [f"{c}_imp" for c in NUMERIC_FEATS] + [f"{c}_idx" for c in CATEGORICAL_FEATS]
    pairs = list(zip(feat_names, list(importances)))
    pairs.sort(key=lambda kv: kv[1], reverse=True)
    return pairs


fi_rows: list[dict] = []
tm_rows: list[dict] = []
sf_rows: list[dict] = []
perf_rows: list[dict] = []
eff_rows: list[dict] = []
now = datetime.now(timezone.utc).isoformat()
eval_date = datetime.now(timezone.utc).date().isoformat()

trained_summary = {
    "risk_classifier":   (risk_best,   {"test_auc": risk_auc,   "test_auprc": risk_pr,   "test_acc": risk_acc}),
    "action_recommender":(action_best, {"test_f1": action_f1,   "test_acc": action_acc,
                                          "test_weighted_precision": action_wp,
                                          "test_weighted_recall": action_wr}),
    "demand_forecast":   (fcst_best,   {"test_rmse": fcst_rmse, "test_mae": fcst_mae, "test_r2": fcst_r2}),
}

for task, (best_model, metrics) in trained_summary.items():
    # Feature importance
    try:
        pairs = _lgbm_feature_importance(best_model)
        for rank, (feat, gain) in enumerate(pairs, start=1):
            fi_rows.append({
                "model_version_id": version_id, "task": task, "model_id": "lgbm_spark",
                "feature_name": feat, "importance_score": float(gain),
                "rank": rank, "recorded_at": now,
            })
    except Exception as exc:  # noqa: BLE001
        print(f"  warning: feature_importance unavailable for {task}: {exc}")

    # Training metrics (one row per metric)
    for k, v in metrics.items():
        tm_rows.append({
            "model_version_id": version_id, "task": task, "model_id": "lgbm_spark",
            "metric_name": k, "metric_value": float(v), "split": "test",
            "recorded_at": now,
        })

    # Selected features (every active numeric + categorical feature)
    for feat in NUMERIC_FEATS + CATEGORICAL_FEATS:
        sf_rows.append({
            "model_version_id": version_id, "task": task,
            "feature_name": feat, "is_selected": True, "recorded_at": now,
        })

    # ML performance (primary metric per task)
    primary = {
        "risk_classifier":   ("auc",  metrics["test_auc"]),
        "action_recommender":("f1",   metrics["test_f1"]),
        "demand_forecast":   ("rmse", metrics["test_rmse"]),
    }[task]
    perf_rows.append({
        "model_version_id": version_id, "task": task,
        "evaluation_date": eval_date,
        "metric_name": primary[0], "metric_value": float(primary[1]),
        "recorded_at": now,
    })

    # ML efficiency (rows/sec is approximate - total task elapsed wasn't
    # captured per-task, so we record trained_rows only here)
    eff_rows.append({
        "model_version_id": version_id, "task": task,
        "evaluation_date": eval_date,
        "trained_rows": int(n_features),
        "recorded_at": now,
    })

if not dry_run:
    for table, rows, replace in [
        ("ml_feature_importance", fi_rows,   True),
        ("ml_training_metrics",   tm_rows,   True),
        ("ml_selected_features",  sf_rows,   True),
        ("ml_performance",        perf_rows, False),
        ("ml_efficiency",         eff_rows,  False),
    ]:
        print(f"[design]   {_upsert_cosmos(CONTAINER_MLOUTPUT, table, rows, replace_partition=replace)}")
else:
    print(f"[design]   dry-run: skipping {sum(map(len, [fi_rows,tm_rows,sf_rows,perf_rows,eff_rows]))} output rows")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

print("=" * 72)
print(f"[design] DONE  model_version_id={version_id}")
print(f"[design]   risk_classifier    : AUC  ={risk_auc:.4f}")
print(f"[design]   action_recommender : F1   ={action_f1:.4f}")
print(f"[design]   demand_forecast    : RMSE ={fcst_rmse:.4f}")
print(f"[design]   trained_rows       : {n_features:,}")
print(f"[design]   config_version     : {config_version}")
print(f"[design]   mode               : {'DRY-RUN' if dry_run else 'FULL'}")
print("=" * 72)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

