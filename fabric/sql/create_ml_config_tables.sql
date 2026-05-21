-- Fabric IQ: Customer-editable ML configuration tables.
--
-- These tables drive the ML pipeline at runtime. The customer (data
-- scientist / operations admin) edits these rows via the Admin UI (or
-- directly via SQL) to change model selection, ensembling ratios, feature
-- engineering rules, and action path mappings WITHOUT a code change.
--
-- All tables are versioned: a row's identity is (logical_key, version).
-- The notebook reads only rows where `is_active = TRUE` for the currently
-- pinned version. Bumping a version creates a new immutable training set.
--
-- Physical names live under the lakehouse default `dbo` schema (OneLake
-- lakehouses expose all tables under dbo). The application aliases them
-- to the logical `mlcfg` namespace via api/onelake_queries.py.

CREATE SCHEMA IF NOT EXISTS mlcfg;

-- ---------------------------------------------------------------------------
-- mlcfg.ml_config_model_selection
-- One row per (task, model_id). Drives which algorithms are trained and how
-- they are blended. Multiple active models per task produce a real ensemble.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlcfg.ml_config_model_selection (
  config_version    STRING  NOT NULL,
  task              STRING  NOT NULL,   -- risk_classifier | action_recommender | demand_forecast
  model_id          STRING  NOT NULL,   -- unique within (config_version, task)
  algorithm         STRING  NOT NULL,   -- RandomForestClassifier | GradientBoostingRegressor | LogisticRegression | XGBClassifier | ...
  hyperparams_json  STRING  NOT NULL,   -- JSON object of sklearn-compatible kwargs
  ensemble_weight   DOUBLE  NOT NULL,   -- blend weight; normalised across active models per task at runtime
  is_active         BOOLEAN NOT NULL,
  notes             STRING,
  created_at        TIMESTAMP NOT NULL,
  updated_by        STRING                  -- user upn / "system"
);

-- ---------------------------------------------------------------------------
-- mlcfg.ml_config_feature_engineering
-- One row per (task, feature_name). Defines which features are computed and
-- whether they are fed into the model for a given task. Use this to drop a
-- leaky feature (e.g. exclude shrt_qty from demand_forecast) without code
-- changes.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlcfg.ml_config_feature_engineering (
  config_version    STRING  NOT NULL,
  task              STRING  NOT NULL,
  feature_name      STRING  NOT NULL,
  source_table      STRING,                 -- logical input table (informational)
  transform_expr    STRING,                 -- documentation of how it's built
  include_in_model  BOOLEAN NOT NULL,
  fill_default      DOUBLE,                 -- numeric fill value for NaNs
  is_active         BOOLEAN NOT NULL,
  notes             STRING,
  created_at        TIMESTAMP NOT NULL,
  updated_by        STRING
);

-- ---------------------------------------------------------------------------
-- mlcfg.ml_config_action_paths
-- Severity -> remediation path mapping with USD impact. Editable so the
-- customer can rename Path A/B/C/D or adjust impact estimates.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mlcfg.ml_config_action_paths (
  config_version       STRING  NOT NULL,
  severity             STRING  NOT NULL,   -- brickred | red | yellow | orange | green
  path_code            STRING  NOT NULL,   -- "Path A" | "Path B" | ...
  path_label           STRING  NOT NULL,   -- full label shown in UI
  expected_impact_usd  DOUBLE  NOT NULL,
  is_active            BOOLEAN NOT NULL,
  notes                STRING,
  created_at           TIMESTAMP NOT NULL,
  updated_by           STRING
);
