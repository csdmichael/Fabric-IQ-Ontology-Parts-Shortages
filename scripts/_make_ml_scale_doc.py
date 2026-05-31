"""Generate a Word doc summarising the ML-at-scale analysis.

Output: docs/ML_Notebooks_Scale_Analysis.docx
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor, Inches


REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = REPO_ROOT / "docs" / "ML_Notebooks_Scale_Analysis.docx"


def _set_default_font(doc: Document) -> None:
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)


def _heading(doc: Document, text: str, level: int = 1) -> None:
    h = doc.add_heading(text, level=level)
    for run in h.runs:
        run.font.color.rgb = RGBColor(0x1F, 0x3A, 0x68)


def _para(doc: Document, text: str, bold: bool = False) -> None:
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = bold


def _bullets(doc: Document, items: list[str]) -> None:
    for item in items:
        doc.add_paragraph(item, style="List Bullet")


def _numbered(doc: Document, items: list[str]) -> None:
    for item in items:
        doc.add_paragraph(item, style="List Number")


def _code_block(doc: Document, code: str) -> None:
    p = doc.add_paragraph()
    run = p.add_run(code)
    run.font.name = "Consolas"
    run.font.size = Pt(10)


def _two_col_table(doc: Document, header: tuple[str, str], rows: list[tuple[str, str]]) -> None:
    table = doc.add_table(rows=1 + len(rows), cols=2)
    table.style = "Light Grid Accent 1"
    hdr = table.rows[0].cells
    hdr[0].text = header[0]
    hdr[1].text = header[1]
    for cell in hdr:
        for p in cell.paragraphs:
            for run in p.runs:
                run.bold = True
    for i, (a, b) in enumerate(rows, start=1):
        row = table.rows[i].cells
        row[0].text = a
        row[1].text = b
    # widen columns a bit
    for row in table.rows:
        row.cells[0].width = Inches(2.0)
        row.cells[1].width = Inches(4.5)


def _estimates_table(doc: Document, header: tuple[str, ...], rows: list[tuple[str, ...]]) -> None:
    n_cols = len(header)
    table = doc.add_table(rows=1 + len(rows), cols=n_cols)
    table.style = "Light Grid Accent 1"
    hdr = table.rows[0].cells
    for i, h in enumerate(header):
        hdr[i].text = h
        for p in hdr[i].paragraphs:
            for run in p.runs:
                run.bold = True
    for r, row_vals in enumerate(rows, start=1):
        row = table.rows[r].cells
        for c, v in enumerate(row_vals):
            row[c].text = v


def build() -> Path:
    doc = Document()
    _set_default_font(doc)

    # ---- Title --------------------------------------------------------
    title = doc.add_heading("ML Notebooks at Scale", level=0)
    for run in title.runs:
        run.font.color.rgb = RGBColor(0x1F, 0x3A, 0x68)
    sub = doc.add_paragraph()
    sub_run = sub.add_run("Will the three ML notebooks handle millions of records?")
    sub_run.italic = True
    sub_run.font.size = Pt(12)

    # ---- Short answer -------------------------------------------------
    _heading(doc, "Short Answer", level=1)
    _para(
        doc,
        "No. As written, the three ML notebooks (design + inference) will fail well before "
        "30M rows. They are a single-process pandas + scikit-learn pipeline that materialises "
        "every input table in driver RAM and writes every prediction row back to Cosmos as "
        "point upserts. They were sized for ~100 to 10,000-row demos.",
    )
    _para(
        doc,
        "Below is what breaks, what needs to change, and rough wall-clock numbers for "
        "zspm_shortages at ~30M rows with neighbour tables in the 10M to 100M range.",
    )

    # ---- Where it breaks ---------------------------------------------
    _heading(doc, "Where the Current Design Breaks at Millions of Rows", level=1)

    _heading(doc, "1. Ingest is fully materialised", level=2)
    _bullets(doc, [
        "ml_pipeline.py uses: rows = client.query(\"SELECT * FROM <schema>.<table>\").",
        "Returns a list of dicts, then converts to a DataFrame.",
        "At 30M rows x 30 columns, that is roughly 25 to 40 GB of Python objects before pandas conversion.",
        "The pyodbc driver will OOM the Fabric driver node (or a laptop) long before that. "
        "Same pattern repeats for 8 tables in load_training_data().",
    ])

    _heading(doc, "2. Feature engineering uses pandas merge on the driver", level=2)
    _bullets(doc, [
        "build_feature_frame() does in-RAM hash joins of: shortages x supplier x marc x mbew "
        "x mdkp x zmmforecast x rpt_purchase_orders x rpt_nci_legacy.",
        "At 30M shortages joined to 10M+ supplier/marc rows, expect 80 to 120 GB resident.",
        "A row-wise .apply(lambda v: (hash(v) & 0xFFFF)/0xFFFF) on supplier single-threads indefinitely.",
    ])

    _heading(doc, "3. Training uses scikit-learn on the full matrix", level=2)
    _bullets(doc, [
        "train_task() calls train_test_split and cross_val_score(cv=5) on "
        "RandomForestClassifier, ExtraTrees, HistGradientBoosting.",
        "RF/ET with n_estimators=200 on 30M rows x ~25 features: hours to days per ensemble member.",
        "Peak RAM 50 to 100 GB. 5-fold CV multiplies that by 5 to 6x.",
    ])

    _heading(doc, "4. Inference writes to Cosmos row-by-row", level=2)
    _bullets(doc, [
        "write_predictions_to_cosmos() upserts each row at ~5 to 10 RU each.",
        "30M risk + 30M action + 120M forecast = 180M upserts, roughly 1 to 2 BILLION RUs.",
        "At 10K RU/s autoscale: about 28 hours and $3K to $8K per run.",
        "Cosmos partition key /table is one hot partition per table => heavy throttling.",
    ])

    _heading(doc, "5. Local parquet snapshot of predictions", level=2)
    _bullets(doc, [
        "The driver writes a 120M-row forecast frame to local disk.",
        "Becomes irrelevant once you move to Spark, but it is a near-term pain point on Fabric driver disks.",
    ])

    _heading(doc, "6. Cosmos is the inference cadence backbone", level=2)
    _bullets(doc, [
        "_resolve_active_version pulls ml_model_registry from Cosmos each run (fine).",
        "But load_training_data(client) reuses the same SELECT * path in the prediction notebook, "
        "so it OOMs the same way.",
    ])

    # ---- What needs to change ----------------------------------------
    _heading(doc, "What Needs to Change", level=1)

    _heading(doc, "Design (training) notebook", level=2)
    _two_col_table(
        doc,
        ("Concern", "Fix"),
        [
            ("Ingest",
             "Replace client.query(SELECT *) with Spark on Fabric: "
             "spark.read.format('delta').load('Tables/zspm_shortages') "
             "(or spark.read.synapsesql('dbo.zspm_shortages')). Lakehouse tables are already Delta. "
             "Read them as Spark DataFrames, never as pandas."),
            ("Joins",
             "Move build_feature_frame() to PySpark with broadcast joins for small dims (supplier, "
             "mbew, marc are <1M rows - broadcast). Shortages stays distributed. Replace the "
             ".apply(hash(v)) supplier-health calc with F.xxhash64() or a real join to a precomputed "
             "supplier feature table."),
            ("Training data size",
             "Stratified sampling for fit, full data for scoring. Tree ensembles plateau on accuracy "
             "long before 30M rows. Train on a stratified 500K to 2M sample (per ztype x werks strata) "
             "and validate on a held-out 100K. Persist the sample as a Delta table so runs are reproducible."),
            ("Algorithms",
             "Drop RandomForest / ExtraTrees for the regressor at scale. Use LightGBM or XGBoost on "
             "Spark (SynapseML LightGBMClassifier, XGBoostClassifier) which train distributed and "
             "consume Spark DataFrames directly. Keep sklearn HistGradientBoosting only as a "
             "small-sample baseline member."),
            ("Ensembling",
             "Today every active row in ml_config_model_selection produces a member trained on the "
             "same matrix and blended at inference. At scale, switch to bagging: train each member on "
             "a different stratified shard so wall time is parallel, not serial. The blend logic in "
             "Ensemble.predict_proba does not need to change."),
            ("Cross-validation",
             "StratifiedKFold(cv=5) on 2M rows is fine. On 30M, drop CV in the design pipeline and use "
             "a single time-ordered holdout (e.g. shortdate >= today - 30 days as validation). Honour "
             "cv_folds only when sample size is below threshold."),
            ("Feature engineering",
             "Pre-compute slow features (supplier_health_score, forecast_mean_qty, open_po_count) once "
             "per day into a Delta feat_* table. Design + predict pipelines then join against that "
             "instead of recomputing from raw."),
            ("Artifact size",
             "LightGBM / XGBoost models with n_estimators=500, max_depth=8 serialise to 5 to 50 MB "
             "(fine for OneLake Files). RandomForest with depth=None on 2M rows can hit 2 to 8 GB "
             "joblib files - avoid."),
        ],
    )

    _heading(doc, "Inference / prediction notebook", level=2)
    _two_col_table(
        doc,
        ("Concern", "Fix"),
        [
            ("Data load",
             "Same Spark Delta read as design. Score in Spark UDFs (mlflow.pyfunc.spark_udf or "
             "lightgbm.spark transform). Do NOT pull 30M rows back to the driver as pandas."),
            ("Scoring",
             "Use mlflow.pyfunc + pandas_udf to apply the joblib model per partition. Each executor "
             "gets a copy and scores ~1 to 5M rows in parallel. Cache the broadcast model."),
            ("Write target",
             "Stop writing predictions to Cosmos at this scale. Cosmos is the right store for the "
             "latest low-cardinality aggregates (risk by plant, supplier health summaries) - not for "
             "30M-row pred tables. Split the writer: (a) Full pred_* rows -> Delta tables in the "
             "Lakehouse (already best-effort wired via lakehouse_writes.upsert_table). (b) Small "
             "aggregated summary (<=10K rows) -> Cosmos for the API / UI hot path."),
            ("Lakehouse writes",
             "Switch from deltalake.write_deltalake(mode='overwrite') (single-process) to "
             "spark_df.write.format('delta').mode('overwrite').partitionBy('scored_at_date','plant').save(...). "
             "Partition by scored_at_date (and optionally plant) so the latest run is a partition swap, "
             "not a full rewrite."),
            ("Hot read path",
             "Update the API's /lakehouse/query?topic=pred* to read the latest-partition Delta path "
             "with predicate pushdown (WHERE scored_at_date = (SELECT MAX ...)), not Cosmos. The "
             "Foundry agent already grounds on the Lakehouse - same recipe."),
            ("Forecast horizon explosion",
             "build_prediction_frames() writes rows x forecast_weeks for the forecast table - 30M x 4 "
             "= 120M. At scale, drop per-week granularity for low-velocity parts: only emit forecast "
             "rows where the part appears in zmmforecast or has open POs (cuts 70 to 90 percent). "
             "Make this a config flag."),
            ("Idempotence / partitioning",
             "Add scored_at_date and model_version_id to the Delta partition spec so re-runs of the "
             "same day overwrite cleanly and historical runs are kept."),
        ],
    )

    _heading(doc, "Plumbing changes that touch both", level=2)
    _bullets(doc, [
        "Replace INPUT_TABLE_SCHEMAS lookups inside helper modules with a single "
        "read_input_table(spark, name) that returns a Spark DataFrame.",
        "Have the notebooks detect Fabric runtime (spark global present) and switch between a "
        "'pandas / sklearn dev path' (<=500K rows, local dev) and a 'Spark / LightGBM prod path' "
        "(>=1M rows) via a single RUN_MODE flag cell. Keeps the readable-source structure already in place.",
        "Move _load_artifact to MLflow registry. OneLake Files joblib download per run is fine, "
        "but MLflow gives you signatures, conda envs, and built-in spark_udf wrapping.",
    ])

    # ---- Wall-clock estimates ----------------------------------------
    _heading(doc, "Rough Wall-Clock Estimates", level=1)
    _para(
        doc,
        "Assume Fabric F64 capacity (about 8 small Spark executors, ~64 GB total) and "
        "zspm_shortages = 30M rows.",
    )

    _heading(doc, "Design (training)", level=2)
    _estimates_table(
        doc,
        ("Path", "Ingest", "Feature Join", "Train", "Total"),
        [
            ("Today (pandas/sklearn) - WILL OOM", "n/a", "n/a", "n/a", "FAILS at ~5M"),
            ("Stratified 1M sample + sklearn HGB", "3-5 min", "30-60 s", "6-12 min", "~10-20 min"),
            ("Full data + LightGBM on Spark", "5-10 min", "3-6 min", "15-40 min", "~25-60 min"),
        ],
    )

    _heading(doc, "Inference / prediction (every cadence run)", level=2)
    _estimates_table(
        doc,
        ("Path", "Load", "Score 30M", "Write", "Total"),
        [
            ("Today (pandas + Cosmos)", "OOM", "n/a", "hours", "FAILS"),
            ("Spark + Delta overwrite", "3-5 min", "4-8 min", "4-8 min", "~15-25 min"),
            ("Spark + Delta partition-swap + Cosmos agg", "3-5 min", "4-8 min", "2-4 min", "~10-18 min"),
        ],
    )

    _para(
        doc,
        "A 100M-row case roughly triples the Spark numbers. Nothing else changes qualitatively.",
    )

    # ---- Minimum first move ------------------------------------------
    _heading(doc, "Minimum First Move (If Full Rewrite Is Not Immediate)", level=1)
    _numbered(doc, [
        "In ml_pipeline.py::load_training_data, add a sample_n parameter and push "
        "SELECT TOP <n> ... ORDER BY NEWID() (or stratified TABLESAMPLE) into the SQL. Caps memory.",
        "In write_predictions_to_cosmos, bypass Cosmos for tables above 100K rows. Write only the "
        "Lakehouse Delta plus a Cosmos aggregate.",
        "In the prediction notebook, read scoring data from Delta in chunks (partitionBy plant, "
        "loop partitions) instead of one SELECT *.",
    ])
    _para(
        doc,
        "That keeps the current sklearn code path alive up to ~5M rows. Anything beyond requires "
        "the Spark / LightGBM rewrite above.",
    )

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_PATH)
    return OUT_PATH


if __name__ == "__main__":
    out = build()
    print(f"Wrote: {out}")
