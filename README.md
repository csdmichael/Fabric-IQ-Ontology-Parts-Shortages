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
8. [Notebook Implementations](#notebook-implementations)
9. [Model Training and Evaluation](#model-training-and-evaluation)
10. [Data Model Coverage](#data-model-coverage)
11. [Execution Runbook](#execution-runbook)
12. [Repository Structure](#repository-structure)
13. [Configuration](#configuration)
14. [Deployment](#deployment)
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

## Notebook Implementations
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

## Model Training and Evaluation
Primary training assets:
- [fabric/notebooks/01_forecasting_pipeline.ipynb](fabric/notebooks/01_forecasting_pipeline.ipynb)
- [fabric/notebooks/02_risk_classification_pipeline.ipynb](fabric/notebooks/02_risk_classification_pipeline.ipynb)
- [fabric/notebooks/03_action_recommender_pipeline.ipynb](fabric/notebooks/03_action_recommender_pipeline.ipynb)

Optional one-command orchestration script:
- [fabric/notebooks/train_shortage_model.py](fabric/notebooks/train_shortage_model.py)

### Multi-Model Components
- Forecasting model:
  - objective: predict next-day shortage rate at plant level (`t+1`)
  - algorithm: `GradientBoostingRegressor`
  - metrics: MAE, RMSE, R2
- Risk models:
  - binary risk classifier (`is_shortage`)
  - severity classifier (`severity`)
  - algorithm: `RandomForestClassifier`
  - metrics: accuracy, F1, class-level report
- Action recommender models:
  - policy model (historical action prediction)
  - outcome model (success probability for action-context pair)
  - ranking output: top-k recommended actions using composite score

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

## Configuration
Primary config files:
- [fabric/config/runtime.config.json](fabric/config/runtime.config.json)
- [fabric/config/deployment.target.json](fabric/config/deployment.target.json)
- [src/assets/config/app-config.json](src/assets/config/app-config.json)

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

## Operational Best Practices
- prioritize OneLake and curated Warehouse assets as model truth sources
- gate model promotion on multi-metric evaluation, not single accuracy
- maintain versioned model artifacts and reproducible training configs
- align object inventory with [docs/Prompts.txt](docs/Prompts.txt) and [fabric/sql/create_lakehouse_tables.sql](fabric/sql/create_lakehouse_tables.sql)
- maintain dependency version pinning for reproducibility

## License and Attribution
- License: MIT ([LICENSE](LICENSE))
- Attribution: Michael Yaacoub at Microsoft
