# Fabric IQ Ontology | Part Shortages Intelligence

![Fabric IQ Re-Architected Architecture](docs/Architecture.png)

Core flow: Source systems -> deterministic object generation -> validation evidence -> Fabric ingestion -> Warehouse -> multi-model training -> predictive and prescriptive outputs.

## Table of Contents
1. [Overview](#overview)
2. [Objectives](#objectives)
3. [Architecture Diagram](#architecture-diagram)
4. [Re-Architected Data Pipeline](#re-architected-data-pipeline)
5. [Data Model Coverage](#data-model-coverage)
6. [Data Quality and Accuracy Controls](#data-quality-and-accuracy-controls)
7. [Warehouse Load Strategy](#warehouse-load-strategy)
8. [Execution Runbook](#execution-runbook)
9. [Model Training and Evaluation](#model-training-and-evaluation)
10. [Repository Structure](#repository-structure)
11. [Configuration](#configuration)
12. [Deployment](#deployment)
13. [Operational Best Practices](#operational-best-practices)
14. [License and Attribution](#license-and-attribution)

## Overview
Fabric IQ delivers an ontology-driven shortages intelligence platform on Microsoft Fabric. The implementation is designed for enterprise-grade reliability where data accuracy and traceability are critical.

The platform supports:
- shortage probability scoring across a 2-year horizon
- severity classification and recommended path selection
- Supplier Business Manager feedback capture for learning loops
- deterministic object generation with auditable evidence

This repository has been fully aligned to a single authoritative synthetic data generation architecture. Legacy generation approaches have been removed.

## Objectives
- Predict shortages with high-confidence signals over 730 days.
- Classify shortages into business-severity tiers.
- Preserve a human approval loop through SPM feedback.
- Maintain reproducible and verifiable dataset creation.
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
- Deterministic by default: generation controlled by seed.
- Validation-gated: generation artifacts must pass quality checks before load.
- Manifest-first observability: every file is signed and summarized.
- Ingestion reliability: use Copy Job / Pipeline, not SQL editor bulk synthesis.

## Re-Architected Data Pipeline
### Authoritative Generator
- [fabric/notebooks/generate_data_objects.py](fabric/notebooks/generate_data_objects.py)

### Authoritative Multi-Model Trainer
- [fabric/notebooks/train_shortage_model.py](fabric/notebooks/train_shortage_model.py)

### Pipeline Stages
1. Generate full object set to CSV files.
2. Validate row volume, threshold logic, and key coverage.
3. Publish quality report and manifest with file hashes.
4. Load through Fabric ingestion path.
5. Perform post-load parity validation in Warehouse.

### Generation Characteristics
- deterministic output via `--seed`
- configurable window via `--days`
- shortage volume rule: $rows = days \times 24$
- ontology-aware relationships across fact and dimension objects

## Data Model Coverage
Generated coverage includes all planned source objects plus feedback:
- 44 planned source objects across `ecc`, `mdm`, `cdm`, `scm`, `eng`, `quality`, and `plan`
- 1 feedback object: `ecc.zspm_shortages_feedback`
- total generated objects: 45

Output folder:
- `fabric/output/objects`

Primary artifacts:
- object CSV files (one per object)
- `object_generation_manifest.json`
- `data_quality_report.json`

## Data Quality and Accuracy Controls
### Required Validation Gates
- table completeness against planned object inventory
- shortage row count parity ($days \times 24$)
- severity consistency with `shortage_probability`
- key coverage checks for core relationship paths

### Referential Coverage Checks
- shortages keys against dimensions (`material`, `supplier`, `plant`)
- feedback keys against shortages
- purchase-order lineage checks across PO objects

### Evidence Produced Per Run
- UTC generation timestamp
- per-object row and column summaries
- SHA-256 digest for each generated file
- validation status with errors and warnings

Release recommendation:
- do not load into Warehouse when `validation.status != passed`

## Warehouse Load Strategy
### Why This Strategy
SQL editor-based large synthetic generation can fail for advanced constructs in this environment. For high-assurance accuracy, file-based deterministic generation with Fabric-native ingestion is the stable approach.

### Recommended Load Path
1. Generate and validate CSV object set locally.
2. Stage files to Fabric-accessible storage.
3. Load with Fabric Copy Job or Data Pipeline.
4. Execute post-load row parity checks.
5. Archive manifest and quality report with release evidence.

### Post-Load Control Targets
- table row counts must match `object_generation_manifest.json`
- for 730-day runs, `ecc.zspm_shortages` must be 17520 rows
- relationship spot checks should pass for shortage/feedback/PO chains

## Execution Runbook
### 1. Generate Data Objects
```bash
python fabric/notebooks/generate_data_objects.py --days 730 --seed 42 --output-dir fabric/output/objects
```

### 2. Inspect Validation Artifacts
```bash
type fabric/output/objects/data_quality_report.json
type fabric/output/objects/object_generation_manifest.json
```

### 3. Load into Fabric Warehouse
Use Fabric Copy Job or Fabric Data Pipeline from the staged files.

### 4. Post-Load Validation Queries
Verify key tables and relationship paths in Warehouse before downstream consumption.

### 5. Train Full Multi-Model Pipeline
```bash
python fabric/notebooks/train_shortage_model.py --input-dir fabric/output/objects --output-dir fabric/output/model_artifacts --target-accuracy 0.95 --min-feedback-rows 500
```

## Model Training and Evaluation
Training script:
- [fabric/notebooks/train_shortage_model.py](fabric/notebooks/train_shortage_model.py)

Train all models against generated object set:
```bash
python fabric/notebooks/train_shortage_model.py --input-dir fabric/output/objects --output-dir fabric/output/model_artifacts --target-accuracy 0.95 --min-feedback-rows 500
```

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
- `fabric/output/model_artifacts/risk_binary.joblib`
- `fabric/output/model_artifacts/risk_severity.joblib`
- `fabric/output/model_artifacts/forecast_t_plus_1.joblib`
- `fabric/output/model_artifacts/recommender_policy.joblib`
- `fabric/output/model_artifacts/recommender_outcome.joblib`
- `fabric/output/model_artifacts/recommendation_samples.csv`
- `fabric/output/model_artifacts/training_metrics.json`

Evaluation guidance:
- compare precision and recall between runs
- trace model changes against data manifest versions
- include SPM feedback outcomes in retraining cycles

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
- run generation with explicit seed and output folder on every release candidate
- treat manifest + quality report as mandatory release artifacts
- use pipeline-based ingestion over editor-side mass insert patterns
- align object inventory with [docs/Prompts.txt](docs/Prompts.txt) and [fabric/sql/create_lakehouse_tables.sql](fabric/sql/create_lakehouse_tables.sql)
- maintain dependency version pinning for reproducibility

## License and Attribution
- License: MIT ([LICENSE](LICENSE))
- Attribution: Michael Yaacoub at Microsoft
