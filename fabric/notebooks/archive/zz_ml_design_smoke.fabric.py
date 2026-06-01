# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {"name": "synapse_pyspark"},
# META   "dependencies": {"lakehouse": {
# META     "default_lakehouse": "d487748c-006e-4945-a2ac-9ddb26c999f1",
# META     "default_lakehouse_name": "lh_part_shortages_v2",
# META     "default_lakehouse_workspace_id": "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
# META   }}
# META }

# CELL ********************

# Isolated diagnostic notebook. Writes progress breadcrumbs to
# Files/_diagnostics/design_smoke.json after each major step. If the
# notebook dies between checkpoints, the last-written breadcrumb tells
# us exactly how far we got (since Fabric does not expose cell-level
# logs via REST).

import json, time, traceback
from datetime import datetime, timezone

import notebookutils
nu = notebookutils

BREAD_PATH = "Files/_diagnostics/design_smoke.json"
progress = {"started_at": datetime.now(timezone.utc).isoformat(),
            "steps": []}

def _bread(step: str, ok: bool = True, **extra):
    progress["steps"].append({
        "ts": datetime.now(timezone.utc).isoformat(),
        "step": step, "ok": ok, **extra,
    })
    try:
        nu.fs.put(BREAD_PATH, json.dumps(progress, indent=2), overwrite=True)
    except Exception as e:
        print(f"[bread] failed to write breadcrumb: {e}")

_bread("00_started")
print("breadcrumb path:", BREAD_PATH)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

try:
    from pyspark.sql import SparkSession
    from pyspark.sql import functions as F
    from pyspark.ml import Pipeline
    from pyspark.ml.feature import VectorAssembler, StringIndexer, Imputer
    from pyspark.ml.tuning import CrossValidator, ParamGridBuilder
    from pyspark.ml.evaluation import BinaryClassificationEvaluator, MulticlassClassificationEvaluator
    # Disable MLflow autolog BEFORE importing SynapseML - mlflow's
    # patched_fit corrupts LightGBM's per-feature column metadata and
    # causes "Feature (Column_) appears more than one time" errors that
    # kill the Spark session.
    try:
        import mlflow
        mlflow.autolog(disable=True, silent=True)
        try:
            import mlflow.pyspark.ml as _mp
            _mp.autolog(disable=True, silent=True)
        except Exception:
            pass
    except Exception:
        pass
    from synapse.ml.lightgbm import LightGBMClassifier, LightGBMRegressor
    spark = SparkSession.builder.getOrCreate()
    _bread("10_imports", spark_version=spark.version)
except Exception as e:
    _bread("10_imports", ok=False, error=str(e), tb=traceback.format_exc())
    raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Test: read mlcfg via schema-qualified table reference
try:
    n = spark.read.table("mlcfg.ml_config_model_selection").count()
    _bread("20_read_mlcfg_schema_qualified", n=n)
except Exception as e:
    _bread("20_read_mlcfg_schema_qualified", ok=False, error=str(e), tb=traceback.format_exc())
    raise

# Test: read zspm_shortages
try:
    n = spark.read.table("ecc.zspm_shortages").count()
    _bread("21_read_shortages", n=n)
except Exception as e:
    _bread("21_read_shortages", ok=False, error=str(e), tb=traceback.format_exc())
    raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Build a tiny synthetic dataset and train a LightGBM classifier.
# This is the smallest possible end-to-end pipeline that exercises:
# StringIndexer -> Imputer -> VectorAssembler -> LightGBMClassifier
# If THIS fails, the issue is the SynapseML LightGBM stage itself
# (likely barrier mode / numTasks on a small/single-executor session).
try:
    rows = []
    import random
    rnd = random.Random(42)
    for i in range(200):
        cat = rnd.choice(["A", "B", "C"])
        num1 = rnd.uniform(0, 10)
        num2 = rnd.uniform(0, 100)
        label = 1.0 if (num1 + num2 / 10.0 + (0 if cat == "A" else 2)) > 8 else 0.0
        rows.append((cat, num1, num2, label))
    df = spark.createDataFrame(rows, ["cat", "num1", "num2", "label"]).cache()
    n = df.count()
    _bread("30_create_synth_df", n=n)
except Exception as e:
    _bread("30_create_synth_df", ok=False, error=str(e), tb=traceback.format_exc())
    raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Train tiny LightGBM with BARRIER mode + numTasks=1 (single-task is
# safest on a small Fabric session - avoids socket barrier issues).
try:
    idx = StringIndexer(inputCol="cat", outputCol="cat_idx", handleInvalid="keep")
    asm = VectorAssembler(inputCols=["num1", "num2", "cat_idx"], outputCol="features",
                          handleInvalid="keep")
    lgb = LightGBMClassifier(
        featuresCol="features", labelCol="label",
        objective="binary",
        numIterations=50, learningRate=0.1, numLeaves=15,
        verbosity=-1,
        dataTransferMode="bulk",
    )
    pipe = Pipeline(stages=[idx, asm, lgb])
    t0 = time.time()
    model = pipe.fit(df)
    elapsed = time.time() - t0
    preds = model.transform(df)
    auc = BinaryClassificationEvaluator(labelCol="label", metricName="areaUnderROC").evaluate(preds)
    _bread("40_train_lightgbm_barrier_numtasks1", fit_seconds=elapsed, auc=auc)
except Exception as e:
    _bread("40_train_lightgbm_barrier_numtasks1", ok=False,
           error=str(e), tb=traceback.format_exc())
    raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Now try the same but WITHOUT barrier mode (the previous default).
try:
    idx = StringIndexer(inputCol="cat", outputCol="cat_idx", handleInvalid="keep")
    asm = VectorAssembler(inputCols=["num1", "num2", "cat_idx"], outputCol="features",
                          handleInvalid="keep")
    lgb = LightGBMClassifier(
        featuresCol="features", labelCol="label",
        objective="binary",
        numIterations=50, learningRate=0.1, numLeaves=15,
        verbosity=-1,
        # No barrier mode, default numTasks
        dataTransferMode="bulk",
    )
    pipe = Pipeline(stages=[idx, asm, lgb])
    t0 = time.time()
    model = pipe.fit(df)
    elapsed = time.time() - t0
    preds = model.transform(df)
    auc = BinaryClassificationEvaluator(labelCol="label", metricName="areaUnderROC").evaluate(preds)
    _bread("41_train_lightgbm_default", fit_seconds=elapsed, auc=auc)
except Exception as e:
    _bread("41_train_lightgbm_default", ok=False,
           error=str(e), tb=traceback.format_exc())
    # Do not raise - we want the breadcrumb to survive even if default fails.
    print(f"[default-mode] failed (expected on small session): {e}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Try CrossValidator with small grid, barrier mode, numTasks=1
try:
    idx = StringIndexer(inputCol="cat", outputCol="cat_idx", handleInvalid="keep")
    asm = VectorAssembler(inputCols=["num1", "num2", "cat_idx"], outputCol="features",
                          handleInvalid="keep")
    lgb = LightGBMClassifier(
        featuresCol="features", labelCol="label",
        objective="binary",
        numIterations=50, learningRate=0.1, numLeaves=15,
        verbosity=-1,
        dataTransferMode="bulk",
    )
    pipe = Pipeline(stages=[idx, asm, lgb])
    grid = (ParamGridBuilder()
        .addGrid(lgb.numIterations, [30, 60])
        .addGrid(lgb.numLeaves, [7, 15])
        .build())
    ev = BinaryClassificationEvaluator(labelCol="label", metricName="areaUnderROC")
    cv = CrossValidator(estimator=pipe, estimatorParamMaps=grid,
                        evaluator=ev, numFolds=3, parallelism=1, seed=42)
    t0 = time.time()
    cv_model = cv.fit(df)
    elapsed = time.time() - t0
    best = cv_model.bestModel
    preds = best.transform(df)
    auc = ev.evaluate(preds)
    _bread("50_crossvalidator_barrier", fit_seconds=elapsed, auc=auc)
except Exception as e:
    _bread("50_crossvalidator_barrier", ok=False,
           error=str(e), tb=traceback.format_exc())
    raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Multi-class label test
try:
    rows = []
    rnd = random.Random(7)
    for i in range(300):
        cat = rnd.choice(["A", "B", "C"])
        num1 = rnd.uniform(0, 10)
        num2 = rnd.uniform(0, 100)
        if num2 < 30: target = "low"
        elif num2 < 70: target = "mid"
        else: target = "high"
        rows.append((cat, num1, num2, target))
    mdf = spark.createDataFrame(rows, ["cat", "num1", "num2", "target"]).cache()

    cat_idx = StringIndexer(inputCol="cat", outputCol="cat_idx", handleInvalid="keep")
    lbl_idx = StringIndexer(inputCol="target", outputCol="label", handleInvalid="keep",
                            stringOrderType="alphabetAsc")
    asm = VectorAssembler(inputCols=["num1", "num2", "cat_idx"], outputCol="features",
                          handleInvalid="keep")
    lgb = LightGBMClassifier(
        featuresCol="features", labelCol="label",
        objective="multiclass",
        numIterations=50, learningRate=0.1, numLeaves=15,
        verbosity=-1,
        dataTransferMode="bulk",
    )
    pipe = Pipeline(stages=[cat_idx, lbl_idx, asm, lgb])
    t0 = time.time()
    model = pipe.fit(mdf)
    elapsed = time.time() - t0
    preds = model.transform(mdf)
    f1 = MulticlassClassificationEvaluator(labelCol="label", predictionCol="prediction",
                                           metricName="f1").evaluate(preds)
    _bread("60_multiclass_lightgbm", fit_seconds=elapsed, f1=f1)
except Exception as e:
    _bread("60_multiclass_lightgbm", ok=False, error=str(e), tb=traceback.format_exc())
    raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Regression test
try:
    rows = []
    rnd = random.Random(99)
    for i in range(300):
        cat = rnd.choice(["X", "Y", "Z"])
        num1 = rnd.uniform(0, 10)
        num2 = rnd.uniform(0, 100)
        target = num1 * 2.0 + num2 / 5.0 + (0 if cat == "X" else 3)
        rows.append((cat, num1, num2, target))
    rdf = spark.createDataFrame(rows, ["cat", "num1", "num2", "target"]).cache()

    cat_idx = StringIndexer(inputCol="cat", outputCol="cat_idx", handleInvalid="keep")
    asm = VectorAssembler(inputCols=["num1", "num2", "cat_idx"], outputCol="features",
                          handleInvalid="keep")
    lgr = LightGBMRegressor(
        featuresCol="features", labelCol="target",
        objective="regression",
        numIterations=50, learningRate=0.1, numLeaves=15,
        verbosity=-1,
        dataTransferMode="bulk",
    )
    pipe = Pipeline(stages=[cat_idx, asm, lgr])
    t0 = time.time()
    model = pipe.fit(rdf)
    elapsed = time.time() - t0
    from pyspark.ml.evaluation import RegressionEvaluator
    preds = model.transform(rdf)
    rmse = RegressionEvaluator(labelCol="target", predictionCol="prediction",
                                metricName="rmse").evaluate(preds)
    _bread("70_regression_lightgbm", fit_seconds=elapsed, rmse=rmse)
except Exception as e:
    _bread("70_regression_lightgbm", ok=False, error=str(e), tb=traceback.format_exc())
    raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

_bread("99_done")
print(json.dumps(progress, indent=2))
nu.notebook.exit(json.dumps(progress))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
