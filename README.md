# Fabric IQ Ontology | Part Shortages Intelligence

## Table of Contents
1. [Overview](#overview)
2. [Objectives](#objectives)
3. [Architecture](#architecture)
4. [Agent Architecture](#agent-architecture)
5. [Phased MVP](#phased-mvp)
6. [ERD Diagram](#erd-diagram)
7. [Repository Structure](#repository-structure)
8. [UI Features](#ui-features)
9. [Data Model and Tables](#data-model-and-tables)
10. [Feedback Loop](#feedback-loop)
11. [Configuration](#configuration)
12. [API Integration](#api-integration)
13. [Fabric Deployment](#fabric-deployment)
14. [Getting Started](#getting-started)
15. [Best Practices](#best-practices)
16. [License and Attribution](#license-and-attribution)

## Overview
This project implements an ontology-driven part shortages solution on Microsoft Fabric with an Ionic + Angular UI. It predicts shortages, classifies severity, recommends remediation paths, and captures Supplier Business Manager approval feedback for retraining.

## Objectives
- Predict when parts will run into shortage conditions.
- Categorize shortage severity and prescribed actions.
- Keep Supplier Business Manager in the human approval loop.
- Recommend paths to recover missing parts.
- Generate and train with 2 years (730 days) of shortage data.
- Target model performance at 95% accuracy.
- Use Fabric ontology context for business-aware recommendations.
- Reuse existing resources in resource group `ai-myaacoub` where possible.
- Keep data-plane private and UI internet-accessible.

## Architecture
Architecture artifacts are maintained under `docs/architecture/`.

- Solution architecture: `docs/architecture/solution-architecture.md`
- Data model: `docs/architecture/data-model.md`
- ERD diagram: `docs/architecture/erd-diagram.md`
- Ontology design: `docs/architecture/fabric-ontology.md`
- Feedback loop: `docs/architecture/feedback-loop.md`
- UI information architecture: `docs/architecture/ui-information-architecture.md`
- Best practices: `docs/architecture/best-practices.md`

## Agent Architecture
- Orchestrator Agent dispatches shortage cases to specialist agents based on predicted best clearing path.
- Supplier Intelligence Agent detects stale updates and commitment risk.
- Inventory Rebalancing Agent proposes cross-site and buffer-based clearing options.
- Substitution and BOM Agent finds approved alternates and engineering fast-track candidates.
- Demand Signal Agent auto-closes cases driven by push/pull/place/cancel demand changes.
- Escalation and Decision Agent generates decision briefs for unresolved cases.

Resolution ranking evaluates 13 clearing event classes (5 supplier, 7 internal, 1 demand) with weighted scoring across probability of success, time to resolve, and cost.

## Phased MVP
- Phase 1: SAP, Kinaxis, MAST ontology integration and persistence/severity model deployment.
- Phase 2: Supplier Intelligence and Demand Signal automation.
- Phase 3: Inventory Rebalancing and Substitution and BOM integration.
- Phase 4: End-to-end orchestrated routing with escalation briefs.

## ERD Diagram
```mermaid
erDiagram
  MDM_SUPPLIER {
    string supplier_id PK
    string supplier_name
    string risk_tier
    int lead_time_days
  }

  MDM_MATERIAL {
    string material_id PK
    string material_desc
    string commodity
    string abc_class
  }

  ECC_T001W {
    string plant PK
    string plant_name
    string region
  }

  ECC_MARC {
    string material_id FK
    string plant FK
    string mrp_type
    string lot_size
    float safety_stock
  }

  ECC_MARD {
    string material_id FK
    string plant FK
    string storage_location
    float unrestricted_stock
    float blocked_stock
  }

  SCM_RPT_PURCHASE_ORDERS {
    string po_number PK
    string line_id PK
    string material_id FK
    string supplier_id FK
    date due_date
    float qty
    string status
  }

  ECC_ZOPEN_ORDER_PO {
    string po_number FK
    string line_id FK
    string material_id FK
    float open_qty
    date due_date
  }

  ENG_RPT_MATBOM_FLAT {
    string assembly_material FK
    string component_material FK
    float component_qty
    date effective_from
    date effective_to
  }

  PLAN_VW_SOBOM_EXPLOSION {
    string demand_id PK
    string parent_material FK
    string component_material FK
    float required_qty
    date due_date
  }

  ECC_ZMMFORECAST {
    string forecast_month PK
    string material_id FK
    float forecast_qty
    string version
  }

  ECC_ZSPM_SHORTAGES {
    string shortage_id PK
    date event_date
    string material_id FK
    string supplier_id FK
    string plant FK
    float shortage_probability
    string severity
    string recommended_path
    boolean is_shortage
  }

  ECC_ZSPM_SHORTAGES_FEEDBACK {
    string feedback_id PK
    string shortage_id FK
    string approved_path
    string approved_by
    string comments
    datetime approved_at
    string outcome_status
  }

  MDM_SUPPLIER ||--o{ SCM_RPT_PURCHASE_ORDERS : fulfills
  MDM_SUPPLIER ||--o{ ECC_ZSPM_SHORTAGES : contributes_to

  MDM_MATERIAL ||--o{ ECC_MARC : planned_in
  MDM_MATERIAL ||--o{ ECC_MARD : stocked_in
  MDM_MATERIAL ||--o{ SCM_RPT_PURCHASE_ORDERS : procured_as
  MDM_MATERIAL ||--o{ ECC_ZOPEN_ORDER_PO : open_order_for
  MDM_MATERIAL ||--o{ ECC_ZMMFORECAST : forecast_for
  MDM_MATERIAL ||--o{ ECC_ZSPM_SHORTAGES : shortage_for

  ECC_T001W ||--o{ ECC_MARC : planning_scope
  ECC_T001W ||--o{ ECC_MARD : inventory_scope
  ECC_T001W ||--o{ ECC_ZSPM_SHORTAGES : shortage_site

  SCM_RPT_PURCHASE_ORDERS ||--o{ ECC_ZOPEN_ORDER_PO : remains_open_as

  MDM_MATERIAL ||--o{ ENG_RPT_MATBOM_FLAT : parent_or_component
  ENG_RPT_MATBOM_FLAT ||--o{ PLAN_VW_SOBOM_EXPLOSION : drives_requirements

  ECC_ZSPM_SHORTAGES ||--o{ ECC_ZSPM_SHORTAGES_FEEDBACK : reviewed_by_spm
```

## Repository Structure
```text
docs/
  Prompts.txt
  architecture/
fabric/
  config/
  notebooks/
  ontology/
  sql/
src/
  app/
  assets/
```

## UI Features
- Ionic + Angular + TypeScript responsive layouts for web, tablet, and mobile.
- Branded sidebar with three navigation sections:
  - Source Data
  - Reports & Dashboards
  - AI Agents
- Dashboard with shortage severity metrics, recommendations, and SPM feedback capture.
- Fabric Data Agent prompts page with 30 categorized sample prompts.
- Prompt one-click copy and execute staging behavior.
- Agent packaging page with zip and Teams Dev Portal import guidance.
- Microsoft logo mark in header and footer identity with LinkedIn/GitHub links for Michael Yaacoub.

## Data Model and Tables
All required source tables are represented in:
- `fabric/sql/create_lakehouse_tables.sql`

Synthetic 2-year data generation:
- `fabric/notebooks/generate_shortages_data.py`

Model training script:
- `fabric/notebooks/train_shortage_model.py`

## Feedback Loop
1. The model predicts shortage probability and severity.
2. The orchestrator requests ranked options from specialist agents.
3. Supplier Business Manager approves a path with comments.
4. Escalation briefs are created for unresolved shortages.
5. Feedback is stored in `ecc.zspm_shortages_feedback`.
6. Retraining pipeline consumes feedback outcomes.

## Configuration
No runtime endpoint values are hardcoded in app logic.

Primary runtime configuration files:
- `src/assets/config/app-config.json`
- `fabric/config/runtime.config.json`

## API Integration
The UI is integration-first and reads data through configurable APIs, with local asset fallback for offline/demo usage.

Primary endpoint configuration is in `src/assets/config/app-config.json` under `integrations.endpoints`.

### Endpoints
- `GET /shortages/signals`
  - Purpose: Returns shortage signal rows used for severity scoring.
  - UI usage: Dashboard data load.
- `POST /shortages/feedback`
  - Purpose: Persists Supplier Business Manager approval feedback.
  - UI usage: Dashboard feedback submission.
- `GET /data-agents/prompts`
  - Purpose: Returns categorized Data Agent prompts.
  - UI usage: Prompts page load.
- `POST /lakehouse/query`
  - Purpose: Executes controlled Lakehouse query workloads from approved templates.
  - UI usage: Optional ad hoc/query workflows.

### Example Request and Response Shapes

`GET /shortages/signals` response:
```json
[
  {
    "partNumber": "MAT-AXL-4421",
    "plant": "US01",
    "supplier": "NOVA MICRO SUPPLY",
    "onHandQty": 112,
    "demandQty": 340,
    "leadTimeDays": 38,
    "qualityRiskScore": 42,
    "logisticsRiskScore": 58
  }
]
```

`POST /shortages/feedback` request:
```json
{
  "partNumber": "MAT-AXL-4421",
  "approvedPath": "Path A: Expedite from qualified alternate supplier.",
  "comments": "Escalated with supplier for premium freight.",
  "approvedBy": "Supplier Business Manager",
  "approvedAtUtc": "2026-05-15T12:00:00Z"
}
```

`GET /data-agents/prompts` response:
```json
[
  {
    "category": "Source Data",
    "prompts": [
      "Show latest shortage-prone materials for plant US01."
    ]
  }
]
```

`POST /lakehouse/query` request:
```json
{
  "workspaceId": "38362838-0531-4215-89af-a8a79221b545",
  "lakehouse": "lh_part_shortages",
  "queryTemplate": "shortages_by_severity",
  "parameters": {
    "plant": "US01",
    "days": 14
  }
}
```

### Fallback Behavior
- If API calls fail or return empty payloads, the UI falls back to local files:
  - `assets/data/sample-shortages.json`
  - `assets/data/fabric-agent-prompts.json`

### Security Notes
- Keep endpoint URLs and runtime values in config only.
- Use Entra-based access tokens between UI and backend APIs.
- Do not expose direct Lakehouse credentials in browser code.

## Fabric Deployment
- Target workspace URL: configured in `fabric/config/deployment.target.json`
- Workspace ID: `38362838-0531-4215-89af-a8a79221b545`
- Tenant ID: `b158173c-91f6-4f99-b5e9-aa9bcb463863`
- Subscription ID: `86b37969-9445-49cf-b03f-d8866235171c`

Deploy bootstrap (safe preview):
```powershell
powershell -ExecutionPolicy Bypass -File fabric/deploy/deploy-fabric-components.ps1 -WhatIf
```

Deploy create-or-update:
```powershell
powershell -ExecutionPolicy Bypass -File fabric/deploy/deploy-fabric-components.ps1
```

The script validates workspace access, creates Lakehouse and Warehouse items if missing, and packages repo Fabric artifacts for promotion.

## Getting Started
### 1. Install dependencies
```bash
npm install
```

### 2. Run UI locally
```bash
npm start
```

### 3. Build UI
```bash
npm run build
```

### 4. Generate synthetic training dataset
```bash
python fabric/notebooks/generate_shortages_data.py --days 730 --output-dir fabric/output
```

### 5. Train shortage model candidate
```bash
python fabric/notebooks/train_shortage_model.py --input-file fabric/output/ecc.zspm_shortages.csv --target-accuracy 0.95
```

## Best Practices
- Keep all endpoints, IDs, and threshold values in configuration files only.
- Reuse approved shared resources in `ai-myaacoub`.
- Keep private endpoints and private VNet for Fabric data services.
- Keep internet access limited to UI/public edge only.
- Version ontology and prompt catalog with each release.

## License and Attribution
- License: MIT (`LICENSE`)
- Attribution: Michael Yaacoub at Microsoft
