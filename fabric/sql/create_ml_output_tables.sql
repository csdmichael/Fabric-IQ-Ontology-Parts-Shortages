-- Fabric IQ: ML output tables (model registry, training artifacts, runtime perf).
--
-- All rows are stamped with model_version_id so the Admin UI can pivot
-- training metrics, feature importance, coefficients, and selected features
-- by version. The active production version is denoted by status='active'
-- in mlout.ml_model_registry.
--
-- Existing prediction tables (pred_shortage_risk, pred_action_recommendation,
-- pred_demand_forecast, pred_shortage_insights) gain a model_version_id
-- column populated by ml_pipeline.py on each run.

CREATE SCHEMA IF NOT EXISTS mlout;

-- ---------------------------------------------------------------------------
-- mlout.ml_model_registry
-- One row per (task, model_version_id, model_id-within-ensemble). The
-- ensemble for a task is identified by sharing the same model_version_id.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlout.ml_model_registry (
  model_version_id   STRING    NOT NULL,   -- uuid stamped at training time
  task               STRING    NOT NULL,
  model_id           STRING    NOT NULL,   -- ensemble member id (matches mlcfg.ml_config_model_selection.model_id)
  algorithm          STRING    NOT NULL,
  hyperparams_json   STRING    NOT NULL,
  ensemble_weight    DOUBLE    NOT NULL,
  artifact_path      STRING    NOT NULL,   -- abfss:// path to joblib in OneLake Files/ml_artifacts/<version>/<task>__<model_id>.joblib
  trained_at         TIMESTAMP NOT NULL,
  trained_rows       BIGINT    NOT NULL,
  config_version     STRING    NOT NULL,   -- pointer back to mlcfg snapshot used
  metrics_json       STRING,                -- per-model metrics summary
  status             STRING    NOT NULL,   -- active | shadow | retired
  parent_version_id  STRING,                -- previous active version, for lineage
  notes              STRING
);

-- ---------------------------------------------------------------------------
-- mlout.ml_feature_importance
-- Per (model_version_id, feature_name). For ensembles, importance is
-- weighted-averaged across member models per UI display.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlout.ml_feature_importance (
  model_version_id  STRING NOT NULL,
  task              STRING NOT NULL,
  model_id          STRING NOT NULL,   -- ensemble member; "ensemble" for blended row
  feature_name      STRING NOT NULL,
  importance_score  DOUBLE NOT NULL,
  rank              INT    NOT NULL,
  recorded_at       TIMESTAMP NOT NULL
);

-- ---------------------------------------------------------------------------
-- mlout.ml_coefficient_matrix
-- Long-form coefficients for linear / tree-based interpretable models.
-- (target_class is empty for regressors.)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlout.ml_coefficient_matrix (
  model_version_id  STRING NOT NULL,
  task              STRING NOT NULL,
  model_id          STRING NOT NULL,
  feature_name      STRING NOT NULL,
  target_class      STRING,
  coefficient_value DOUBLE NOT NULL,
  recorded_at       TIMESTAMP NOT NULL
);

-- ---------------------------------------------------------------------------
-- mlout.ml_selected_features
-- Materialised list of which configured features were actually retained for
-- a given training run (after leakage / variance filtering / customer toggle).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlout.ml_selected_features (
  model_version_id  STRING NOT NULL,
  task              STRING NOT NULL,
  feature_name      STRING NOT NULL,
  retained          BOOLEAN NOT NULL,
  reason            STRING,
  recorded_at       TIMESTAMP NOT NULL
);

-- ---------------------------------------------------------------------------
-- mlout.ml_training_metrics
-- Per (model_version_id, model_id, metric_name, split). Drives the
-- /admin/model-training chart (Observed vs Target).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlout.ml_training_metrics (
  model_version_id  STRING NOT NULL,
  task              STRING NOT NULL,
  model_id          STRING NOT NULL,
  metric_name       STRING NOT NULL,   -- accuracy | f1 | mae | r2 | precision | recall
  observed_value    DOUBLE NOT NULL,
  target_value      DOUBLE,
  split             STRING NOT NULL,   -- train | test | cv
  recorded_at       TIMESTAMP NOT NULL
);

-- ---------------------------------------------------------------------------
-- mlout.ml_performance
-- Rolling production performance per (model_version_id, evaluation_date).
-- Populated by feedback-loop comparison of predictions vs. actuals.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlout.ml_performance (
  model_version_id  STRING NOT NULL,
  task              STRING NOT NULL,
  evaluation_date   DATE   NOT NULL,
  metric_name       STRING NOT NULL,
  value             DOUBLE NOT NULL,
  sample_size       BIGINT,
  recorded_at       TIMESTAMP NOT NULL
);

-- ---------------------------------------------------------------------------
-- mlout.ml_efficiency
-- Per (model_version_id, evaluation_date) inference latency / throughput.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlout.ml_efficiency (
  model_version_id  STRING NOT NULL,
  task              STRING NOT NULL,
  evaluation_date   DATE   NOT NULL,
  latency_p50_ms    DOUBLE,
  latency_p95_ms    DOUBLE,
  throughput_rps    DOUBLE,
  prediction_count  BIGINT,
  recorded_at       TIMESTAMP NOT NULL
);

-- ---------------------------------------------------------------------------
-- Existing prediction tables: extended with model_version_id.
-- (These tables are recreated by deltalake write with schema_mode="overwrite"
-- each notebook run; the new column appears automatically once ml_pipeline.py
-- includes it. DDL retained here for documentation.)
-- ---------------------------------------------------------------------------
-- pred_shortage_risk:          + model_version_id STRING
-- pred_action_recommendation:  + model_version_id STRING
-- pred_demand_forecast:        + model_version_id STRING
-- pred_shortage_insights:      + model_version_id STRING
