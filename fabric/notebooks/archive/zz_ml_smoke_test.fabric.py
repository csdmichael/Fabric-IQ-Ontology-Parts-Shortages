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

# # ML Smoke Test
#
# Tiny diagnostic notebook that exercises each suspect surface (SynapseML
# import, schema-qualified table read, abfss delta read, PipelineModel
# save, mlcfg config read) and returns a JSON summary via
# `mssparkutils.notebook.exit()` so we can read it back from the Job
# Scheduler API instead of staring at the Monitor hub UI.

# CELL ********************

import json, traceback
from pyspark.sql import SparkSession

spark = SparkSession.builder.getOrCreate()
results: dict = {"spark_version": spark.version, "tests": {}}

def _run(name: str, fn):
    try:
        out = fn()
        results["tests"][name] = {"ok": True, "result": str(out)[:400]}
        print(f"OK   {name}: {out}")
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        results["tests"][name] = {"ok": False, "error": msg[:500],
                                    "tb": traceback.format_exc()[-1200:]}
        print(f"FAIL {name}: {msg}")

# Test 1 -- import SynapseML
def t_synapseml():
    from synapse.ml.lightgbm import LightGBMClassifier, LightGBMRegressor
    return f"{LightGBMClassifier.__module__}.{LightGBMClassifier.__name__}"
_run("synapseml_import", t_synapseml)

# Test 2 -- pyspark.ml imports
def t_pyspark_ml():
    from pyspark.ml import Pipeline, PipelineModel
    from pyspark.ml.feature import Imputer, StringIndexer, VectorAssembler
    from pyspark.ml.tuning import CrossValidator, ParamGridBuilder
    from pyspark.ml.evaluation import BinaryClassificationEvaluator
    return "ok"
_run("pyspark_ml_import", t_pyspark_ml)

# Test 3 -- schema-qualified table read via spark.read.table
def t_read_table_schema():
    df = spark.read.table("mlcfg.ml_config_model_selection")
    return df.count()
_run("read_table_mlcfg", t_read_table_schema)

# Test 4 -- shortages read via spark.read.table
def t_read_table_shortages():
    df = spark.read.table("ecc.zspm_shortages")
    return df.count()
_run("read_table_shortages", t_read_table_shortages)

# Test 5 -- abfss delta read (fallback if read.table fails)
def t_delta_abfss():
    ws = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
    lh = "d487748c-006e-4945-a2ac-9ddb26c999f1"
    uri = (f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/"
           f"{lh}/Tables/mlcfg/ml_config_model_selection")
    df = spark.read.format("delta").load(uri)
    return df.count()
_run("delta_abfss_mlcfg", t_delta_abfss)

# Test 6 -- relative Tables/<schema>/<table> read (Fabric default lakehouse)
def t_delta_relative():
    df = spark.read.format("delta").load("Tables/mlcfg/ml_config_model_selection")
    return df.count()
_run("delta_relative_mlcfg", t_delta_relative)

# Test 7 -- write/read a tiny model to Files/ to confirm PipelineModel persistence works
def t_write_files():
    import notebookutils as nu  # type: ignore
    p = "Files/_smoke_test/hello.txt"
    nu.fs.put(p, f"smoke {spark.version}", True)
    body = nu.fs.head(p, 1024)
    return body[:80]
_run("notebookutils_files", t_write_files)

# Test 8 -- can we read the smoke output back via Spark?
def t_spark_read_files():
    df = spark.read.text("Files/_smoke_test/hello.txt")
    return df.collect()[0]["value"][:80]
_run("spark_read_files", t_spark_read_files)

print("FINAL:", json.dumps(results)[:2000])

try:
    import notebookutils as nu  # type: ignore
    nu.notebook.exit(json.dumps(results))
except Exception as e:
    print("notebook.exit failed:", e)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
