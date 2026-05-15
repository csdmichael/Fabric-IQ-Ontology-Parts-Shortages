# Fabric IQ Ontology | Part Shortages Intelligence

![Fabric IQ Re-Architected Architecture](docs/Architecture.png)

Core flow: OneLake source data -> feature processing -> multi-model AI pipeline -> predictive and prescriptive outputs -> SPM feedback loop.

## Table of Contents
1. [Overview](#overview)
2. [Objectives](#objectives)
3. [Architecture Diagram](#architecture-diagram)
4. [End-to-End Data Flow](#end-to-end-data-flow)
5. [Technology Stack](#technology-stack)
6. [Machine Learning Problem Definition](#machine-learning-problem-definition)
7. [Model Architecture and Algorithms](#model-architecture-and-algorithms)
8. [Implementation Assets](#implementation-assets)
9. [Data Model Coverage](#data-model-coverage)
10. [Execution Runbook](#execution-runbook)
11. [Configuration](#configuration)
12. [Deployment](#deployment)
13. [CI/CD Workflows](#cicd-workflows)
14. [Repository Structure](#repository-structure)
15. [Operational Best Practices](#operational-best-practices)
16. [License and Attribution](#license-and-attribution)

## Overview
Fabric IQ delivers an ontology-driven shortages intelligence platform on Microsoft Fabric. The implementation is designed for enterprise-grade reliability where data accuracy and traceability are critical.

The platform supports:
- shortage probability scoring across a 2-year horizon
- severity classification and recommended path selection
- Supplier Business Manager feedback capture for learning loops
- end-to-end predictive and prescriptive intelligence aligned to business outcomes

Primary operating assumption for customer environments:
- production data resides in Microsoft Fabric OneLake and Warehouse assets
- model training and scoring consume curated enterprise data from Fabric

POC note:
- a Python data generator exists for controlled demo/training scenarios only

## Objectives
- Predict shortages with high-confidence signals over 730 days.
- Classify shortages into business-severity tiers.
- Preserve a human approval loop through SPM feedback.
- Support robust model retraining with measurable improvements.
- Use Fabric-native ingestion for reliability at scale.
- Keep runtime and environment values in config files.

## Architecture Diagram
### Core Architecture Documents
- [docs/architecture/solution-architecture.md](docs/architecture/solution-architecture.md)
- [docs/architecture/data-model.md](docs/architecture/data-model.md)
- [docs/architecture/erd-diagram.md](docs/architecture/erd-diagram.md)
- [docs/architecture/fabric-ontology.md](docs/architecture/fabric-ontology.md)
- [docs/architecture/feedback-loop.md](docs/architecture/feedback-loop.md)
- [docs/architecture/ui-information-architecture.md](docs/architecture/ui-information-architecture.md)
- [docs/architecture/best-practices.md](docs/architecture/best-practices.md)

### Design Principles
- OneLake-first architecture for enterprise data availability and governance.
- Model lifecycle is evidence-driven and evaluation-gated.
- Manifest-first observability: every file is signed and summarized.
- Feedback-informed continuous improvement for prescriptive recommendations.

## End-to-End Data Flow
1. Source data is landed and governed in Fabric OneLake.
2. Curated data products are materialized in Fabric Warehouse.
3. Feature extraction and joins produce model-ready datasets.
4. Three ML tasks run in a coordinated pipeline: forecasting, classification, recommendation.
5. Prediction and recommendation outputs are stored for downstream apps, reports, and agents.
6. SPM decisions and outcomes feed back into the recommendation learning loop.

## Technology Stack
- Data platform: Microsoft Fabric OneLake and Fabric Warehouse
- Data modeling: Fabric ontology assets and curated domain tables
- ML runtime: Python (pandas, scikit-learn, numpy, joblib)
- Model training notebooks:
  - [fabric/notebooks/01_forecasting_pipeline.ipynb](fabric/notebooks/01_forecasting_pipeline.ipynb)
  - [fabric/notebooks/02_risk_classification_pipeline.ipynb](fabric/notebooks/02_risk_classification_pipeline.ipynb)
  - [fabric/notebooks/03_action_recommender_pipeline.ipynb](fabric/notebooks/03_action_recommender_pipeline.ipynb)
- Optional orchestration script: [fabric/notebooks/train_shortage_model.py](fabric/notebooks/train_shortage_model.py)
- Deployment automation: [fabric/deploy/deploy-fabric-components.ps1](fabric/deploy/deploy-fabric-components.ps1)

## Machine Learning Problem Definition
This solution is intentionally a combined predictive and prescriptive AI system with three ML problem types.

### 1. Forecasting
Goal:
- predict future shortage behavior, including next-horizon shortage-rate persistence by plant and time window

### 2. Classification
Goal:
- predict shortage risk and business severity level for operational prioritization

### 3. Recommendation (Prescriptive AI)
Goal:
- recommend the most effective action based on historical outcomes, context, and expected success probability

## Model Architecture and Algorithms
### Forecasting Layer
- Model: `GradientBoostingRegressor`
- Target: next-horizon shortage rate (`t+1` plant-level signal)
- Metrics: MAE, RMSE, R2

### Risk Classification Layer
- Models: `RandomForestClassifier`
- Targets: binary shortage risk (`is_shortage`) and multiclass severity (`severity`)
- Metrics: accuracy, F1, class-level report

### Recommendation Layer
- Policy model: predicts action selection likelihood from context
- Outcome model: predicts success probability for action-context pair
- Ranking: top-k recommendations scored by composite of policy and success probabilities

## Implementation Assets
Primary implementation is split across three dedicated notebooks, one per ML problem:

- Forecasting notebook:
  - [fabric/notebooks/01_forecasting_pipeline.ipynb](fabric/notebooks/01_forecasting_pipeline.ipynb)
  - trains `GradientBoostingRegressor`
  - outputs: `fabric/output/model_artifacts/forecast_t_plus_1.joblib` and `fabric/output/model_artifacts/forecast_metrics.json`
- Risk classification notebook:
  - [fabric/notebooks/02_risk_classification_pipeline.ipynb](fabric/notebooks/02_risk_classification_pipeline.ipynb)
  - trains binary and severity `RandomForestClassifier` models
  - outputs: `fabric/output/model_artifacts/risk/risk_binary.joblib`, `fabric/output/model_artifacts/risk/risk_severity.joblib`, `fabric/output/model_artifacts/risk/risk_metrics.json`
- Action recommender notebook:
  - [fabric/notebooks/03_action_recommender_pipeline.ipynb](fabric/notebooks/03_action_recommender_pipeline.ipynb)
  - trains policy and outcome models and generates ranked recommendations
  - outputs: `fabric/output/model_artifacts/recommender/recommender_policy.joblib`, `fabric/output/model_artifacts/recommender/recommender_outcome.joblib`, `fabric/output/model_artifacts/recommender/recommendation_samples.csv`, `fabric/output/model_artifacts/recommender/recommender_metrics.json`

Optional orchestration script:
- [fabric/notebooks/train_shortage_model.py](fabric/notebooks/train_shortage_model.py)

### Training Artifacts
- `fabric/output/model_artifacts/forecast_t_plus_1.joblib`
- `fabric/output/model_artifacts/forecast_metrics.json`
- `fabric/output/model_artifacts/risk/risk_binary.joblib`
- `fabric/output/model_artifacts/risk/risk_severity.joblib`
- `fabric/output/model_artifacts/risk/risk_metrics.json`
- `fabric/output/model_artifacts/recommender/recommender_policy.joblib`
- `fabric/output/model_artifacts/recommender/recommender_outcome.joblib`
- `fabric/output/model_artifacts/recommender/recommendation_samples.csv`
- `fabric/output/model_artifacts/recommender/recommender_metrics.json`
- `fabric/output/model_artifacts/training_metrics.json` (script-based run)

Evaluation guidance:
- compare precision and recall between runs
- trace model changes against data manifest versions
- include SPM feedback outcomes in retraining cycles

POC-only dataset generation note:
- for demo environments without enterprise OneLake data, use [fabric/notebooks/generate_data_objects.py](fabric/notebooks/generate_data_objects.py) to create synthetic inputs into an alternate training folder

## Data Model Coverage
Domain coverage includes all planned operational objects plus feedback pathways:
- 44 planned source objects across `ecc`, `mdm`, `cdm`, `scm`, `eng`, `quality`, and `plan`
- 1 feedback object: `ecc.zspm_shortages_feedback`

## Execution Runbook
### 1. Prepare Fabric Data Inputs
- Use curated OneLake and Warehouse data products as primary model input.
- Ensure required tables and feedback datasets are current.

### 2. Run Notebook 1: Forecasting
Open and run [fabric/notebooks/01_forecasting_pipeline.ipynb](fabric/notebooks/01_forecasting_pipeline.ipynb).

### 3. Run Notebook 2: Risk Classification
Open and run [fabric/notebooks/02_risk_classification_pipeline.ipynb](fabric/notebooks/02_risk_classification_pipeline.ipynb).

### 4. Run Notebook 3: Action Recommendation
Open and run [fabric/notebooks/03_action_recommender_pipeline.ipynb](fabric/notebooks/03_action_recommender_pipeline.ipynb).

### 5. Optional: Train Full Multi-Model Pipeline via Script
```bash
python fabric/notebooks/train_shortage_model.py --input-dir fabric/output/onelake_extract --output-dir fabric/output/model_artifacts --target-accuracy 0.95 --min-feedback-rows 500
```

### 6. Review Training Metrics and Artifacts
```bash
type fabric/output/model_artifacts/training_metrics.json
```

### 7. Publish and Integrate Outputs
- Register model artifacts for scoring workflows.
- Publish prediction and recommendation outputs to Fabric serving layers.

## Configuration
Primary config files:
- [fabric/config/runtime.config.json](fabric/config/runtime.config.json)
- [fabric/config/deployment.target.json](fabric/config/deployment.target.json)
- [src/assets/config/app-config.json](src/assets/config/app-config.json)

### [fabric/config/runtime.config.json](fabric/config/runtime.config.json)
Purpose:
- runtime settings for Fabric workspace targeting and AI pipeline execution context

Key sections:
- `workspace`: workspace ID, lakehouse, warehouse, and environment name
- `integrations`: runtime API/provider toggles used by pipeline services
- `aiAgent`: model endpoint and confidence targets

Customer updates:
- set customer Fabric workspace identifiers
- set environment-specific service endpoints
- align model confidence and operational thresholds

### [fabric/config/deployment.target.json](fabric/config/deployment.target.json)
Purpose:
- deployment-time targets for tenant-specific resource binding and deployment scripts

Key sections:
- Fabric workspace and item targets used during deployment
- Power BI target URL and related deployment bindings

Customer updates:
- replace with customer tenant and workspace deployment values
- keep this file environment-specific (dev, test, prod variants)

### [src/assets/config/app-config.json](src/assets/config/app-config.json)
Purpose:
- UI runtime contract used by Angular pages and integration services

Key sections:
- `azure`, `network`, `fabric`: tenant and environment metadata displayed/used in UI
- `integrations.endpoints`: API endpoints for shortage signals, feedback, prompts, and lakehouse query
- `integrations.topics`: topic mapping for all data-driven pages (dataflow, features, training, predictions, agent orchestration, feedback, Power BI)
- `powerBi`: filter table/column used for drill-through filtering from Predictions to Power BI

Customer updates:
- map endpoint URLs to customer API gateway/services
- map topics to customer OneLake query contracts
- map Power BI table/column names to customer semantic model

### Configuration Design Rules
- all tenant-specific IDs, endpoints, and bindings must stay in config files
- workflow and deployment logic should read configuration, not hardcode customer values
- when onboarding a new customer, copy config per environment and update only values, not code

Current runtime highlights:
- workspace: `2b2c447d-86e1-4982-a5b6-09d2e0f3482d`
- warehouse: `wh_part_shortages`
- lakehouse: `lh_part_shortages`
- environment: `dev`
- target metric: `accuracy` at `0.95`

Configuration policy:
- keep IDs, endpoints, and thresholds in config only
- avoid hardcoded credentials and data-plane secrets in source code

## Deployment
Deployment helper script:
- [fabric/deploy/deploy-fabric-components.ps1](fabric/deploy/deploy-fabric-components.ps1)

Safe preview:
```powershell
powershell -ExecutionPolicy Bypass -File fabric/deploy/deploy-fabric-components.ps1 -WhatIf
```

Create/update:
```powershell
powershell -ExecutionPolicy Bypass -File fabric/deploy/deploy-fabric-components.ps1
```

## CI/CD Workflows
Workflows are numbered by end-to-end dataflow stage to simplify customer onboarding and operations.

1. 01 - Dataflow Validate
- file: [.github/workflows/01-dataflow-validate.yml](.github/workflows/01-dataflow-validate.yml)
- purpose: validates UI build, Python module compilation, and workflow YAML quality checks

2. 02 - Dataflow Model Train
- file: [.github/workflows/02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml)
- purpose: executes model training when OneLake extract CSVs are present and publishes artifacts

3. 03 - Dataflow Deploy Fabric
- file: [.github/workflows/03-dataflow-deploy-fabric.yml](.github/workflows/03-dataflow-deploy-fabric.yml)
- purpose: deploys Fabric components with optional what-if mode

4. 04 - Dataflow Deploy API
- file: [.github/workflows/04-dataflow-deploy-api.yml](.github/workflows/04-dataflow-deploy-api.yml)
- purpose: validates, packages, and deploys API when `api/` exists

5. 05 - Dataflow Deploy UI
- file: [.github/workflows/05-dataflow-deploy-ui.yml](.github/workflows/05-dataflow-deploy-ui.yml)
- purpose: syncs config, builds UI, publishes artifact, and deploys web app

6. 06 - Dataflow Smoke Test
- file: [.github/workflows/06-dataflow-smoke-test.yml](.github/workflows/06-dataflow-smoke-test.yml)
- purpose: validates required config contract and optionally probes deployed UI/API endpoints

Customer integration model:
- update [src/assets/config/app-config.json](src/assets/config/app-config.json) and [fabric/config/runtime.config.json](fabric/config/runtime.config.json)
- load customer data to OneLake and expose configured API topics
- run workflows in numeric order for deterministic release progression

## Repository Structure
```text
docs/
  Prompts.txt
  architecture/
fabric/
  config/
  deploy/
  notebooks/
  ontology/
  output/
  sql/
scripts/
src/
```

## Operational Best Practices
- prioritize OneLake and curated Warehouse assets as model truth sources
- gate model promotion on multi-metric evaluation, not single accuracy
- maintain versioned model artifacts and reproducible training configs
- align object inventory with [docs/Prompts.txt](docs/Prompts.txt) and [fabric/sql/create_lakehouse_tables.sql](fabric/sql/create_lakehouse_tables.sql)
- maintain dependency version pinning for reproducibility

## License and Attribution
- License: MIT ([LICENSE](LICENSE))
- Attribution: Michael Yaacoub at Microsoft
