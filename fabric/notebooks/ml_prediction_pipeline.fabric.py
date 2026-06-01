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

# # ML Prediction Pipeline - Distributed Scoring at Scale
#
# Scores all three production tasks against today's open shortages using the latest `status=active` model_version_id from the Cosmos `ml_model_registry`.
#
#   - `risk_classifier`    - returns `risk_score` (P(at_risk=1))
#   - `action_recommender` - returns `recommended_path` + confidence + impact USD
#   - `demand_forecast`    - returns `forecast_demand` per shortage
#
# **Write strategy** (single source of truth = Delta, hot store = Cosmos):
#   - **Full predictions** -> Lakehouse Delta `ml.pred_*` (every row, overwrite)
#   - **Top-N rollup**     -> Cosmos `mloutput` (only the riskiest `top_n_for_cosmos` rows; sub-100ms UI reads)
#
# **Runtime**: ~1-3 min on a small Spark pool for a 30-day window of open shortages. Tied to scoring window, not to total dataset size.
#
# **Schedule**: hourly (or every 15 min during business hours) via Fabric Data Factory pipeline.
#
# **This notebook has NO external `.py` dependencies.** All code is inline so a Fabric data engineer can read top-to-bottom.

# CELL ********************

# --- Parameters (Fabric notebook parameter cell; override via run-time params) ---
config_version       = "v1"
date_from            = None            # YYYYMMDD - scoring window start; None = today - scoring_window_days
date_to              = None            # YYYYMMDD - scoring window end;  None = today
scoring_window_days  = 30              # used only when date_from is None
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
target_schema_output = "ml"            # pred_* tables written under lakehouse.ml.*
mlflow_experiment    = "/Shared/fabric-iq-design"
top_n_for_cosmos     = 5000            # only the riskiest N rows go to Cosmos hot store
dry_run              = False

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

print(f"Loaded mlconfig v={config_version}: "
      f"{len(ml_cfg['models'])} model rows, "
      f"{len(ml_cfg['features'])} feature rows, "
      f"{len(ml_cfg['paths'])} action paths, "
      f"{len(ml_cfg['params'])} training-param rows.")
print(f"Action-path universe ({len(ACTION_PATH_LABELS)}): {ACTION_PATH_LABELS}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Resolve the latest active model_version_id from Cosmos ml_model_registry
# and load each of the 3 Spark MLflow models.
# ============================================================================
print(f"[predict] resolving active models for config_version={config_version!r}...")

registry_rows = _read_cosmos_table(CONTAINER_MLOUTPUT, "ml_model_registry")
active_rows = [r for r in registry_rows
                if str(r.get("status", "")).lower() == "active"
                and str(r.get("config_version", "")) == config_version]
if not active_rows:
    raise RuntimeError(
        f"No active model rows in Cosmos ml_model_registry for "
        f"config_version={config_version!r}. Run ml_design_pipeline.fabric.py first.")

# All 3 task rows should share the same model_version_id (a design run
# writes them atomically). Pick the most recent if there's drift.
active_rows.sort(key=lambda r: r.get("trained_at", ""), reverse=True)
version_id = active_rows[0]["model_version_id"]
print(f"[predict] active model_version_id = {version_id}")

by_task = {r["task"]: r for r in active_rows if r["model_version_id"] == version_id}
required_tasks = ("risk_classifier", "action_recommender", "demand_forecast")
missing = [t for t in required_tasks if t not in by_task]
if missing:
    raise RuntimeError(f"Active version {version_id!r} missing tasks: {missing}")

print("[predict] loading models from MLflow...")
risk_model:   PipelineModel = mlflow.spark.load_model(by_task["risk_classifier"]["artifact_path"])
action_model: PipelineModel = mlflow.spark.load_model(by_task["action_recommender"]["artifact_path"])
fcst_model:   PipelineModel = mlflow.spark.load_model(by_task["demand_forecast"]["artifact_path"])
print(f"[predict]   risk_classifier    : {by_task['risk_classifier']['artifact_path']}")
print(f"[predict]   action_recommender : {by_task['action_recommender']['artifact_path']}")
print(f"[predict]   demand_forecast    : {by_task['demand_forecast']['artifact_path']}")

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
if date_from is None:
    date_from_eff = (datetime.now(timezone.utc).date()
                      - timedelta(days=int(scoring_window_days))).strftime("%Y%m%d")
else:
    date_from_eff = str(date_from)
date_to_eff = str(date_to) if date_to else datetime.now(timezone.utc).date().strftime("%Y%m%d")
print(f"[predict] scoring window: shortdate >= {date_from_eff}  AND  shortdate <= {date_to_eff}")


def _qualified(table: str) -> str:
    schema = INPUT_TABLE_SCHEMAS.get(table, "dbo")
    return f"{schema}.{table}"


def _read_with_date(table: str, *, date_col: str | None = None,
                     date_from_v: str | None = None,
                     date_to_v: str | None = None) -> DataFrame:
    df = spark.read.table(_qualified(table))
    if date_col and date_col in df.columns:
        if date_from_v:
            df = df.filter(F.col(date_col) >= F.lit(date_from_v))
        if date_to_v:
            df = df.filter(F.col(date_col) <= F.lit(date_to_v))
    return df


print("[predict] loading source tables...")
t0 = time.time()

# Score only OPEN shortages within the window
shortages = (_read_with_date("zspm_shortages", date_col="shortdate",
                              date_from_v=date_from_eff, date_to_v=date_to_eff)
             .filter((F.col("zdone_cd").isNull()) | (F.col("zdone_cd") == "")))
shortages = shortages.repartition(200).cache()
n_shortages = shortages.count()
print(f"[predict]   open shortages in window: {n_shortages:,}")

if n_shortages == 0:
    print("[predict] no open shortages in window - nothing to score. Exiting cleanly.")
    # Skip downstream cells gracefully by setting a flag
    skip_scoring = True
else:
    skip_scoring = False

supplier    = _read_with_date("supplier")
marc        = _read_with_date("marc")
mbew        = _read_with_date("mbew")
zmmforecast = _read_with_date("zmmforecast")

# v2 rpt_purchase_orders has no matnr - aggregate by (po_number, po_line)
# so the join on the shortage's (ebeln, ebelp) keys works. Date column was
# renamed to po_final_create_date in v2.
po_agg = (_read_with_date("rpt_purchase_orders").groupBy("po_number", "po_line").agg(
    F.count(F.lit(1)).alias("open_po_count"),
    F.max("po_final_create_date").alias("po_latest_create_date"),
    F.min("po_final_create_date").alias("po_earliest_create_date")))
# v2 rpt_nci_legacy renamed `matnr` -> `part_number`; rename back at agg
# time so the downstream join key matches.
nci_agg = (_read_with_date("rpt_nci_legacy").groupBy(F.col("part_number").alias("matnr"))
            .agg(F.count(F.lit(1)).alias("nci_count")))

supplier_b = F.broadcast(supplier)
mbew_b     = F.broadcast(mbew)
zmm_b      = F.broadcast(zmmforecast)
po_b       = F.broadcast(po_agg)
nci_b      = F.broadcast(nci_agg)

print(f"[predict]   source-load elapsed: {time.time()-t0:.1f}s")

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
    return feats


if not skip_scoring:
    print("[predict] building feature frame...")
    t0 = time.time()
    features_df = build_feature_frame()
    features_df = features_df.repartition(200).cache()
    n_features = features_df.count()
    print(f"[predict]   feature frame: {n_features:,} rows  ({time.time()-t0:.1f}s)")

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
    # Extract P(at_risk=1) from the probability vector (class 1 is the second
    # element).  Spark vectors are pyspark.ml.linalg.DenseVector; use UDF-less
    # approach via element_at on the cast array.
    from pyspark.ml.functions import vector_to_array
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
    # The label StringIndexer is stage with outputCol == "label".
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

    # Combined view used for the Cosmos hot rollup
    combined = (risk_scored
                .join(action_scored, "shortage_id", "left")
                .join(fcst_scored.select("shortage_id", "forecast_demand"),
                      "shortage_id", "left")
                .withColumn("model_version_id", F.lit(version_id))
                .withColumn("scored_at", F.lit(datetime.now(timezone.utc).isoformat())))

    combined = combined.cache()
    n_scored = combined.count()
    print(f"[predict]   scored {n_scored:,} rows in {time.time()-t0:.1f}s")

# ============================================================================
# Write full predictions to Delta tables (system of record - all rows)
# ============================================================================
if not skip_scoring and not dry_run:
    print("[predict] writing full prediction tables to Lakehouse Delta...")
    t0 = time.time()

    # pred_shortage_risk
    (combined.select(
        "shortage_id", "matnr", "werks", "lifnr", "supplier_name", "description",
        "ztype_raw", "shrt_qty", "gap_qty", "demand_qty", "lead_time_days",
        "eindt", "eindt_days",
        "predicted_is_at_risk", "risk_score",
        "model_version_id", "scored_at",
    ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
       .saveAsTable(f"{target_schema_output}.pred_shortage_risk"))

    # pred_action_recommendation
    (combined.select(
        "shortage_id", "matnr", "werks", "supplier_name", "description",
        "recommended_path", "action_confidence", "impact_usd",
        "model_version_id", "scored_at",
    ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
       .saveAsTable(f"{target_schema_output}.pred_action_recommendation"))

    # pred_demand_forecast
    (combined.select(
        "shortage_id", "matnr", "werks", "forecast_demand",
        "model_version_id", "scored_at",
    ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
       .saveAsTable(f"{target_schema_output}.pred_demand_forecast"))

    # pred_shortage_insights (joined narrative view used by the dashboard)
    (combined.select(
        "shortage_id", "matnr", "werks", "lifnr", "supplier_name", "description",
        "ztype_raw", "shrt_qty", "gap_qty", "eindt", "eindt_days",
        "risk_score", "predicted_is_at_risk",
        "recommended_path", "action_confidence", "impact_usd",
        "forecast_demand",
        "model_version_id", "scored_at",
    ).write.format("delta").mode("overwrite").option("overwriteSchema", "true")
       .saveAsTable(f"{target_schema_output}.pred_shortage_insights"))

    print(f"[predict]   delta writes elapsed: {time.time()-t0:.1f}s")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# ============================================================================
# Write the top-N at-risk rollup to Cosmos for low-latency UI reads
# ============================================================================
# At 30M+ shortage scale, dual-writing every prediction row to Cosmos is
# wasteful in RUs and slow in the UI. Instead we keep Delta as the system of
# record (drill-throughs query SQL endpoint) and only push the N riskiest
# rows to Cosmos so the dashboards' "top at risk" widgets are sub-100ms.
if not skip_scoring and not dry_run:
    print(f"[predict] writing top-{top_n_for_cosmos} at-risk rollup to Cosmos...")
    t0 = time.time()

    top_n = (combined
             .orderBy(F.desc_nulls_last("risk_score"),
                      F.desc_nulls_last("impact_usd"),
                      F.asc_nulls_last("eindt_days"))
             .limit(int(top_n_for_cosmos))
             .toPandas())
    print(f"[predict]   collected {len(top_n)} rows to driver in {time.time()-t0:.1f}s")

    def _row_to_doc(table: str, row: dict) -> dict:
        """Convert a Spark-collected pandas row to a Cosmos doc. NaN -> None."""
        out: dict[str, Any] = {}
        for k, v in row.items():
            try:
                import math
                if v is None or (isinstance(v, float) and math.isnan(v)):
                    out[k] = None
                elif hasattr(v, "isoformat"):
                    out[k] = v.isoformat()
                else:
                    out[k] = v
            except Exception:  # noqa: BLE001
                out[k] = str(v) if v is not None else None
        out["table"] = table
        return out

    # pred_shortage_risk top rollup
    risk_docs = []
    for _, r in top_n.iterrows():
        doc = _row_to_doc("pred_shortage_risk", {
            "shortage_id": r.get("shortage_id"), "matnr": r.get("matnr"),
            "werks": r.get("werks"), "lifnr": r.get("lifnr"),
            "supplier_name": r.get("supplier_name"),
            "description": r.get("description"),
            "ztype": r.get("ztype_raw"),
            "shrt_qty": r.get("shrt_qty"), "gap_qty": r.get("gap_qty"),
            "demand_qty": r.get("demand_qty"),
            "lead_time_days": r.get("lead_time_days"),
            "eindt": r.get("eindt"), "eindt_days": r.get("eindt_days"),
            "risk_score": r.get("risk_score"),
            "predicted_is_at_risk": r.get("predicted_is_at_risk"),
            "model_version_id": version_id,
            "scored_at": r.get("scored_at"),
        })
        doc["id"] = f"pred_shortage_risk::{r.get('shortage_id')}"
        risk_docs.append(doc)

    action_docs = []
    for _, r in top_n.iterrows():
        doc = _row_to_doc("pred_action_recommendation", {
            "shortage_id": r.get("shortage_id"), "matnr": r.get("matnr"),
            "werks": r.get("werks"), "supplier_name": r.get("supplier_name"),
            "description": r.get("description"),
            "recommended_path": r.get("recommended_path"),
            "action_confidence": r.get("action_confidence"),
            "impact_usd": r.get("impact_usd"),
            "model_version_id": version_id,
            "scored_at": r.get("scored_at"),
        })
        doc["id"] = f"pred_action_recommendation::{r.get('shortage_id')}"
        action_docs.append(doc)

    insights_docs = []
    for _, r in top_n.iterrows():
        doc = _row_to_doc("pred_shortage_insights", {
            "shortage_id": r.get("shortage_id"), "matnr": r.get("matnr"),
            "werks": r.get("werks"), "lifnr": r.get("lifnr"),
            "supplier_name": r.get("supplier_name"),
            "description": r.get("description"),
            "ztype": r.get("ztype_raw"),
            "shrt_qty": r.get("shrt_qty"), "gap_qty": r.get("gap_qty"),
            "eindt": r.get("eindt"), "eindt_days": r.get("eindt_days"),
            "risk_score": r.get("risk_score"),
            "predicted_is_at_risk": r.get("predicted_is_at_risk"),
            "recommended_path": r.get("recommended_path"),
            "action_confidence": r.get("action_confidence"),
            "impact_usd": r.get("impact_usd"),
            "forecast_demand": r.get("forecast_demand"),
            "model_version_id": version_id,
            "scored_at": r.get("scored_at"),
        })
        doc["id"] = f"pred_shortage_insights::{r.get('shortage_id')}"
        insights_docs.append(doc)

    forecast_docs = []
    for _, r in top_n.iterrows():
        doc = _row_to_doc("pred_demand_forecast", {
            "matnr": r.get("matnr"), "werks": r.get("werks"),
            "forecast_demand": r.get("forecast_demand"),
            "model_version_id": version_id,
            "scored_at": r.get("scored_at"),
        })
        doc["id"] = (f"pred_demand_forecast::{r.get('matnr')}::"
                     f"{r.get('werks')}::{version_id}")
        forecast_docs.append(doc)

    for table, docs in [
        ("pred_shortage_risk",         risk_docs),
        ("pred_action_recommendation", action_docs),
        ("pred_shortage_insights",     insights_docs),
        ("pred_demand_forecast",       forecast_docs),
    ]:
        print(f"[predict]   {_upsert_cosmos(CONTAINER_MLOUTPUT, table, docs, replace_partition=True)}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

print("=" * 72)
if skip_scoring:
    print("[predict] DONE  (no open shortages in window - nothing to score)")
else:
    print(f"[predict] DONE  model_version_id={version_id}")
    print(f"[predict]   scored_rows        : {n_scored:,}")
    print(f"[predict]   delta_tables       : {target_schema_output}.pred_*")
    print(f"[predict]   cosmos_rollup      : top {top_n_for_cosmos} -> mloutput")
    print(f"[predict]   scoring_window     : {date_from_eff} .. {date_to_eff}")
    print(f"[predict]   mode               : {'DRY-RUN' if dry_run else 'FULL'}")
print("=" * 72)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

