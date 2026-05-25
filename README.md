# Fabric IQ Ontology | Part Shortages Intelligence

Deployed UI: https://fabriciq-shortages-ui-b3.azurewebsites.net/

> **Deploying into a customer tenant?** Follow [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md) — a step-by-step, modular-by-technology runbook (resource group → Fabric → Foundry → networking → Cosmos → App Service → Entra → GitHub secrets/RBAC → workflows → data load) with milestone test cases after every module and a recommended deployment-VM pattern.

![Fabric IQ Re-Architected Architecture](docs/Architecture.png)

![Fabric IQ Enterprise Numbered Dataflow](docs/enterprise-dataflow-numbered.png)

Numbered enterprise dataflow (source to continuous learning) using Microsoft official Azure architecture icons for implementation-ready handoff.

Core flow: OneLake source data -> feature processing -> multi-model AI pipeline -> Foundry agent layer (private endpoint + managed identity) -> SPM feedback loop -> continuous learning.

## Table of Contents
1. [Overview](#overview)
2. [Business Scope and Outcomes](#business-scope-and-outcomes)
3. [Architecture and Diagram Gallery](#architecture-and-diagram-gallery)
4. [Data Flow Sequence](#data-flow-sequence)
5. [Scale and Non-Functional Requirements](#scale-and-non-functional-requirements)
6. [Machine Learning Problems and Algorithms](#machine-learning-problems-and-algorithms)
7. [Semantic Model and Ontology](#semantic-model-and-ontology)
8. [AI Agents Layer (Foundry)](#ai-agents-layer-foundry)
9. [Data Contracts and Topic Model](#data-contracts-and-topic-model)
10. [Service URLs and Swagger](#service-urls-and-swagger)
11. [UI Pages and Navigation](#ui-pages-and-navigation)
12. [Configuration Files](#configuration-files)
13. [MLOps and Continuous Learning Lifecycle](#mlops-and-continuous-learning-lifecycle)
14. [Deployment and Workflows](#deployment-and-workflows)
15. [Customer Tenant Deployment Guide](docs/DEPLOYMENT_GUIDE.md) — modular runbook with milestone tests
16. [Managed Identity and RBAC](#managed-identity-and-rbac)
17. [Authentication and Identity](#authentication-and-identity)
18. [User Directory and Role-Based Access](#user-directory-and-role-based-access)
19. [Private Networking](#private-networking)
20. [Observability, Reliability, and DR](#observability-reliability-and-dr)
21. [Environment Strategy and Release Governance](#environment-strategy-and-release-governance)
22. [Customer Portability for Existing Fabric and OneLake](#customer-portability-for-existing-fabric-and-onelake)
23. [Execution Runbook](#execution-runbook)
24. [Requirements Traceability Matrix](#requirements-traceability-matrix)
25. [Repository Structure](#repository-structure)
26. [License and Attribution](#license-and-attribution)

## Overview
Fabric IQ is an ontology-driven shortages intelligence platform on Microsoft Fabric with three ML problem tracks and an Azure AI Foundry agent layer. The implementation is fully config-driven for customer onboarding and deploys in numbered dataflow workflows.

The solution is designed for high-visibility, enterprise operations where shortage risk must be detected early, decisions must be explainable, and remediation approvals must be auditable.

## Business Scope and Outcomes
Primary outcomes:
- Reduce line-down risk by detecting shortage persistence earlier in the planning horizon.
- Improve action quality by ranking remediation paths with outcome-informed confidence.
- Increase operational trust with explainability, human approval controls, and traceable audit events.
- Reduce onboarding friction by enabling config-only customer rollout.

Primary operating personas:
- Supplier Business Manager (SPM): approves/rejects recommended paths.
- Planning and operations leads: monitor risk, trend, and intervention opportunities.
- Data science and MLOps teams: retrain and govern models.
- Platform and security teams: operate networking, identity, and deployment controls.

Decision model:
- Predictive: shortage likelihood and severity.
- Prescriptive: ranked actions by expected success, timing, and cost fitness.
- Human-in-loop: SPM approval required for operational path execution.

### Additional Business Case and Goals (from POC materials)
The POC materials add several delivery-oriented goals and constraints that complement the summary above:

- Shift shortage handling from reactive escalation to proactive prevention by predicting which week-8 shortages persist into week-1 planning windows.
- Prioritize high-persistence shortages first to reduce line-down probability and late-stage expediting cost.
- Evaluate remediation using a finite action set (13 clearing event classes): 5 supplier actions, 7 internal actions, and 1 demand-shaping action.
- Standardize decisioning with explicit recovery paths:
  - Path A: expedite alternate supplier.
  - Path B: reallocate inventory across plants.
  - Path C: re-sequence production with controlled demand shaping.
  - Path D: monitor baseline replenishment.
- Use a phased MVP rollout to reduce implementation risk:
  - Phase 1: SAP, Kinaxis, MAST integration + persistence/severity model.
  - Phase 2: Supplier Intelligence + Demand Signal agents.
  - Phase 3: Inventory Rebalancing + Substitution/BOM agents.
  - Phase 4: full orchestrator + escalation/decision handoff summaries.
- Train on long-horizon history windows (for example, up to 730 days) to capture seasonality and lead-time effects.
- Keep all runtime values in config and reuse existing Azure resources where possible to lower onboarding and operating cost.

## Requirements Traceability Matrix
The table below maps key business and technical requirements to concrete implementation artifacts and verification status.

Status legend:
- Implemented: requirement has executable/code-backed implementation in the repository.
- Partial: requirement is represented in config/docs/workflows but has remaining runtime implementation gaps.

| Req ID | Requirement / Goal | Implementation Evidence | Status | Notes / Gaps |
|---|---|---|---|---|
| R1 | Predict part shortages before line impact | [fabric/notebooks/ml_pipeline.py](fabric/notebooks/ml_pipeline.py), [fabric/notebooks/01_forecasting_pipeline.ipynb](fabric/notebooks/01_forecasting_pipeline.ipynb), [fabric/notebooks/02_risk_classification_pipeline.ipynb](fabric/notebooks/02_risk_classification_pipeline.ipynb) | Implemented | OneLake-native pipeline reads 8 input tables via SQL endpoint and writes `mlout.pred_shortage_risk` + `mlout.pred_demand_forecast` Delta tables. |
| R2 | Classify severity and prescribe action | [fabric/notebooks/ml_pipeline.py](fabric/notebooks/ml_pipeline.py), [fabric/notebooks/03_action_recommender_pipeline.ipynb](fabric/notebooks/03_action_recommender_pipeline.ipynb) | Implemented | Severity classifier + recommender share `ml_pipeline.py` feature pipeline; writes `mlout.pred_action_recommendation` and `mlout.pred_shortage_insights`. |
| R3 | Keep SPM in human approval loop | [docs/architecture/feedback-loop.md](docs/architecture/feedback-loop.md), [fabric/semantic-model/fabric_iq_semantic_model.json](fabric/semantic-model/fabric_iq_semantic_model.json), [fabric/notebooks/generate_data_objects.py](fabric/notebooks/generate_data_objects.py), [api/main.py](api/main.py) | Implemented | Live approval capture is available through `POST /shortages/feedback`, with retrieval via `GET /shortages/feedback`. |
| R4 | Use ontology context for business-aware AI recommendations | [fabric/ontology/fabric_iq_ontology.ttl](fabric/ontology/fabric_iq_ontology.ttl), [docs/architecture/fabric-ontology.md](docs/architecture/fabric-ontology.md), [fabric/semantic-model/fabric_iq_semantic_model.json](fabric/semantic-model/fabric_iq_semantic_model.json) | Implemented | Ontology + semantic model artifacts are versioned and referenced by architecture/runtime config. |
| R5 | Prioritize high-persistence shortages and week-8 to week-1 transition logic | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [fabric/notebooks/ml_pipeline.py](fabric/notebooks/ml_pipeline.py), [README.md](README.md) | Partial | Config and model framing exist; explicit persistence KPI gate/monitor implementation is still largely documentation/config driven. |
| R6 | Use weighted recommendation scoring (success/time/cost) and clearing-event strategy | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [docs/architecture/solution-architecture.md](docs/architecture/solution-architecture.md), [fabric/notebooks/ml_pipeline.py](fabric/notebooks/ml_pipeline.py) | Implemented | Weight definitions and recommendation score computation are present. |
| R7 | Private endpoint + private DNS for Foundry and data plane | [.github/workflows/07-dataflow-deploy-foundry-agents.yml](.github/workflows/07-dataflow-deploy-foundry-agents.yml), [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [src/config/app-config.json](src/config/app-config.json) | Implemented | Workflow validates private endpoint and DNS resources before deployment promotion. |
| R8 | Managed identity-based Foundry invocation | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [.github/workflows/07-dataflow-deploy-foundry-agents.yml](.github/workflows/07-dataflow-deploy-foundry-agents.yml), [api/main.py](api/main.py) | Implemented | `POST /agents/chat` now performs runtime Foundry invocation with managed-identity token flow (and API-key fallback mode). |
| R9 | UI remains public while data plane stays private | [src/config/app-config.json](src/config/app-config.json), [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [src/app/pages/ai-agents/ai-agents.page.ts](src/app/pages/ai-agents/ai-agents.page.ts) | Implemented | Public URL and private endpoint requirements are explicitly configured. |
| R10 | Config-driven onboarding (no hardcoded tenant/runtime values) | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [src/config/app-config.json](src/config/app-config.json), [scripts/sync_fabric_ui_config.py](scripts/sync_fabric_ui_config.py) | Implemented | Runtime and environment values are externalized in config profiles and sync script. |
| R11 | 730-day lookback synthetic/object generation fallback | [fabric/notebooks/generate_data_objects.py](fabric/notebooks/generate_data_objects.py), [fabric/config/runtime.config.json](fabric/config/runtime.config.json) | Implemented | Generator defaults to 730 days with data-quality and manifest outputs. |
| R12 | Scalable ML training best practices (pipeline, CV/grid search, caching, parallel jobs) | [fabric/notebooks/ml_pipeline.py](fabric/notebooks/ml_pipeline.py), [api/onelake_sql.py](api/onelake_sql.py), [.github/workflows/02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml) | Implemented | Workflow 02 reads training data from OneLake (no CSV staging), trains RandomForest + GradientBoosting models in parallel, writes Delta predictions via `deltalake`. |
| R13 | CI/CD staged numbered workflows with validation and smoke checks | [.github/workflows/01-dataflow-validate.yml](.github/workflows/01-dataflow-validate.yml), [.github/workflows/02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml), [.github/workflows/03-dataflow-deploy-fabric.yml](.github/workflows/03-dataflow-deploy-fabric.yml), [.github/workflows/04-dataflow-deploy-api.yml](.github/workflows/04-dataflow-deploy-api.yml), [.github/workflows/05-dataflow-deploy-ui.yml](.github/workflows/05-dataflow-deploy-ui.yml), [.github/workflows/06-dataflow-smoke-test.yml](.github/workflows/06-dataflow-smoke-test.yml), [.github/workflows/07-dataflow-deploy-foundry-agents.yml](.github/workflows/07-dataflow-deploy-foundry-agents.yml) | Implemented | End-to-end sequence exists and is documented in deployment section. |
| R14 | Integrate SAP, Kinaxis, MAST in phase 1 | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [docs/architecture/solution-architecture.md](docs/architecture/solution-architecture.md) | Partial | Sources are declared in config/docs; concrete ingestion connector implementation is not fully represented in this repository. |
| R15 | Prompt lab and Foundry agent UX (load/edit/copy/execute/history) | [src/app/pages/prompts/prompts.page.ts](src/app/pages/prompts/prompts.page.ts), [src/assets/data/fabric-agent-prompts.json](src/assets/data/fabric-agent-prompts.json), [api/main.py](api/main.py) | Implemented | Prompt execute route is wired to live Foundry runtime (`POST /agents/chat`) with session/trace metadata in responses. |
| R16 | AI agent pages accessible in navigation for business users | [src/app/app.component.ts](src/app/app.component.ts), [src/app/pages/fabric-data-agent/fabric-data-agent.page.ts](src/app/pages/fabric-data-agent/fabric-data-agent.page.ts), [src/app/pages/recommendation-copilot/recommendation-copilot.page.ts](src/app/pages/recommendation-copilot/recommendation-copilot.page.ts) | Implemented | Business users can access live agent consoles for Fabric Data Agent, Foundry Orchestration Agent, and Recommendation Copilot. |
| R17 | Separate business operations navigation from IT documentation navigation | [src/app/app.component.ts](src/app/app.component.ts) | Implemented | Navigation restructured into Business & Operations (top), AI Agents, and IT sections (Solution Overview, Data Platform, AI Pipeline, Agent Infrastructure, Operations & Learning). |
| R18 | End-user authentication: OTP-by-email for external users, Microsoft Entra ID for internal users | [api/auth.py](api/auth.py), [api/main.py](api/main.py), [api/config/auth.config.json](api/config/auth.config.json), [src/app/services/auth.service.ts](src/app/services/auth.service.ts), [src/app/services/auth.interceptor.ts](src/app/services/auth.interceptor.ts), [src/app/guards/auth.guard.ts](src/app/guards/auth.guard.ts), [src/app/pages/login/login.page.ts](src/app/pages/login/login.page.ts), [scripts/bootstrap_entra_auth.ps1](scripts/bootstrap_entra_auth.ps1) | Implemented | All non-public API endpoints are guarded by `Depends(get_current_user)`; UI guards/interceptors enforce session; Entra app registrations + GitHub secrets are provisioned by the bootstrap script. |
| R19 | Role-based user directory (App Owner / Admin / Business User / IT User) backed by Cosmos DB, managed from the IT/Admin UI | [api/users_store.py](api/users_store.py), [api/users_api.py](api/users_api.py), [src/app/pages/admin-users/admin-users.page.ts](src/app/pages/admin-users/admin-users.page.ts), [src/app/services/user-management.service.ts](src/app/services/user-management.service.ts), [src/app/guards/role.guard.ts](src/app/guards/role.guard.ts) | Implemented | Directory stored in Cosmos DB (file fallback for local dev); users maintenance at `/admin/users` is restricted to App Owner; Admin no longer has Users maintenance permission. |
| R20 | API reachable only through the private VNet (UI proxies `/api/*` via App Service VNet Integration; Cosmos behind private endpoint) | [server.js](server.js), [scripts/setup_private_networking.ps1](scripts/setup_private_networking.ps1), [.github/workflows/05-dataflow-deploy-ui.yml](.github/workflows/05-dataflow-deploy-ui.yml) | Implemented | UI runs a Node Express host that serves the SPA and proxies `/api/*` to the API over Regional VNet Integration; networking script provisions VNet integration, private endpoints for API + Cosmos, DNS zones, and optional public-network lockdown. |
| R21 | Customer-editable ML configuration (algorithm + hyperparameters per task, feature inclusion list, severity-to-action-path mapping) without code changes | [fabric/sql/create_ml_config_tables.sql](fabric/sql/create_ml_config_tables.sql), [fabric/notebooks/ml_config.py](fabric/notebooks/ml_config.py), [api/onelake_queries.py](api/onelake_queries.py), [api/ml_config_store.py](api/ml_config_store.py), [api/main.py](api/main.py), [src/app/services/ml-config-admin.service.ts](src/app/services/ml-config-admin.service.ts), [src/app/pages/ml-config/ml-config.page.ts](src/app/pages/ml-config/ml-config.page.ts) | Implemented | Three Delta tables under `mlcfg.*` (`ml_config_model_selection`, `ml_config_feature_engineering`, `ml_config_action_paths`) drive `ml_pipeline.py` at runtime. The `/admin/ml-config` page in the Admin Zone exposes editable tables (read-only SQL endpoint means writes stage to `api/data/ml-config-pending.json`; the next notebook run merges and clears them). |
| R22 | No hardcoded data fallbacks — UI and API must always reflect live OneLake data and surface an explicit error banner when it is unavailable | [api/main.py](api/main.py), [api/onelake_queries.py](api/onelake_queries.py), [src/app/services/integration-data.service.ts](src/app/services/integration-data.service.ts), [src/app/components/data-availability-banner/data-availability-banner.component.ts](src/app/components/data-availability-banner/data-availability-banner.component.ts), [src/app/services/data-availability.service.ts](src/app/services/data-availability.service.ts) | Implemented | API raises `503 ONELAKE_UNAVAILABLE` / `ONELAKE_TOPIC_UNAVAILABLE` instead of serving stale JSON. UI removed `getFallbackTopicData()`, the `powerBiAssets`/`feedbackLearning` mock catalogs, and the `FALLBACK_ONTOLOGY_ROWS` array. Pages now render the shared `<app-data-availability-banner>` with retry when a topic 503s. |
| R23 | Versioned ML model registry with active-version pointer, feature importance, coefficient matrix, training metrics, rolling production performance, and inference efficiency | [fabric/sql/create_ml_output_tables.sql](fabric/sql/create_ml_output_tables.sql), [fabric/notebooks/ml_pipeline.py](fabric/notebooks/ml_pipeline.py), [api/onelake_queries.py](api/onelake_queries.py), [src/app/pages/ml-performance/ml-performance.page.ts](src/app/pages/ml-performance/ml-performance.page.ts) | Implemented | Eight `mlout.*` tables (`ml_model_registry`, `ml_training_metrics`, `ml_feature_importance`, `ml_coefficient_matrix`, `ml_selected_features`, `ml_performance`, `ml_efficiency`, plus `pred_*` outputs) write per-`model_version_id` rows. The `/admin/ml-config` Model Registry tab surfaces every trained version with status chip and an Activate action (staged via `api/data/ml-config-pending.json`). |
| R24 | OneLake Tables admin page must distinguish input vs ML output vs customer-editable config vs system/operational tables | [fabric/config/onelake-table-descriptions.json](fabric/config/onelake-table-descriptions.json), [api/main.py](api/main.py), [src/app/services/integration-data.service.ts](src/app/services/integration-data.service.ts), [src/app/pages/data-sources/onelake-tables.page.ts](src/app/pages/data-sources/onelake-tables.page.ts) | Implemented | `OneLakeTableCategory = 'input' \| 'output' \| 'config' \| 'system'`. The Data Sources → OneLake Tables page provides four filter chips (Input, Output (ML), Config, System) and renders matching colored badges plus a left-border accent on `mlcfg.*` (purple) and `audit.*` (orange) cards. Catalog file is the single source of truth. |
| R25 | Separate ML **design** (drift-triggered re-training of feature engineering + algorithm selection + ensemble assembly) from ML **execution** (frequent prediction scoring against the active model version) | [api/mlops_store.py](api/mlops_store.py), [api/mlops_runner.py](api/mlops_runner.py), [api/main.py](api/main.py), [fabric/notebooks/ml_design_pipeline.py](fabric/notebooks/ml_design_pipeline.py), [fabric/notebooks/ml_prediction_pipeline.py](fabric/notebooks/ml_prediction_pipeline.py), [src/app/pages/mlops/mlops.page.ts](src/app/pages/mlops/mlops.page.ts), [src/app/pages/ml-performance/ml-performance.page.ts](src/app/pages/ml-performance/ml-performance.page.ts) | Implemented | Design entrypoint runs 7 phases (snapshot_config → feature_scan → model_selection → ensemble_assembly → stage_new_version → stage_active_pointer → done) and stages a new `model_version_id` with `status='active'`. Prediction entrypoint resolves the active version, loads joblib artifacts from `Files/ml_artifacts/{version_id}/`, and writes `mlout.pred_*` tables only — no re-training. The `/admin/mlops` Admin Operations page exposes a single-CTA progress bar with phase checklist. The `/admin/ml-performance` page shows a drift banner that deep-links to the MLOps page when accuracy degrades. |

## Architecture and Diagram Gallery
Architecture source files:
- [docs/architecture/solution-architecture.md](docs/architecture/solution-architecture.md)
- [docs/architecture/data-model.md](docs/architecture/data-model.md)
- [docs/architecture/erd-diagram.md](docs/architecture/erd-diagram.md)
- [docs/architecture/fabric-ontology.md](docs/architecture/fabric-ontology.md)
- [docs/architecture/feedback-loop.md](docs/architecture/feedback-loop.md)
- [docs/architecture/semantic-model.md](docs/architecture/semantic-model.md)
- [docs/architecture/foundry-agents-layer.md](docs/architecture/foundry-agents-layer.md)
- [docs/architecture/ui-information-architecture.md](docs/architecture/ui-information-architecture.md)
- [docs/architecture/best-practices.md](docs/architecture/best-practices.md)

### 1. Solution Logical Architecture
```mermaid
flowchart LR
  subgraph Public Zone
    UI[Ionic Angular UI<br/>Internet Accessible]
  end

  subgraph Private Data Plane
    FAB[Microsoft Fabric Workspace<br/>Lakehouse + Warehouse]
    SM[Fabric Semantic Model]
    ONT[Fabric IQ Ontology]
    MLP[Forecast + Classification + Recommender]
    FND[Azure AI Foundry Project]
    FB[SPM Feedback Table]
  end

  subgraph Azure Network
    VNET[Private VNet]
    PEF[Private Endpoints: Fabric]
    PEAI[Private Endpoint: Foundry]
    DNS[Private DNS Zones]
  end

  UI --> API[Agent/API Layer]
  API --> FND
  FND --> SM
  SM --> FAB
  FAB --> ONT
  FAB --> MLP
  API --> FB
  FB --> MLP

  VNET --> PEF
  VNET --> PEAI
  DNS --> PEF
  DNS --> PEAI
  PEF --> FAB
  PEAI --> FND
```

### 2. Data and Feedback Lifecycle
```mermaid
sequenceDiagram
  participant D as OneLake Sources
  participant F as Fabric Lakehouse/Warehouse
  participant M as ML Pipeline
  participant A as Foundry Agent Layer
  participant S as SPM

  D->>F: Ingest and curate
  F->>M: Build feature datasets
  M->>A: Publish predictions and recommendations
  A->>S: Present ranked actions with rationale
  S->>A: Approve/reject with comments
  A->>F: Persist feedback and outcomes
  F->>M: Retrain and evaluate
```

### 3. Entity Relationship Diagram
```mermaid
erDiagram
  MDM_SUPPLIER ||--o{ SCM_RPT_PURCHASE_ORDERS : fulfills
  MDM_SUPPLIER ||--o{ ECC_ZSPM_SHORTAGES : contributes_to

  ECC_MARC ||--o{ ECC_ZSPM_SHORTAGES : shortage_for
  ECC_ZMMFORECAST ||--o{ ECC_ZSPM_SHORTAGES : forecast_context
  ECC_MDTB ||--o{ ECC_ZSPM_SHORTAGES : requirement_context
  ECC_MDKP ||--o{ ECC_MDTB : planning_run

  ECC_ZPP_LPR_MCH_HEAD ||--o{ ECC_ZPP_LPR_MCH_ITEM : defines
  ECC_ZPP_LPR_MCH_ITEM ||--o{ ECC_ZPP_LPR_MCH_DETL : details
  ECC_ZPP_LPR_POM ||--o{ ECC_ZPP_LPR_MCH_ITEM : classifies
  ECC_ZPP_LPR_PRODUCT ||--o{ ECC_ZPP_LPR_MCH_ITEM : groups

  QUALITY_RPT_NCI_LEGACY ||--o{ ECC_ZSPM_SHORTAGES : quality_signal
```

### 4. Semantic Model Star
```mermaid
flowchart LR
  D1[dim_date] --> F1[fact_shortage_events]
  D2[dim_material] --> F1
  D3[dim_supplier] --> F1
  D4[dim_plant] --> F1
  D5[dim_planning_run] --> F1
```

### 5. Fabric Ontology Concept Model
The `on_part_shortages` ontology binds 20 entities to the 20 customer-provided OneLake tables and exposes 21 verifiable joins between them. The diagram below is a condensed view; see [docs/architecture/fabric-ontology.md](docs/architecture/fabric-ontology.md) and [docs/architecture/erd-diagram.md](docs/architecture/erd-diagram.md) for the full graph and property catalog.

```mermaid
flowchart LR
  subgraph Shortage
    SE[ShortageEvent<br/><small>zspm_shortages</small>]
  end
  subgraph Procurement
    PO[PurchaseOrderHeader<br/><small>ekko</small>]
    POL[PurchaseOrderLine<br/><small>rpt_purchase_orders</small>]
    SUP[Supplier<br/><small>supplier</small>]
    SAC[SupplierActionCode<br/><small>zsupp_code_mstr</small>]
  end
  subgraph Material
    MP[MaterialPlant<br/><small>marc</small>]
    MV[MaterialValuation<br/><small>mbew</small>]
    DF[DemandForecast<br/><small>zmmforecast</small>]
  end
  subgraph Planning
    MH[MrpHeader<br/><small>mdkp</small>]
    ME[MrpElement<br/><small>mdtb</small>]
    RES[Reservation<br/><small>resb</small>]
  end
  subgraph Sales
    SOI[SalesOrderItem<br/><small>vbap</small>]
  end
  subgraph Configuration
    MCH[MachineConfigHeader<br/><small>zpp_lpr_mch_head</small>]
    MCI[MachineConfigItem<br/><small>zpp_lpr_mch_item</small>]
    MCD[MachineConfigDetail<br/><small>zpp_lpr_mch_detl</small>]
    PRD[Product<br/><small>zpp_lpr_product</small>]
    POM[ProductionOperationModule<br/><small>zpp_lpr_pom</small>]
  end
  subgraph Quality
    NCI[NonConformanceRecord<br/><small>rpt_nci_legacy</small>]
    PR[ProblemReport<br/><small>zt_iplm_problem_report</small>]
    PPR[PartProblemReportLink<br/><small>zt_iplm_part_pr</small>]
  end

  SE -- forMaterial --> MP
  SE -- fromSupplier --> SUP
  SE -- againstPurchaseOrder --> PO
  SE -- forSalesOrderItem --> SOI
  SE -- againstMachineConfig --> MCH
  SE -- classifiedAs --> SAC
  MP -- hasValuation --> MV
  MP -- hasForecast --> DF
  ME -- belongsToMrpHeader --> MH
  MH -- plansMaterial --> MP
  ME -- triggersPurchaseOrder --> PO
  RES -- reservesMaterial --> MP
  MCH -- configuresSalesOrder --> SOI
  MCI -- partOfConfig --> MCH
  MCI -- forProduct --> PRD
  MCI -- usesPom --> POM
  MCD -- milestoneOfConfig --> MCH
  PPR -- aboutMaterial --> MP
  PPR -- reportsProblem --> PR
  NCI -- nonConformanceOnMaterial --> MP
  POL -- purchaseLineOfHeader --> PO
```

### 6. Foundry Private Endpoint Topology
```mermaid
flowchart LR
  UI[Angular UI] --> API[Agent API Layer]
  API --> VNET[Private VNet]
  VNET --> PEF[Private Endpoint: Foundry]
  VNET --> PED[Private Endpoints: Fabric Data]
  PEF --> FND[Foundry Project]
  PED --> FAB[Fabric OneLake + Warehouse]
  DNS[Private DNS Zones] --> PEF
  DNS --> PED
```

### 7. Agent Execution Sequence
```mermaid
sequenceDiagram
  participant U as User
  participant W as Prompt Lab
  participant A as Chat Assistant API
  participant MI as Managed Identity
  participant F as Foundry
  participant D as Fabric Semantic Data

  U->>W: Select / edit prompt
  W->>A: Execute prompt
  A->>MI: Acquire token
  MI-->>A: Access token
  A->>F: Invoke agent via private endpoint
  F->>D: Query shortage context
  D-->>F: Facts + measures
  F-->>A: Response + trace
  A-->>W: Chat answer
```

### 8. UI Information Architecture
```mermaid
flowchart TD
  NAV[App Service Base URL]
  NAV --> BIZ[Business Portal /]
  NAV --> DOCS[System Design and Documentation /docs]
  NAV --> ADMIN[Admin Operations /admin]

  BIZ --> B1[Shortages Cockpit]
  BIZ --> B2[Power BI Reports]
  BIZ --> B3[Power BI Dashboards]
  BIZ --> A1[Fabric Data Agent (preview)]
  BIZ --> A2[Recommendation Copilot (preview)]
  BIZ --> A3[Foundry Orchestration Agent]
  BIZ --> A4[Agent Prompt Lab 50]

  DOCS --> D1[Home and Architecture]
  DOCS --> D2[OneLake Tables]
  DOCS --> D3[Ontology Explorer]

  ADMIN --> O1[Data Ingestion]
  ADMIN --> O2[Feature Engineering]
  ADMIN --> O3[Model Training and Fine-Tuning]
  ADMIN --> O4[ML Performance and Drift]
  ADMIN --> O5[Predictions and Insights]
  ADMIN --> O6[Agent Orchestration]
  ADMIN --> O7[Agent Packaging]
  ADMIN --> O8[Visualization Layer]
  ADMIN --> O9[Feedback and Learning]
```

## Data Flow Sequence
1. Source data is landed in Fabric OneLake and curated in Warehouse.
2. Feature engineering creates model-ready datasets.
3. Three ML tracks run: forecasting, risk classification, action recommender.
4. Outputs are published to semantic model entities and serving topics.
5. Foundry agent layer retrieves contextual data and executes recommendation workflows.
6. SPM approvals/outcomes are persisted in feedback dataset.
7. Continuous learning retrains and re-evaluates based on accepted outcomes.

## Scale and Non-Functional Requirements
Design assumptions for large-scale enterprise deployment:
- Multi-source ingestion across ECC/MDM/CDM/SCM/ENG/Quality/Plan domains.
- Daily incremental processing with support for historical lookback windows.
- Concurrent UI usage from operations and leadership stakeholders.
- Agent execution throughput aligned to recommendation volume and shift cadence.

Recommended NFR/SLO targets:
- Data freshness SLO: curated operational datasets available within agreed ingestion window.
- Prediction latency SLO: batch scoring completes within planning-cycle deadlines.
- Agent response SLO: interactive responses within user-acceptable chat latency.
- Availability SLO: production API and UI components aligned with enterprise uptime targets.
- RTO/RPO targets: defined per environment for model artifacts, semantic model, and feedback datasets.

Quality gates:
- Schema validation for all required source contracts.
- Model performance thresholds prior to promotion.
- Smoke-test validation for all required runtime endpoints/topics.
- Deployment-stage checks for identity and private networking prerequisites.

## Machine Learning Problems and Algorithms

Implementation artifacts:
- [fabric/notebooks/ml_pipeline.py](fabric/notebooks/ml_pipeline.py) — canonical OneLake-native end-to-end pipeline (reads from `dbo.*` via Fabric SQL endpoint, writes Delta tables under `mlout.*`). Used by the scheduled training workflow (`02-dataflow-model-train.yml`) and by hand-run notebook wrappers below.
- [fabric/notebooks/ml_design_pipeline.py](fabric/notebooks/ml_design_pipeline.py) — **design** entrypoint invoked when drift breaches the threshold. Runs feature scan + algorithm selection + ensemble assembly across all three tasks and stages a new `model_version_id` with `status='active'` in `mlout.ml_model_registry`. **Does not score**. Backing API: `POST /mlops/redesign` (orchestrated by [api/mlops_runner.py](api/mlops_runner.py), state in [api/mlops_store.py](api/mlops_store.py)). UI driver: `/admin/mlops` page.
- [fabric/notebooks/ml_prediction_pipeline.py](fabric/notebooks/ml_prediction_pipeline.py) — **execution** entrypoint that runs on a frequent cadence. Resolves the active `model_version_id` from the registry, loads joblib artifacts from `Files/ml_artifacts/{version_id}/{task}__{model_id}.joblib` via `DataLakeFileSystemClient`, and writes only the `mlout.pred_*` tables. **Does not re-train**.
- [fabric/notebooks/ml_config.py](fabric/notebooks/ml_config.py) — loads the customer-editable `mlcfg.*` tables (model selection, feature inclusion, action paths) at the start of every pipeline run so retraining honors UI edits without code changes.
- [fabric/notebooks/01_forecasting_pipeline.ipynb](fabric/notebooks/01_forecasting_pipeline.ipynb), [fabric/notebooks/02_risk_classification_pipeline.ipynb](fabric/notebooks/02_risk_classification_pipeline.ipynb), [fabric/notebooks/03_action_recommender_pipeline.ipynb](fabric/notebooks/03_action_recommender_pipeline.ipynb) — Fabric notebook wrappers that delegate into `ml_pipeline.py`.
- Output tables (4 predictions + 7 ML diagnostics): `mlout.pred_shortage_risk`, `mlout.pred_action_recommendation`, `mlout.pred_demand_forecast`, `mlout.pred_shortage_insights`, plus `mlout.ml_model_registry`, `mlout.ml_training_metrics`, `mlout.ml_feature_importance`, `mlout.ml_coefficient_matrix`, `mlout.ml_selected_features`, `mlout.ml_performance`, `mlout.ml_efficiency`. Every row carries `model_version_id` so the registry's active version determines what the UI surfaces.
- Customer-editable config tables: `mlcfg.ml_config_model_selection`, `mlcfg.ml_config_feature_engineering`, `mlcfg.ml_config_action_paths`. The Admin Zone **ML Configuration** page (`/admin/ml-config`) edits these directly. Because the Fabric SQL endpoint is read-only, edits stage to `api/data/ml-config-pending.json` and `ml_config.py` merges them into Delta on the next notebook run before clearing the queue.
- All of the above tables are exposed in the **OneLake Tables** UI page (Data Sources → OneLake Tables → Input / Output / Config filter chips).

### Problem 1: Forecasting next-horizon shortage rate
Goal:
- Predict $\hat{y}_{t+1}$, the next-period shortage rate, from plant-level lag, rolling, and operational features.

Chosen approach:
- Weighted ensemble of `GradientBoostingRegressor` + `RandomForestRegressor`.

Why this was chosen:
- Tree ensembles capture non-linear effects and interactions common in supply-chain signals.
- The two models have different bias-variance behavior; weighting by validation error improves robustness over a single model.

Core formulas:
- Single-model error metrics:
$$
MAE = \frac{1}{n}\sum_{i=1}^{n}|y_i - \hat{y}_i|,\qquad
RMSE = \sqrt{\frac{1}{n}\sum_{i=1}^{n}(y_i - \hat{y}_i)^2}
$$
- Ensemble weighting used in code:
$$
w_m = \frac{1/MAE_m}{\sum_j 1/MAE_j},\qquad
\hat{y}_{ens}(x)=\sum_m w_m\hat{y}_m(x)
$$

How ensembling is implemented:
- Each regressor is tuned independently with `GridSearchCV` over time-aware CV folds (`TimeSeriesSplit`).
- Best CV MAE for each model is converted to inverse-error weight.
- `WeightedForecastEnsemble.predict()` computes weighted predictions and clips to $[0,1]$ for rate safety.

Algorithm comparison (forecasting):

| Algorithm family | Use case fit | Pros | Cons | Selection note |
|---|---|---|---|---|
| **Chosen:** Weighted ensemble (`GradientBoostingRegressor` + `RandomForestRegressor`) | Tabular, multi-driver shortage forecasting with non-linear effects | High flexibility, robust blending of bias/variance profiles, strong with mixed engineered features | Lower native temporal interpretability than pure statistical models | Best fit for plant/material/supplier feature-rich forecasting |
| `ARMA` | Stationary short-memory series | Simple and interpretable baseline | No direct seasonality; assumes stationarity | Good baseline, usually too limited for this use case |
| `ARIMA` | Trend + autocorrelation after differencing | Mature diagnostics, strong classical benchmark | Needs order tuning $(p,d,q)$, mostly univariate | Useful benchmark for univariate plant-level slices |
| `SARIMA` | Strong recurring seasonality | Explicit seasonal modeling via $(P,D,Q,s)$ | Sensitive to regime changes, expensive parameter search | Better when stable seasonality dominates drivers |
| `SARIMAX` | Seasonal series with exogenous regressors | Adds external drivers to ARIMA family | Still less scalable for large heterogeneous panel data | Candidate for segmented low-cardinality deployments |
| Decomposition (`classical`/`STL` + residual model) | Need trend/seasonality interpretability | Clear decomposition for planner explainability | Decomposition alone is not a full forecast model | Best used as preprocessing or diagnostics layer |
| `Prophet` | Business calendar effects, missing-data tolerance | Quick setup, interpretable trend/seasonality components | Can underperform in highly non-linear multivariate settings | Fast benchmark model for business-facing reporting |
| `Holt-Winters` / exponential smoothing | Smooth seasonal demand patterns | Fast, stable, interpretable smoothing behavior | Weak with rich external features and abrupt shifts | Good low-complexity baseline |
| `XGBoost`/`LightGBM`/`CatBoost` | Large tabular datasets with complex interactions | Often top-tier tabular accuracy | Extra dependencies and tuning/governance complexity | Strong alternative if dependency policy allows |
| `ElasticNet`/linear models | Mostly linear relationships, strong explainability need | Transparent and fast | Underfits non-linear operational dynamics | Use as audit baseline rather than primary model |

### Problem 2: Risk classification (binary shortage + severity)
Goal:
- Binary: predict shortage occurrence.
- Multiclass: predict severity tier.

Chosen approach:
- Two `RandomForestClassifier` models (binary and severity), each tuned with grid search.

Why this was chosen:
- Handles mixed feature types well after preprocessing.
- Stable under noisy operational features and class imbalance with class weighting.
- Good explainability through feature importance without heavy model assumptions.

Core formulas:
- Binary probability decision:
$$
\hat{y}=\mathbb{1}[P(y=1\mid x)\ge 0.5]
$$
- F1 score:
$$
F1 = \frac{2\cdot Precision \cdot Recall}{Precision + Recall}
$$
- Brier score for probability quality:
$$
BS = \frac{1}{n}\sum_{i=1}^{n}(p_i - y_i)^2
$$

Algorithm comparison (risk classification):

| Algorithm family | Use case fit | Pros | Cons | Selection note |
|---|---|---|---|---|
| **Chosen:** Dual `RandomForestClassifier` (binary + severity) | Mixed-type tabular risk prediction with imbalance | Strong non-linear modeling, stable training, good feature importance, class-weight support | Larger models, can be slower than linear models | Balanced accuracy/interpretability for current data shape |
| `LogisticRegression` / multinomial logistic | Linear-ish decision boundaries | Fast, transparent coefficients | Needs extensive feature engineering for non-linear effects | Recommended baseline for governance comparison |
| `XGBoost`/`LightGBM`/`CatBoost` classifiers | Complex tabular interactions and large data | High accuracy potential, good handling of non-linearities | Added dependencies and broader hyperparameter surface | Strong upgrade path when maximizing predictive lift |
| `SVM` | High-dimensional feature spaces | Effective margins for some datasets | Expensive at scale, weaker probability calibration by default | Better for smaller curated feature sets |
| `ExtraTreesClassifier` | Noisy tabular features | Fast ensemble training, variance reduction | Less stable probability outputs than calibrated models | Useful robustness benchmark |
| `Naive Bayes` | Sparse/independent feature assumptions | Very fast, simple baseline | Independence assumption often unrealistic | Baseline only for quick checks |
| `MLPClassifier` | Non-linear relationships with dense numeric embeddings | Captures complex patterns | Harder to tune/interpret, calibration needed | Consider if richer feature engineering is added |

### Problem 3: Prescriptive recommendation ranking
Goal:
- Recommend top actions with a risk-adjusted success score.

Chosen approach:
- Two-model decomposition:
  - Policy model: $P(action\mid context)$ using random forest classifier.
  - Outcome model: calibrated $P(success\mid context, action)$ using `CalibratedClassifierCV` (sigmoid).

Why this was chosen:
- Separates action propensity from realized effectiveness.
- Produces probabilities that are easier to govern and explain in approval workflows.

Core formulas:
- Composite action score used in code:
$$
Score(action, x)=P(action\mid x)\cdot P(success\mid x, action)
$$
- Architectural decision score (business weighting):
$$
score = 0.5 \times P(success) + 0.3 \times TimeFitness + 0.2 \times CostFitness
$$

Algorithm comparison (prescriptive recommendation):

| Algorithm family | Use case fit | Pros | Cons | Selection note |
|---|---|---|---|---|
| **Chosen:** Two-model decomposition (policy propensity + calibrated outcome success) | Action recommendation with explainable probability components | Separates action likelihood from effectiveness, supports calibration/governance | Two-model maintenance and calibration overhead | Best fit for human-in-loop approval and auditability |
| Contextual bandits / reinforcement learning | Continuous online policy optimization | Improves long-run policy via exploration/exploitation | Exploration risk, safety controls, higher governance burden | Better for mature closed-loop environments |
| Causal uplift / treatment-effect models | Estimate incremental impact of an action | Closer to causal action effect | Strong assumptions and counterfactual data requirements | High-value when intervention-effect estimation is critical |
| Learning-to-rank (LambdaMART, pairwise ranking) | Directly optimize ranking quality | Good top-k ranking performance | Needs high-quality relevance labels and ranking pipelines | Strong option once ranking labels mature |
| Discrete choice models (multinomial logit/nested logit) | Utility-based action selection | Interpretable coefficients and substitution behavior | Simpler functional assumptions can underfit | Useful explainable baseline for policy model |
| Constrained optimization (OR layer over ML scores) | Recommendation must satisfy business constraints | Enforces capacity/cost/SLA constraints explicitly | Requires robust constraint modeling and solver ops | Ideal as a post-ranking decision layer |

### Scalability and ML engineering best practices in source code
Current implementation includes the following scalable patterns:

- End-to-end sklearn `Pipeline` usage for all models to prevent train/serve skew.
- `ColumnTransformer` preprocessing with:
  - median imputation for numeric features,
  - most-frequent imputation for categorical features,
  - rare-category bucketing (`OneHotEncoder` with `handle_unknown='infrequent_if_exist'`, `min_frequency`, `max_categories`).
- Parallelized training controls:
  - configurable `--search-jobs` for `GridSearchCV`,
  - configurable `--rf-jobs` for random-forest training.
- Reusable preprocessing cache via `Pipeline(memory=...)` and CLI flags:
  - `--cache-dir` to persist cached transformations,
  - `--disable-cache` when cache is not desired.
- Time-aware validation in forecasting (`TimeSeriesSplit`) to reduce leakage risk.
- Stratified holdout validation in classification/recommendation tasks.
- Probability calibration (`CalibratedClassifierCV`) for recommendation outcome reliability.
- Feature-importance export for governance and explainability.

Useful training parameters:
- `--cv-splits` controls cross-validation fold count.
- `--search-jobs` controls hyperparameter search parallelism.
- `--rf-jobs` controls forest-level parallelism.
- `--cache-dir` and `--disable-cache` control pipeline preprocessing cache behavior.

## Semantic Model and Ontology
- TTL ontology artifact: [fabric/ontology/fabric_iq_ontology.ttl](fabric/ontology/fabric_iq_ontology.ttl)
- Ontology item source-of-truth (entities + relationships): [fabric/ontology/entities/](fabric/ontology/entities)
- Semantic model artifact: [fabric/semantic-model/fabric_iq_semantic_model.json](fabric/semantic-model/fabric_iq_semantic_model.json)

Ontology deployment behavior:
- A native Fabric **Ontology item** (preview) named `on_part_shortages` is deployed into the workspace via `scripts/deploy_fabric_ontology.py` (invoked by `fabric/deploy/deploy-fabric-components.ps1`).
- The script is idempotent: it looks up the ontology by display name and either creates it or overwrites its definition (`updateDefinition?updateMetadata=True`), so re-runs converge to the source-of-truth tree under `fabric/ontology/entities/`.
- The TTL artifact is also published as a OneLake file under `Files/deployment/ontology/` for downstream SPARQL/RDF tooling.

Fabric Ontology item contents:
- Ontology runtime context uses the active customer-contract table set (20 OneLake tables), with `ecc.zspm_shortages` as the primary event context and supplier/planning/quality enrichment from `mdm.supplier`, `scm.rpt_purchase_orders`, `ecc.marc`, `ecc.mdtb`, and `quality.rpt_nci_legacy`.
- Manual deploy: `python scripts/deploy_fabric_ontology.py --workspace <workspaceId> --lakehouse <lakehouseId>` (token sourced via Azure CLI). Add `--dry-run` to emit the assembled definition under `fabric/ontology/build/` without calling the Fabric REST API.

Canonical OneLake path format (for the TTL file):
- https://onelake.dfs.fabric.microsoft.com/{workspaceId}/{lakehouseId}/Files/deployment/ontology/fabric_iq_ontology.ttl

Semantic model coverage:
- Facts: `zspm_shortages` (shortage events)
- Dimensions: `marc` (material @ plant), `supplier`, `ekko` / `rpt_purchase_orders` (POs), `vbap` (sales lines), `zpp_lpr_mch_head` (machine configs), `zsupp_code_mstr` (disposition codes)
- Planning: `mdkp`, `mdtb`, `resb`, `zmmforecast`, `mbew`
- Quality: `rpt_nci_legacy`, `zt_iplm_problem_report`, `zt_iplm_part_pr`
- Measures: Total Shortages, Critical Shortages, Average Supply Gap, Open Quantity, Open Non-Conformances, Forecast Consumption
- Rebuild: `python scripts/build_ontology_artifacts.py` keeps the ontology, TTL, semantic-model JSON, docs, and UI catalog in lockstep with the 20-table contract.

### Ontology Word Document Export
The Ontology Explorer page (`/docs/data-sources/ontology-explorer`) ships with a **Generate Word Document** action that produces a portable `.docx` of the entire ontology directly in the browser — no API call, no server round-trip. The exported document includes:

1. **Title page** with ontology name, namespace, lakehouse, entity / relationship counts, and generation timestamp.
2. **Overview** — the catalog description.
3. **Entity Relationship Diagram** — the live ERD SVG from the page is rasterized to PNG and embedded as Figure 1.
4. **Fabric IQ screenshots** — the three reference captures from [`docs/Screenshots/Fabric IQ Ontology/`](docs/Screenshots/Fabric%20IQ%20Ontology/) (`ShortageEvent.png`, `MaterialPlant.png`, `MachineConfigHeader.png`), each captioned.
5. **Bound OneLake Tables** — entity -> source table -> domain -> description mapping for all 20 entities.
6. **Relationships** — every directed relationship with from/to entity, source table, description, and join keys.
7. **Entities and Attributes** — one section per entity with description, source-table binding, and a full field table (name, type, description) with primary-key fields flagged.

Implementation:
- Browser-side generator: [src/app/pages/data-sources/ontology-document.service.ts](src/app/pages/data-sources/ontology-document.service.ts) (uses [`docx`](https://docx.js.org/) + [`file-saver`](https://github.com/eligrey/FileSaver.js)).
- UI wiring: [src/app/pages/data-sources/ontology-explorer.page.ts](src/app/pages/data-sources/ontology-explorer.page.ts) / [.html](src/app/pages/data-sources/ontology-explorer.page.html).
- Screenshot assets exposed at runtime under `/assets/ontology-screenshots/` via the build-time copy rule in [angular.json](angular.json).
- Source of truth: [src/app/pages/data-sources/ontology-catalog.generated.ts](src/app/pages/data-sources/ontology-catalog.generated.ts) (regenerated by `scripts/build_ontology_artifacts.py`).

Output file name pattern: `fabric-iq-ontology-on_part_shortages-<utc-timestamp>.docx`.

### Users Guide Word Document Export
The Home page (`/home`) hero card ships with a **Download Users Guide (DOCX)** button that produces a portable, fully branded users guide in the browser — no API call, no server round-trip. Every page carries a right-aligned **Microsoft logo header** and a centered footer with the system name plus *“prepared by Michael Yaacoub | Sr Solution Engineer”* and live **Page X of Y** numbering. The exported document includes:

1. **Title page** with system name, tagline, and generation timestamp.
2. **Login & Authentication** — sign-in flow screenshot, role matrix (Admin / Business User / Read-Only / Auditor) and the supported authentication methods (Email + One-Time Password, Microsoft Entra ID).
3. **Business Operations** — every business-side surface (Operations Cockpit, Shortage Insights, At-Risk Parts, Supplier Health, Pipeline Health, Action Recommendations, Feedback Learning, Fabric Data Agent, Recommendation Copilot, Foundry Orchestrator, Prompt Lab, ...) with a captioned screenshot for each page.
4. **Admin Operations** — User Management, ML Configuration (Model Selection, Feature Engineering, Action Paths), Login Audit, OneLake Tables browser, and the Packaging Center.
5. **System Documentation** — Architecture diagram, Solution Dataflow, ML Algorithms tab, Ontology Explorer, Application URLs, and the bundled README/Prompts surfaces.
6. **Foundry Agents** — three captures from the Foundry portal (Fabric Data Agent skill, Foundry orchestrator project, Recommendation Copilot deployment).
7. **Fabric Items** — Fabric workspace items capture and three Ontology captures (`ShortageEvent`, `MaterialPlant`, `MachineConfigHeader`).

Implementation:
- Browser-side generator: [src/app/pages/home/user-guide.service.ts](src/app/pages/home/user-guide.service.ts) (uses [`docx`](https://docx.js.org/) `Header`/`Footer` + [`file-saver`](https://github.com/eligrey/FileSaver.js)).
- UI wiring: [src/app/pages/home/home.page.ts](src/app/pages/home/home.page.ts) / [.html](src/app/pages/home/home.page.html) / [.scss](src/app/pages/home/home.page.scss).
- Screenshot assets exposed at runtime under `/assets/docs-screenshots/` via the build-time copy rule in [angular.json](angular.json); Microsoft logo at `/assets/images/microsoft-logo.png`.
- Page numbers rendered via `docx` `PageNumber.CURRENT` / `PageNumber.TOTAL_PAGES` field codes (Word recomputes them on open).

Output file name pattern: `fabric-iq-user-guide-<utc-timestamp>.docx`.

## AI Agents Layer (Foundry)
Foundry project endpoint (live):
- `https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default`

Fabric Data Agent direct skill URL (Power BI AI Skills):
- `https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/aiskills/2ec6cb5e-2f5c-44e7-9c0d-a113cb372741?experience=power-bi`

This endpoint targets the Azure AI Foundry account **`002-ai-poc-private`** in resource group **`ai-myaacoub`** (subscription `02b3a05e-eb19-4ed3-a8fa-d8a98ec1c4ec`, region `eastus2`), accessed via private endpoint **`ai-eus2-ple`** in VNet **`vnet-eus2-001`**. The previous endpoint host `002-ai-poc-mha2.services.ai.azure.com` has been retired; all UI/API/workflow configuration now points to `002-ai-poc-private.services.ai.azure.com`.

Design:
- Authentication mode: managed identity
- Foundry access path: private endpoint only
- Public network access for Foundry project: disabled
- UI prompt lab executes through chat assistant API endpoint

### Agent Inventory

| Agent | Tool Key | Status | UI Page | Description |
|---|---|---|---|---|
| Fabric Data Agent | `fabric-data-agent` | Live | `/fabric-data-agent` | Natural language OneLake queries, shortage summarization, ontology-aware briefings. Includes direct launch link to the Power BI AI Skill. |
| Recommendation Copilot | `chat-assistant` | Live (preview) | `/recommendation-copilot` | AI-ranked mitigation actions, conversational SPM approval workflow, feedback loop |
| Foundry Orchestration Agent | `foundry-orchestrator` | Live | `/ai-agents` | Multi-step shortage response, escalation drafting, mitigation path comparison |
| Shortage Assistant (Floating Chat) | `chat-assistant` | Live | All business pages (bottom-right) | Global Q&A companion for shortage operators |

UI integration:
- Foundry overview page: [src/app/pages/ai-agents/ai-agents.page.ts](src/app/pages/ai-agents/ai-agents.page.ts)
- Fabric Data Agent page (live console): [src/app/pages/fabric-data-agent/fabric-data-agent.page.ts](src/app/pages/fabric-data-agent/fabric-data-agent.page.ts)
- Recommendation Copilot page (live console + roadmap): [src/app/pages/recommendation-copilot/recommendation-copilot.page.ts](src/app/pages/recommendation-copilot/recommendation-copilot.page.ts)
- Prompt lab page (50 prompts, copy/edit/execute/history, push-to-chat): [src/app/pages/prompts/prompts.page.ts](src/app/pages/prompts/prompts.page.ts)
- Prompt dataset: [src/assets/data/fabric-agent-prompts.json](src/assets/data/fabric-agent-prompts.json)
- Reusable inline chat console: [src/app/components/agent-chat-console/agent-chat-console.component.ts](src/app/components/agent-chat-console/agent-chat-console.component.ts)
- Floating chat assistant: [src/app/components/floating-chat/floating-chat.component.ts](src/app/components/floating-chat/floating-chat.component.ts)
- Agent chat client service: [src/app/services/agent-chat.service.ts](src/app/services/agent-chat.service.ts)
- Cross-component chat bus: [src/app/services/chat-bus.service.ts](src/app/services/chat-bus.service.ts)

Agent interaction model:
- Prompt lab supports load, edit, copy, execute, history — and now **Try in Chat** (pushes the prompt into the floating chat assistant and auto-sends).
- API call includes prompt, optional session identifier, model metadata, auth mode, and a `tool` key that selects the system prompt persona.
- Response contract includes assistant output with optional session and trace identifiers and the `tool` echo.

Private endpoint policy for Foundry:
- Foundry traffic is routed through private endpoint and private DNS resolution.
- Public network access to Foundry is disabled in runtime posture.
- Deployment checks validate Foundry private endpoint and DNS resource presence before promotion.

## AI Agents in Business Operations

The business operations subsite hosts three production agent surfaces plus a floating chat companion. All three are backed by a single Azure AI Foundry deployment; each surface steers the model with a domain-specific system prompt selected by the `tool` key in `POST /api/agents/chat`.

### Surfaces

1. **Fabric Data Agent** (`/fabric-data-agent`) — live chat console for natural-language access to Microsoft Fabric OneLake. Uses `tool: "fabric-data-agent"`. The page now includes 12 quick-start prompts and a direct **Open Fabric AI Skill** link that opens the managed Power BI AI Skill URL in a new tab.
2. **Foundry Orchestration Agent** (`/ai-agents`) — live chat console for multi-step shortage response coordination, escalation drafting, and mitigation path comparison. Uses `tool: "foundry-orchestrator"`.
3. **Agent Prompt Lab** (`/prompts`) — 50 curated shortage intelligence prompts organized into 4 categories (Source Data, Reports/Dashboards, Prediction/Prescriptive, Feedback/Continuous Learning). Each prompt card now exposes **Load**, **Copy**, and **Try in Chat** buttons. **Try in Chat** opens the floating chat assistant, sets the prompt, and auto-sends.
4. **Floating Chat Assistant** — a persistent launcher in the bottom-right corner of every business-operations screen (only rendered when `siteMode === 'business'`). Click to expand into a 420x640 panel that supports tool switching (Shortage Assistant / Fabric Data Agent / Foundry Orchestrator), chat history (25 turns), copy-response, and per-turn thumbs up / thumbs down feedback with an optional comment.

### Feedback Loop

Every agent response — in either the inline consoles or the floating chat — has a thumbs up / thumbs down control. Choosing one reveals an optional comment box; submitting calls `POST /api/agents/feedback` which appends a row to `api/data/agent-feedback-store.json` (capped at 2000 rows). Operators can retrieve the latest 200 entries via `GET /api/agents/feedback?tool=<tool>&rating=<rating>` for analysis or fine-tuning datasets.

### API Contract

`POST /api/agents/chat`

```jsonc
// request
{
  "prompt": "List the top 5 open shortages by impact and root cause.",
  "sessionId": "optional-uuid",
  "provider": "foundry",
  "modelDeployment": "gpt-4.1-shortages",
  "projectEndpoint": "https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default",
  "authMode": "managed_identity",
  "tool": "fabric-data-agent"   // optional; defaults to "chat-assistant"
}

// response
{
  "response": "<assistant text>",
  "sessionId": "uuid",
  "traceId": "trace-id",
  "tool": "fabric-data-agent",
  "source": "api"               // or "fallback" if Foundry call failed
}
```

`POST /api/agents/feedback`

```jsonc
// request
{
  "rating": "up" | "down",
  "prompt": "<prompt text>",
  "response": "<response text>",
  "tool": "fabric-data-agent",
  "sessionId": "uuid",
  "traceId": "trace-id",
  "comments": "Optional reviewer comment",
  "surface": "fabric-data-agent-page" | "floating-chat" | "agent-lab"
}

// response — 200 OK; persisted to api/data/agent-feedback-store.json
```

### Deploy Automation

The API deploy workflow ([.github/workflows/04-dataflow-deploy-api.yml](.github/workflows/04-dataflow-deploy-api.yml)) now pushes the Foundry endpoint and model deployment as App Settings on every run:

| Setting | Source | Default |
|---|---|---|
| `FOUNDRY_PROJECT_ENDPOINT` | GitHub Actions variable (optional) | `https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default` |
| `FOUNDRY_MODEL_DEPLOYMENT` | GitHub Actions variable (optional) | `gpt-4.1-shortages` |

RBAC requirement — the API web app's managed identity must hold **Cognitive Services OpenAI User** on the Foundry resource. Without it, `/agents/chat` responds with a fallback message and `source: "fallback"` in the response payload.

Foundry provisioning note:
- Hosted prompt-agent creation is automated when the Foundry project endpoint follows `https://{account}.services.ai.azure.com/api/projects/{project}` and the account name satisfies Azure naming rules (starts with a letter).
- If endpoint validation rejects the configured endpoint string, UI agent pages still operate through the `/agents/chat` fallback path with explicit diagnostic messaging so operators do not see unhandled runtime errors.

Direct REST provisioning workflow (MCP-bypass):
- Script: [scripts/provision_foundry_agents.ps1](scripts/provision_foundry_agents.ps1)
- Workflow: [.github/workflows/10-dataflow-provision-foundry-agents-rest.yml](.github/workflows/10-dataflow-provision-foundry-agents-rest.yml)
- Target agents: `fabric-data-agent`, `foundry-orchestrator`, `chat-assistant`
- Behavior: idempotent create-if-missing provisioning. The script first probes each agent and skips mutation when it already exists; if missing, it acquires an AAD token via Azure CLI and upserts over REST (PUT/PATCH/POST across multiple preview API versions) for maximum compatibility.

Admin health/status endpoint:
- `GET /agents/status` (admin-protected) returns:
  - Foundry endpoint reachability
  - model deployment configured status
  - auth mode validity and credential readiness
  - issue list and timestamp

## Service URLs and Swagger
Current service endpoints (from runtime config):

| Service | URL |
|---|---|
| UI Base URL | https://fabriciq-shortages-ui-b3.azurewebsites.net |
| UI Business Portal | https://fabriciq-shortages-ui-b3.azurewebsites.net/ |
| UI System Design & Documentation Portal | https://fabriciq-shortages-ui-b3.azurewebsites.net/docs |
| UI Admin Portal | https://fabriciq-shortages-ui-b3.azurewebsites.net/admin |
| API Base URL | https://fabriciq-shortages-api-b3.azurewebsites.net |
| API Chat Assistant | https://fabriciq-shortages-api-b3.azurewebsites.net/agents/chat |
| API Prompts | https://fabriciq-shortages-api-b3.azurewebsites.net/data-agents/prompts |
| API Lakehouse Query | https://fabriciq-shortages-api-b3.azurewebsites.net/lakehouse/query |
| API OneLake Tables | https://fabriciq-shortages-api-b3.azurewebsites.net/onelake/tables |
| API OneLake Table Rows | https://fabriciq-shortages-api-b3.azurewebsites.net/onelake/tables/{tableName}/rows?page=1&pageSize=25 |
| API OneLake CSV Download | https://fabriciq-shortages-api-b3.azurewebsites.net/onelake/tables/{tableName}/download |
| API OneLake CSV Import | https://fabriciq-shortages-api-b3.azurewebsites.net/onelake/tables/{tableName}/import |
| Foundry Project | https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default |
| Swagger UI | https://fabriciq-shortages-api-b3.azurewebsites.net/docs |
| OpenAPI JSON | https://fabriciq-shortages-api-b3.azurewebsites.net/openapi.json |

Swagger/OpenAPI configuration:
- Swagger UI: `/docs`
- ReDoc: `/redoc`
- OpenAPI spec: `/openapi.json`
- FastAPI implementation: [api/main.py](api/main.py)
- API setup notes: [api/README.md](api/README.md)

## OneLake Source Tables
Canonical catalog of the **20 source tables** (all sourced from `SILK Prod`) that seed the Fabric IQ shortages pipeline. Descriptions are loaded from the single config file [fabric/config/onelake-table-descriptions.json](fabric/config/onelake-table-descriptions.json) and consumed by:

- the OneLake API: [api/main.py](api/main.py) -> `GET /onelake/tables` (per-table `description`, `sourceDomain`, `dataSource`)
- the UI page: [src/app/pages/data-sources/onelake-tables.page.ts](src/app/pages/data-sources/onelake-tables.page.ts) (rendered as cards with source-domain badges)
- this README (manually curated to mirror the same file)

### SAP ECC (15 tables)
| # | Table | Description |
|---|-------|-------------|
| 1 | `ecc.zspm_shortages` | Shortage records — primary input that seeds the whole pipeline. |
| 2 | `ecc.mdkp` | MRP run header (snapshot metadata for each planning run). |
| 3 | `ecc.mdtb` | MRP run line items — supply and demand elements. |
| 4 | `ecc.zmmforecast` | Material forecast / planned demand. |
| 5 | `ecc.marc` | Material plant master — per-plant material attributes. |
| 6 | `ecc.mbew` | Material valuation / standard cost data. |
| 7 | `ecc.ekko` | Purchase order headers. |
| 8 | `ecc.resb` | Reservations / dependent requirements (BOM allocations). |
| 9 | `ecc.vbap` | Sales order line items — downstream customer demand. |
| 10 | `ecc.zsupp_code_mstr` | Supplier code master (Lam-internal supplier classification). |
| 11 | `ecc.zpp_lpr_mch_head` | Production order header (machine / work-center routing). |
| 12 | `ecc.zpp_lpr_mch_detl` | Production order detail rows. |
| 13 | `ecc.zpp_lpr_mch_item` | Production order item-level data. |
| 14 | `ecc.zpp_lpr_pom` | Production order operations (routing steps). |
| 15 | `ecc.zpp_lpr_product` | Product master metadata used by production planning. |

### Supply Chain Reporting (1 table)
| # | Table | Description |
|---|-------|-------------|
| 16 | `scm.rpt_purchase_orders` | Reporting view of POs with supplier comms, confirmed dates and qty — the "communications" the Triage Agent actually classifies. |

### Master Data Management (1 table)
| # | Table | Description |
|---|-------|-------------|
| 17 | `mdm.supplier` | Supplier master (names, contacts, status, identifiers). |

### Quality (1 table)
| # | Table | Description |
|---|-------|-------------|
| 18 | `quality.rpt_nci_legacy` | Non-conformance incident reports from the legacy NCR system. |

### Engineering / IPLM (2 tables)
| # | Table | Description |
|---|-------|-------------|
| 19 | `eng.zt_iplm_problem_report` | Engineering problem reports — drives "sub-tier issue" routing. |
| 20 | `eng.zt_iplm_part_pr` | Part-to-problem-report linkage table. |

### System / Operational Tables (1 table)
The lakehouse also hosts operational tables that are written by the API runtime (not the customer contract). They surface in Data Sources → OneLake Tables under the **System** filter chip with an orange `System` badge.

| # | Table | Description |
|---|-------|-------------|
| 21 | `audit.login_audit_log` | Append-only sign-in audit log — one row per email / OTP request / OTP verify / Entra sign-in / allowlist-deny step with a success or failure outcome. Powers the **Admin Operations → Login Audit** dashboard ([src/app/pages/admin/login-audit.page.ts](src/app/pages/admin/login-audit.page.ts), App Owner only). Records are written by [api/audit_store.py](api/audit_store.py) and primarily persisted to the ring buffer at `api/data/login-audit-log.json`. When `FABRIC_AUDIT_ONELAKE_ENABLED=1` plus `FABRIC_AUDIT_WORKSPACE_ID` and `FABRIC_AUDIT_LAKEHOUSE_ID` are set on the API app, events are also mirrored as Delta append writes to this OneLake table. Schema: `eventId`, `eventType`, `occurredAtUtc`, `email`, `provider`, `success`, `message`, `clientIp`, `userAgent`, `sessionHint` (see [fabric/sql/create_audit_tables.sql](fabric/sql/create_audit_tables.sql)). |

> **Provisioning the audit table.** The OneLake mirror auto-creates on the first successful flush, but to make the table visible in the UI immediately (and to fail fast if Fabric Workspace Member permissions are missing), run the idempotent provisioner once per workspace:
>
> ```powershell
> $env:FABRIC_AUDIT_WORKSPACE_ID = "<workspace-guid>"
> $env:FABRIC_AUDIT_LAKEHOUSE_ID = "<lakehouse-guid>"
> python scripts/ensure_audit_table.py
> ```
>
> Requires `pip install deltalake pyarrow azure-identity` in the local Python env and an Azure CLI / managed identity login that holds the **Fabric Workspace Member** role on the target workspace.

> To update a description, edit only [fabric/config/onelake-table-descriptions.json](fabric/config/onelake-table-descriptions.json). The API hot-reloads on file-mtime change; the UI picks it up at the next build via the Angular asset glob defined in [angular.json](angular.json).

Runtime table discovery behavior:
- API OneLake endpoints resolve table files from both `fabric/output/objects` and `output/objects` (first existing path wins).
- If CSV artifacts are unavailable, table cards still render from the canonical catalog in [fabric/config/onelake-table-descriptions.json](fabric/config/onelake-table-descriptions.json) so the OneLake Tables page is not limited to a tiny fallback set.

### Customer Contract Sync and Lakehouse Reset

Customer-shared artifacts under [docs/customer-requirements](docs/customer-requirements) are now treated as the primary schema contract for lakehouse rebuild operations:

- `Data.docx` (authoritative table naming signal)
- `Tables.txt` (table descriptions)
- `stellaris_synthetic/*.csv` (customer sample data and column definitions)

Execute the customer contract sync locally before any lakehouse reload:

```powershell
python scripts/sync_customer_contract.py
```

The sync regenerates:

- [fabric/config/onelake-table-descriptions.json](fabric/config/onelake-table-descriptions.json)
- [fabric/output/objects/object_generation_manifest.json](fabric/output/objects/object_generation_manifest.json)
- staged table CSVs in [fabric/output/objects](fabric/output/objects)
- summary report [docs/customer-requirements/CUSTOMER_CONTRACT_SYNC.md](docs/customer-requirements/CUSTOMER_CONTRACT_SYNC.md)

To wipe and rebuild a target Fabric lakehouse from the generated contract:

```powershell
./fabric/deploy/reset-lakehouse-from-contract.ps1 \
  -LakehouseUrl "https://app.powerbi.com/groups/<workspaceId>/lakehouses/<lakehouseId>?ctid=<tenantId>&experience=power-bi"
```

Notes:

- Script behavior is destructive by design: attempts to delete all current lakehouse tables before reload.
- Strict policy is enforced: only 20 customer CSV-backed tables are allowed, and synthetic/generated data is disabled.
- Reload source path is `Files/deployment/output/objects/<table>.csv`; run Fabric component deployment first when refreshing OneLake Files content.

## Data Contracts and Topic Model
The UI and orchestration pages are topic-driven through API contracts.

Core endpoint contracts:
- `shortageSignals`: shortage prediction and recommendation results.
- `shortageFeedback`: SPM decisions and outcome updates.
- `dataAgentPrompts`: curated prompt catalog.
- `chatAssistant`: Foundry-backed conversational execution endpoint.
- `lakehouseQuery`: topic-based retrieval for dataflow and analytics views.
- `onelake/tables`: table catalog endpoint for OneLake cards (row count, schema, metadata).
- `onelake/tables/{tableName}/rows`: paginated drill-through dataset retrieval.
- `onelake/tables/{tableName}/download`: CSV export for selected table.
- `onelake/tables/{tableName}/import`: CSV replace/append ingestion (append ignores duplicate existing records).

Core topics powering the experience:
- `dataflowSteps`, `mlProblems`
- `ingestionVolume`, `ingestionQuality`
- `featureImportance`, `coefficientMatrix`, `selectedFeatures`
- `trainingMetrics`, `mlPerformance`, `mlEfficiency`, `predictionsInsights`
- `agentStages`, `feedbackLearning`
- `powerBiAssets`, `recentFeedback`

Operations cockpit topics (new — see the Shortages Operations Cockpit page):
- `shortageKpi` — 8 KPI tiles (open shortages, at-risk 24h, MTTR, supplier OTD, approval rate, action queue, AI value-capture, line-down avoidance) with delta, polarity, target, and format hints for client formatting.
- `shortageSeverity` — distribution by severity tier with color and SLA hours.
- `shortagesByPlant` — open / at-risk / resolved-7d per plant for stacked breakdown.
- `shortageTrend` — 14-week rolling trend of open, at-risk, resolved, and forecast horizon.
- `topAtRiskParts` — top at-risk parts with risk score, forecast rate, lead time, on-hand days, recommended path, and impact USD.
- `supplierHealth` — per-supplier OTD, quality, open shortages, lead time, and `healthy|watch|critical` risk band.
- `actionMixQueue` — queued/approved/rejected/success-rate per remediation Path (A/B/C/D).
- `pipelineHealth` — IT-facing per-stage SLA, last run, status, latency, and freshness (e.g. ingestion, feature build, training, recommender scoring, agent orchestration).

Contract design rules:
- Version topic payloads without breaking existing consumers.
- Keep schema evolution backward compatible when possible.
- Treat null/empty payloads as valid operational states and surface clear UX messaging.

## UI Pages and Navigation
The UI is separated into three subsites under the same application service and base domain, each with its own left-side menu.

### UI Site Map (route + access section)

```
/
├─ Business & Operations (section: business)
│  ├─ /shortages-cockpit
│  ├─ /shortages-top-at-risk
│  ├─ /shortages-by-severity
│  ├─ /shortages-action-queue
│  ├─ /shortages-by-plant
│  ├─ /shortages-supplier-health
│  ├─ /powerbi-reports
│  ├─ /powerbi-dashboards
│  ├─ /powerbi-predictions
│  ├─ /powerbi-feedback
│  ├─ /ai-agents
│  ├─ /fabric-data-agent
│  └─ /recommendation-copilot
├─ System Design & Documentation (section: docs)
│  ├─ /docs/home
│  ├─ /docs/data-sources/onelake-tables
│  ├─ /docs/data-sources/ontology-explorer
│  └─ /prompts
└─ Admin Operations (section: admin)
   ├─ /admin/data-ingestion
   ├─ /admin/feature-engineering
   ├─ /admin/model-training
   ├─ /admin/ml-performance
   ├─ /admin/ml-config
   ├─ /admin/predictions-insights
   ├─ /admin/agent-orchestration
   ├─ /admin/packaging
   ├─ /admin/visualization-layer
   ├─ /admin/feedback-learning
   ├─ /admin/users (requires sections: admin + users_admin)
   └─ /admin/login-audit (App Owner only — login & site-visit audit log)
```

### Business Portal (`/`)
The Business & Operations subsite is split into priority-driven views so SBMs and planners do not need to vertically scroll a single mega-dashboard. Each page has cross-links to its siblings in the same group.

- **Business & Operations**
  - **Shortages Cockpit (overview)** — `/shortages-cockpit` — KPI strip, severity mix, 13-week trend
  - **Top At-Risk Parts** — `/shortages-top-at-risk` — Critical / Watch / Monitor bands, top-10 by USD impact, full parts detail table
  - **Shortages by Severity** — `/shortages-by-severity` — severity distribution and SLA risk segmentation
  - **AI Action Queue** — `/shortages-action-queue` — Path distribution (expedite, substitute, transfer, escalate), 7-day throughput, success rate per path
  - **Shortages by Plant** — `/shortages-by-plant` — Open / At-risk / Resolved per plant, exposure share donut, per-plant table
  - **Supplier Health** — `/shortages-supplier-health` — OTD by supplier (colored by risk band), risk-band mix, supplier scorecard table
- **Power BI**
  - **Fabric Reports** — `/powerbi-reports` — Power BI / Fabric REPORTS only (inline previews + Open in Fabric)
  - **Fabric Dashboards** — `/powerbi-dashboards` — Power BI / Fabric DASHBOARDS only
  - **Predictions & Recommendations** — `/powerbi-predictions` — Predictions feed table, top-10 by impact, recommendation mix
  - **Feedback Learning** — `/powerbi-feedback` — Weekly precision / recall / approval line chart and detail table
- **AI Agents**
  - **Fabric Data Agent** — `/fabric-data-agent` *(live console)*
  - **Recommendation Copilot** — `/recommendation-copilot` *(live preview console)*
  - **Foundry Orchestration Agent** — `/ai-agents` *(live console)*
  - **Agent Prompt Lab (50 prompts)** — `/prompts` *(docs-scoped route)*

#### MVP Objectives & Persona Coverage

The Business Portal was scoped against the three Lam-defined MVP objectives:

1. **Shortage severity prediction** for all active shortages 8 weeks to launch with a likelihood-to-persist through to launch — lets Lam teams focus only on high-risk shortages.
2. **Resolution-likelihood prediction** per shortage-clearing event (expedite, substitute, transfer, escalate, alternate source) — lets Lam teams pick the path most likely to clear each shortage.
3. **Agentic actioning** — a set of agents that can automate or assist the chosen mitigation path.

The four Lam personas observed today are: **Factory Support**, **SBM / Procurement**, **Network Planners**, **Order Fulfillment**, plus **Operations Leadership** consuming roll-ups.

| Page | Primary persona(s) | MVP objective served | Replaces / removes |
| --- | --- | --- | --- |
| Shortages Cockpit (overview) | All 5 roles | Unified shortage signal across all three MVPs | Daily MAST/HTL spreadsheet roll-up |
| Top At-Risk Parts | Factory Support, SBM | **MVP-1** Severity prediction (8-wk to launch, likelihood-to-persist) | Hand-marked Excel triage in HTL |
| AI Action Queue | SBM, Network Planners, Order Fulfillment | **MVP-2** Resolution likelihood per clearing event + **MVP-3** Agent automation | Verbal HTL decisions on which path to try |
| Shortages by Plant | Network Planners, Factory Support | **MVP-1** Severity prediction at plant scope | Plant-by-plant Kinaxis triage outside HTL |
| Supplier Health | SBM / Procurement | **MVP-2** Resolution likelihood (supplier-side path) | One-off supplier outreach + dashboard checks |
| Fabric Reports | Order Fulfillment, Analysts | All three (tabular / paginated detail) | Manual report stitching |
| Fabric Dashboards | Operations Leadership, SBM | **MVP-1** + **MVP-2** (visual roll-ups) | Static PowerPoint for Friday exec review |
| Predictions & Recommendations | Network Planners, SBM, ML team | **MVP-1** + **MVP-2** combined feed | Spreadsheet-based prioritization |
| Feedback Learning | ML / Data Science, Leadership | Continuous learning loop on all three MVPs | No closed loop today |
| Fabric Data Agent | All roles | **MVP-3** NL queries on OneLake | Ad-hoc analyst SQL requests |
| Recommendation Copilot | SBM, Factory Support | **MVP-3** Conversational mitigation approval | Email/chat approval threads |
| Foundry Orchestration Agent | All roles | **MVP-3** Multi-step automated execution | Manual ticket creation per mitigation step |

Every Business Portal page renders this context inline (the **"For:"** chips and MVP objective tags directly under the page title) so the operator never has to consult external docs to understand who the report is for or which MVP goal it serves.

### System Design and Documentation Portal (`/docs`)
- **Home & Architecture** (architecture, solution dataflow, and machine learning algorithm tabs)
- **OneLake Tables** (technical data catalog and drill-through)
- **Ontology Explorer** (ontology entities and relationships, plus one-click **Generate Word Document** export — see [Ontology Word Document Export](#ontology-word-document-export))

### Admin Operations Portal (`/admin`)
- **Data Ingestion**
- **Feature Engineering**
- **Model Training** (including reruns/fine-tuning workflows)
- **ML Performance & Efficiency** (model performance and drift monitoring)
- **ML Configuration**
- **Predictions & Insights**
- **Agent Orchestration**
- **Agent Packaging**
- **Visualization Layer**
- **Feedback & Learning**
- **Login Audit & Site Visits** *(App Owner only)* — records every step of the
  sign-in flow (email entered, OTP requested, OTP verified, Entra ID sign-in,
  allow-list denials) with a success/failure outcome plus client IP and user
  agent. Renders a Successful-vs-Failed doughnut, a daily site-visits bar
  chart, and a paginated, filterable audit table. Backed by
  `api/data/login-audit-log.json` and, when `FABRIC_AUDIT_ONELAKE_ENABLED=1`
  plus `FABRIC_AUDIT_WORKSPACE_ID`/`FABRIC_AUDIT_LAKEHOUSE_ID` are set,
  mirrored to the OneLake Delta table `dbo.login_audit_log` via the API's
  system-assigned managed identity.

### No-data diagnostics (UI reports/charts)
Primary causes for empty visualization/report pages:
- API responses blocked by browser CORS when UI and API hosts differ.
- API endpoint connectivity issues returning empty arrays.
- Minimal/placeholder report assets with no bound visuals.

Mitigations implemented:
- FastAPI CORS middleware now allows local/dev UI origins plus configured public UI origin.
- Integration service now includes fallback data for key chart/report topics when API payloads are empty.
- Workflow 03 now validates report/dashboard artifacts and source OneLake CSV object presence before deploy.

## Configuration Files
1. [fabric/config/runtime.config.json](fabric/config/runtime.config.json)
- runtime targets for Fabric, networking, training, and Foundry agent layer
- includes Foundry project endpoint, managed identity auth mode, private endpoint requirement, and public network disable flag

2. [src/config/app-config.json](src/config/app-config.json)
- UI runtime contract
- includes endpoint maps, topic maps, chat assistant endpoint, and Foundry metadata used by agent pages

3. [src/config/profiles/local.app-config.json](src/config/profiles/local.app-config.json)
4. [src/config/profiles/dev.app-config.json](src/config/profiles/dev.app-config.json)
5. [src/config/profiles/prod.app-config.json](src/config/profiles/prod.app-config.json)
- environment profiles with base URL wiring for local and deployed API/UI targets
- synchronized through [scripts/sync_fabric_ui_config.py](scripts/sync_fabric_ui_config.py)

3. [deployments/config/deployment.target.json](deployments/config/deployment.target.json)
- deployment-time environment mapping

4. [fabric/config/onelake-table-descriptions.json](fabric/config/onelake-table-descriptions.json)
- canonical OneLake table catalog (per-table description, source domain, data source, category)
- shared by the API (`/onelake/tables`) and the OneLake Tables UI page via Angular asset glob
- single source of truth for the 20 source tables from `SILK Prod` plus derived/output tables

Config-only onboarding policy:
- onboard customer by updating config values and loading customer OneLake data
- no hardcoded tenant values in source code

Configuration governance:
- Keep environment overlays separated (dev/test/prod) with explicit promotion controls.
- Validate config schema in CI before deployment workflows run.
- Restrict production config changes to approved pipeline paths.

## MLOps and Continuous Learning Lifecycle

### Design vs execution split
The pipeline is intentionally split into two entrypoints that run on very different cadences:

| Phase | Entrypoint | Cadence | What it does | What it does *not* do |
|---|---|---|---|---|
| **Design** | [fabric/notebooks/ml_design_pipeline.py](fabric/notebooks/ml_design_pipeline.py) | Drift-triggered (banner on `/admin/ml-performance` → CTA on `/admin/mlops`) | Snapshot config → feature scan → algorithm selection → ensemble assembly → stage new `model_version_id` with `status='active'` in `mlout.ml_model_registry` (and persist `.joblib` artifacts under `Files/ml_artifacts/{version_id}/`) | Score new rows. Touch `mlout.pred_*` tables. |
| **Execution** | [fabric/notebooks/ml_prediction_pipeline.py](fabric/notebooks/ml_prediction_pipeline.py) | Frequent (scheduled / on-demand) | Resolve the active `model_version_id`, load joblib artifacts, rebuild ensembles, write `mlout.pred_shortage_risk`, `mlout.pred_demand_forecast`, `mlout.pred_action_recommendation`, `mlout.pred_shortage_insights` | Retrain. Rank algorithms. Re-scan features. Mutate the registry. |

API contract (admin-only, gated by `Depends(require_admin)`):
- `GET /mlops/drift-status` — feeds the drift banner on `/admin/ml-performance` and the snapshot card on `/admin/mlops`.
- `POST /mlops/redesign` — starts a design job (idempotent; returns the in-flight `jobId` if one is already running).
- `GET /mlops/jobs/{jobId}` — phase-by-phase status used by the progress bar.
- `GET /mlops/latest` and `GET /mlops/jobs?limit=N` — recent history.

Implementation modules:
- [api/mlops_store.py](api/mlops_store.py) — phase tuple and durable job state.
- [api/mlops_runner.py](api/mlops_runner.py) — single-flight background orchestrator (skips re-entry if a job is already running).
- [src/app/pages/mlops/mlops.page.ts](src/app/pages/mlops/mlops.page.ts) — single-CTA progress page (no input forms; design intentionally read-only-with-one-button).

### Training and evaluation flow
1. Build feature snapshots from curated OneLake/Warehouse sources.
2. Train forecasting, classification, and recommendation models.
3. Generate metrics and artifact manifests.
4. Compare against acceptance thresholds and prior baseline.
5. Promote only when gates pass.
6. Feed SPM outcomes into retraining windows.

Recommended governance controls:
- Track model version, training data window, and config hash per run.
- Store metrics for trend-based performance drift detection.
- Separate shadow validation from production promotion for critical updates.
- Require sign-off for threshold or policy weight changes.

### MLOps Architecture for this Use Case
```mermaid
flowchart LR
  SRC[OneLake and Warehouse Data] --> FEAT[Feature Engineering]
  FEAT --> TRAIN[Training Pipelines]
  TRAIN --> VAL[Validation and Threshold Gates]
  VAL --> REG[Model and Metrics Artifacts]
  REG --> DEPLOY[Promotion and Deployment Workflows]
  DEPLOY --> SCORE[Batch and API Scoring]
  SCORE --> AGENT[Foundry Agent Orchestration]
  AGENT --> SPM[SPM Approval and Outcomes]
  SPM --> FB[Feedback Dataset]
  FB --> DRIFT[Drift and Quality Monitoring]
  DRIFT --> RETRAIN[Scheduled and Event Retraining]
  RETRAIN --> TRAIN
```

MLOps application details:
- Continuous evaluation uses both model metrics and operational KPIs.
- Feedback-approved outcomes are treated as high-trust retraining signals.
- Retraining cadence can be schedule-based and event-triggered by drift.
- Promotion is blocked when target thresholds are not met.

## Deployment and Workflows
Numbered workflows align to the dataflow sequence. Each row links to the workflow source under [.github/workflows](.github/workflows) and lists what triggers it and what it produces.

> 📘 **For a step-by-step customer deployment**, see [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md). It walks the full path from empty subscription → deployment VM → resource group → Fabric capacity → Foundry → networking → Cosmos → App Service → Entra → GitHub secrets/RBAC → workflow execution → data load, with a milestone test case after every module.

| # | Workflow | Purpose | Triggers | Onboarding tag |
|---|---|---|---|---|
| 00 | [00-contract-validate.yml](.github/workflows/00-contract-validate.yml) | Validate PBIX/dashboard contracts and linked-report metadata before they reach `main`. Gate-only; no deploy. | `pull_request` on `fabric/reports/**`, `fabric/dashboards/**`, `fabric/config/**` | `[CUSTOMER-SAFE]` |
| 01 | [01-dataflow-validate.yml](.github/workflows/01-dataflow-validate.yml) | Pre-deploy validation: lint, type-check, config + contract checks across `api/`, `src/`, `fabric/`, `scripts/`. | `pull_request`, `push` to `main`, `workflow_dispatch` | `[CUSTOMER-SAFE]` |
| 02 | [02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml) | Train the three ML tracks (forecasting, risk classification, action recommender) and write `mlout.*` Delta tables to OneLake. Supports local `dry_run` snapshot. | `workflow_dispatch`, `workflow_call`, `push` to `main` | `[NON-CUSTOMER/DEMO or controlled customer ML retrain]` |
| 03 | [03-dataflow-deploy-fabric.yml](.github/workflows/03-dataflow-deploy-fabric.yml) | Deploy Fabric *items* (Lakehouse, Notebooks, Semantic Model, Reports, Dashboards, native Ontology item) and archive deployment artifacts to OneLake `Files/deployment/`. Does NOT load CSV data (see 08). | `workflow_dispatch`, `workflow_call` | `[CUSTOMER-SAFE default]`, `[NON-CUSTOMER/DEMO when enable_mock_data=true]` |
| 04 | [04-dataflow-deploy-api.yml](.github/workflows/04-dataflow-deploy-api.yml) | Build and deploy the FastAPI service to `fabriciq-shortages-api-b3` App Service using AAD-only `az webapp deploy`. `include_data: auto|yes|no` controls whether the demo data payload ships. | `push` to `main` on `api/**`, `workflow_dispatch`, `workflow_call` | `[CUSTOMER-SAFE]` |
| 05 | [05-dataflow-deploy-ui.yml](.github/workflows/05-dataflow-deploy-ui.yml) | Build the Angular/Ionic SPA and deploy to `fabriciq-shortages-ui-b3` App Service; syncs `src/config/` and ontology table descriptions. | `push` to `main` on `src/**`/`src/config/**`, `workflow_dispatch`, `workflow_call` | `[CUSTOMER-SAFE]` |
| 06 | [06-dataflow-smoke-test.yml](.github/workflows/06-dataflow-smoke-test.yml) | Post-deploy smoke checks against deployed UI + API URLs (health endpoint + key UI pages). | `workflow_dispatch`, `workflow_call` | `[CUSTOMER-SAFE]` |
| 07 | [07-dataflow-deploy-foundry-agents.yml](.github/workflows/07-dataflow-deploy-foundry-agents.yml) | Validate private endpoint + private DNS, assign managed-identity RBAC, and provision Foundry agents (`fabric-data-agent`, `foundry-orchestrator`, `chat-assistant`) via the v1 `/agents` API with persistent tool attachment. Supports `validate_only` and `what_if_only`. | `workflow_dispatch` | `[CUSTOMER-SAFE when Foundry is in scope]` |
| 08 | [08-dataflow-demo-populate-lakehouse.yml](.github/workflows/08-dataflow-demo-populate-lakehouse.yml) | Load customer/synthetic CSVs (default `docs/customer-requirements/stellaris_synthetic`) into OneLake/Lakehouse tables. The ONLY workflow that writes raw input tables. | `workflow_dispatch`, `workflow_call` | `[NON-CUSTOMER/DEMO]` |
| 09 | [09-dataflow-orchestrator.yml](.github/workflows/09-dataflow-orchestrator.yml) | End-to-end orchestrator that chains 03 -> 08 -> 04 -> 02 -> 05 -> 06 -> 07 via `workflow_call`. Single dispatch for full-chain rollout. | `workflow_dispatch` | `[NON-CUSTOMER/DEMO]` (uses 08) |

Tag intent:
- `[CUSTOMER-SAFE]` means suitable for customer onboarding with existing workspace and OneLake data.
- `[NON-CUSTOMER/DEMO]` means synthetic/mock or demo-oriented behavior that should only run with explicit approval.

Trigger glossary:
- `pull_request` - runs on PRs that touch listed paths.
- `push` to `main` - auto-deploys on merge when path filters match.
- `workflow_dispatch` - manual run from the Actions tab (often the safest path for customer environments).
- `workflow_call` - invoked by another workflow (typically [09-dataflow-orchestrator.yml](.github/workflows/09-dataflow-orchestrator.yml)).

Bootstrap for GitHub secrets, RBAC, and network posture:
- [scripts/bootstrap_github_secrets_and_rbac.ps1](scripts/bootstrap_github_secrets_and_rbac.ps1)

Workflow 07 responsibilities:
- validate Foundry project + private endpoint + private DNS resources
- validate managed identity principal input
- assign Foundry runtime role to managed identity
- publish Foundry deployment manifest artifact

Workflow execution guidance:
- Run workflows in numeric order for deterministic dataflow rollout.
- Treat stage failures as blockers for downstream stage execution.
- Use `workflow_dispatch` inputs for controlled replay and targeted smoke checks.
- Use workflow 08 only for demo/sandbox data seeding when you explicitly want to populate Lakehouse tables from generated mock CSVs.

API deploy workflow speedups (workflow 04):
- The API deploy now uses AAD-only `az webapp deploy --async false --track-status true --restart true --clean true --timeout 1800`, removing the previous Kudu basic-auth polling loop, manual webapp stop/start, and 120-iteration deployment-status fallback. This shortens the deploy critical path significantly and keeps the entire deploy on the same auth path as the rest of the pipeline.
- Path filtering avoids reuploading the ~3 MB demo data payload on code-only changes. A `Decide whether to ship data payload` step runs `git diff HEAD~1 HEAD` against the regex `^(api/data/|src/assets/data/|fabric/output/(objects/|dataset_manifest\.json$))`. A `workflow_dispatch` input `include_data: auto|yes|no` lets operators force the behavior.
- `actions/checkout@v4` is invoked with `fetch-depth: 2` so the diff step can compare the previous commit cheaply.
- The archive step conditionally copies the data directories only when `INCLUDE_DATA=yes`. Code-only deploys ship the API in a ~14 KB zip; full-payload deploys ship in a ~2.9 MB zip.
- A 2-attempt retry wraps the single deploy command; the health-check loop is bounded at 10 attempts of 10 seconds.

> **Operator note for local hot-deploys:** if you stage only the `api/` folder into the zip, do NOT pass `--clean true`. `--clean true` wipes the existing wwwroot and removes the bundled `src/assets/data/`, `fabric/output/objects/`, and `fabric/output/dataset_manifest.json` directories the API resolves at runtime. For local hot-deploys, prefer the full proven layout (`api/`, `src/assets/data/`, `fabric/output/`) or drop `--clean true`.

Fabric entity deployment coverage in workflow 03:
- Ontology artifacts from [fabric/ontology](fabric/ontology) are published to OneLake deployment paths.
- Semantic model artifacts from [fabric/semantic-model](fabric/semantic-model) are published, and item creation is attempted when compatible definition package parts are present.
- Notebooks from [fabric/notebooks](fabric/notebooks) are transformed and created as Fabric Notebook items.
- Power BI reports are imported from PBIX artifacts in [fabric/reports](fabric/reports).
- Dashboards are created from JSON definitions in [fabric/dashboards](fabric/dashboards).
- Optional dashboard `linkedReports` metadata is validated during deploy to catch missing report dependencies early.
- Verification phase validates required Lakehouse table registration and report/dashboard artifact presence.

## Managed Identity and RBAC
Required identity model:
- User-assigned managed identity for agent API/runtime
- OIDC for workflow deployment identity

Required roles and permissions for setup + CI/CD identities:

1. Human operator role for Entra app registration bootstrap (`scripts/bootstrap_entra_auth.ps1`)
- Entra role: `Application Administrator` **or** `Cloud Application Administrator`
- scope: target Entra tenant
- purpose: create/update the API and UI app registrations, expose `access_as_user`, configure SPA redirect URIs, and rotate the API client secret.

2. Human operator role to grant API permission consent
- Entra tenant admin privileges required to press **Grant admin consent** for the UI app registration API permissions.
- scope: target Entra tenant
- purpose: approve delegated API permissions (`openid`, `profile`, `email`, `offline_access`, and API scope `access_as_user`) for tenant-wide sign-in.

3. GitHub OIDC identity (`gha-foundry-privatevnet-oidc`)
- Azure role: `Contributor`
- scope: deployment resource group
- purpose: deploy/update App Service, networking, and deployment resources.

- Azure role: `User Access Administrator`
- scope: deployment resource group
- purpose: assign RBAC to managed identities during workflow bootstrap.

- Fabric workspace role: `Admin` (minimum `Contributor` if no membership updates are needed)
- scope: Fabric workspace `2b2c447d-86e1-4982-a5b6-09d2e0f3482d`
- purpose: call Fabric item APIs used by `deploy-fabric-components.ps1` (`GET/POST /v1/workspaces/{id}/items`).

4. Runtime managed identity (`msi-fdryvnetgwapi-eastus`)
- Azure role: `Cognitive Services OpenAI User`
- scope: Foundry project resource
- purpose: invoke Foundry model/agent runtime from API.

5. API web app system-assigned managed identity (Cosmos data plane)
- Azure role: `Cosmos DB Built-in Data Contributor`
- scope: Cosmos DB SQL scope `dbs/fabriciq`
- purpose: read/write user directory records (`users` container) without connection strings.

6. Tenant-level prerequisite (Power BI/Fabric admin)
- enable service principal API access for Power BI/Fabric in tenant settings.
- without this, workspace role assignment and Fabric API calls can still fail even when Azure RBAC is present.

InsufficientPrivileges fix for Fabric workflow:
- Run [scripts/bootstrap_github_secrets_and_rbac.ps1](scripts/bootstrap_github_secrets_and_rbac.ps1) with the new parameters:
  - `-FabricWorkspaceId 2b2c447d-86e1-4982-a5b6-09d2e0f3482d`
  - `-FabricWorkspaceAccessRight Admin`
- This now grants the GitHub OIDC app explicit workspace access through the Power BI Groups Users API, which resolves:
  - `errorCode: InsufficientPrivileges`
  - `relatedResource.resourceType: Workspace`

Fabric workspace manual setup (UI path):
1. Open workspace `Fabric IQ Parts Shortages`.
2. Select `Manage access`.
3. Select `Add people or groups`.
4. Search by name: `gha-foundry-privatevnet-oidc` (not by GUID, not by email).
5. Assign role: `Admin` (or `Contributor` minimum).

If role grant returns `403 Forbidden`:
- Your current principal is not allowed to manage workspace members.
- Ask a Fabric/Power BI workspace admin to grant the GitHub OIDC app (`clientId` of `gha-foundry-privatevnet-oidc`) a workspace role (`Admin` or `Contributor`) in workspace `2b2c447d-86e1-4982-a5b6-09d2e0f3482d`.
- Also ensure tenant settings allow service principals to use Power BI/Fabric APIs.

Private endpoint requirements:
- Foundry project endpoint must resolve through private DNS zone `privatelink.services.ai.azure.com`
- Foundry private endpoint resource must be present before promotion
- data plane private endpoints must remain active for Fabric lakehouse/warehouse

Least-privilege principles:
- Assign roles to managed identities only at required scope.
- Avoid wildcard or overly broad subscription-level grants.
- Review role assignment drift on a regular governance cadence.

## Authentication and Identity
End-user authentication is enforced on the UI and the API for every non-public surface. The system supports two parallel sign-in flows that resolve to a single unified `AuthUser` server-side principal:

- **Internal users (Microsoft):** Microsoft Entra ID with Authorization Code Flow + PKCE on the SPA. Internal email domains are configurable in `src/config/auth-domain.json`; current default is `MngEnvMCAP829495.onmicrosoft.com`.
- **External users (everyone else):** One-time passcode (6-digit) emailed via SMTP. The API mints a short-lived HS256 application JWT on successful verification.

### Enabled authentication methods (current runtime)

| Method | Enabled | Where configured | Primary path |
|---|---|---|---|
| Microsoft Entra ID (Authorization Code + PKCE) | Yes (`auth.enabled=true`) | `src/config/app-config.json` + `api/config/auth.config.json` | `/login` -> `/auth/callback` -> bearer token for protected API routes |
| Email OTP (6-digit code) | Yes | `api/config/auth.config.json` + SMTP secrets (`AUTH_SMTP_*`) | `/auth/otp/request` -> `/auth/otp/verify` -> HS256 app JWT |
| Anonymous bypass (dev-only) | Optional (disabled by default) | App settings: `AUTH_ALLOW_ANONYMOUS`, `AUTH_OTP_DEV_BYPASS` | Local troubleshooting only; not for production |

### Tenant and App Registrations
- **Tenant:** `b158173c-91f6-4f99-b5e9-aa9bcb463863`
- **API app registration:** `fabriciq-shortages-api` — appId `fe1bed75-357e-4e44-b6d7-475635fcc834`, identifier URI `api://fe1bed75-357e-4e44-b6d7-475635fcc834`, exposes delegated scope `access_as_user`.
- **UI SPA app registration:** `fabriciq-shortages-ui-spa` — appId `a1559628-013d-4108-b635-ba0d02d88d30`, redirect URIs include `https://fabriciq-shortages-ui-b3.azurewebsites.net/auth/callback`, `http://localhost:4200/auth/callback`, `http://localhost:8100/auth/callback`. Requests the API scope plus Microsoft Graph delegated permissions (`openid`, `profile`, `email`, `offline_access`).

Both registrations are created (or reused) by [scripts/bootstrap_entra_auth.ps1](scripts/bootstrap_entra_auth.ps1). The script is idempotent and updates [api/config/auth.config.json](api/config/auth.config.json) plus all four UI profiles under `src/config/` after creation. Re-run with `-RotateClientSecret` to mint a fresh API client secret.

### Token Model
| Audience | Issuer | Signing | TTL | Purpose |
|---|---|---|---|---|
| `fabriciq-ui` | `fabriciq-api` (HS256) | `AUTH_JWT_SIGNING_KEY` (HMAC) | 28800s (8h) | OTP-issued application JWT for external users |
| `api://<api-app-id>` | `https://login.microsoftonline.com/<tid>/v2.0` (RS256) | Microsoft Entra ID JWKS | Standard Entra | Access tokens issued by Entra for internal users |

The API's `get_current_user` dependency inspects the `alg` claim, validates the token through the matching path, and returns a single `AuthUser` model regardless of source.

### OTP Flow
1. UI posts `{ email }` to `POST /auth/otp/request`. If the email matches an internal domain, the API responds with `{ "status": "redirect_to_entra" }`.
2. API generates a 6-digit code, hashes it with `sha256(email|code|salt)`, writes to `api/data/otp-store.json` with 10-minute TTL, and emails the user.
3. UI posts `{ email, code }` to `POST /auth/otp/verify`. API enforces max 5 attempts per code and max 5 codes per email per hour. On success, it mints the application JWT and returns it.
4. UI persists the session under storage key `fabriciq.auth.session` and attaches `Authorization: Bearer <token>` on every subsequent API call through the functional interceptor.

Development bypasses (intended for local development only — do not enable in production):
- `AUTH_ALLOW_ANONYMOUS=1` — entirely disables the dependency check.
- `AUTH_OTP_DEV_BYPASS=1` — accepts the hardcoded code `000000` for any email.
When SMTP is not configured, the API falls back to writing OTP codes to `api/data/otp-log.json` and the UI surfaces a "development mode" banner on the login page.

### Required GitHub Repository Secrets
All non-secret configuration lives in `api/config/auth.config.json` and the Angular profiles. Secrets live exclusively in GitHub:

| Secret | Purpose | Pushed by |
|---|---|---|
| `AUTH_JWT_SIGNING_KEY` | HS256 signing key for app JWTs | bootstrap script |
| `AUTH_ENTRA_TENANT_ID` | Entra tenant ID | bootstrap script |
| `AUTH_ENTRA_UI_CLIENT_ID` | UI SPA app registration appId | bootstrap script |
| `AUTH_ENTRA_API_CLIENT_ID` | API app registration appId | bootstrap script |
| `AUTH_ENTRA_API_CLIENT_SECRET` | API app client secret (used for Graph callouts) | bootstrap script |
| `AUTH_ENTRA_API_APP_ID_URI` | `api://<api-app-id>` | bootstrap script |
| `AUTH_ENTRA_API_SCOPE` | Full scope FQN `api://<api-app-id>/access_as_user` | bootstrap script |
| `AUTH_SMTP_HOST` | SMTP server hostname | manual (or `-SmtpHost` flag) |
| `AUTH_SMTP_PORT` | SMTP server port (default 587) | bootstrap script |
| `AUTH_SMTP_USERNAME` | SMTP authentication user | manual (or `-SmtpUsername` flag) |
| `AUTH_SMTP_FROM` | Email From header for OTP messages | bootstrap script |
| `AUTH_SMTP_PASSWORD` | SMTP authentication password | manual (set via `gh secret set AUTH_SMTP_PASSWORD --body '***'`) |

The API deploy workflow [.github/workflows/04-dataflow-deploy-api.yml](.github/workflows/04-dataflow-deploy-api.yml) injects the AUTH_* secrets as App Service application settings during deployment. The UI deploy workflow [.github/workflows/05-dataflow-deploy-ui.yml](.github/workflows/05-dataflow-deploy-ui.yml) exposes the AUTH_ENTRA_* identifiers to [scripts/sync_fabric_ui_config.py](scripts/sync_fabric_ui_config.py) so the deployed `app-config.json` carries the same tenant + client IDs as the API.

### Initial Setup (One-Time)
Run from the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\bootstrap_entra_auth.ps1
```

Optional flags:
- `-SmtpHost smtp.sendgrid.net -SmtpPort 587 -SmtpUsername apikey -SmtpFrom "fabriciq-noreply@example.com" -SmtpPasswordEnvVar SENDGRID_KEY` to publish the SMTP secrets in the same run.
- `-RotateClientSecret` to force a fresh API client secret.
- `-SkipSecretUpload` to update local config without touching GitHub secrets (useful for offline planning).

After bootstrap, grant tenant admin consent on the UI app registration:
1. Open the Entra portal under the target tenant.
2. Navigate to **App registrations** -> `fabriciq-shortages-ui-spa` -> **API permissions**.
3. Click **Grant admin consent for <tenant>**.

### Endpoint Protection
- Public endpoints (no auth): `/health`, `/auth/meta`, `/auth/otp/request`, `/auth/otp/verify`, `/auth/logout`.
- All other endpoints require a valid token: `/data-agents/prompts`, `/shortages/signals`, `/shortages/feedback` (`POST`/`GET`), `/onelake/tables`, `/onelake/tables/{table_name}/rows`, `/onelake/tables/{table_name}/download`, `/onelake/tables/{table_name}/import`, `/ontology/browse`, `/ontology/search`, `/lakehouse/query`, `/agents/chat`, `/auth/me`.

## User Directory and Role-Based Access
The directory of authorized users is stored in Azure Cosmos DB (container `users` in database `fabriciq`, partition key `/email`). When Cosmos is unreachable (e.g., local dev) the API falls back to a JSON file at [api/data/users-store.json](api/data/users-store.json). The fallback is transparent — the `/users/storage-info` endpoint reports which backend is in use.

### Roles and section access
The portal is divided into three top-level sections. Each role grants access to a specific set of sections:

| Role | Label | Sections | Pages |
| --- | --- | --- | --- |
| `app_owner` | App Owner | Business + Documentation + IT/Admin + Users Maintenance | Full access to every page including User Management at `/admin/users`. |
| `admin` | Admin | Business + Documentation + IT/Admin | Full access to business/docs/admin pages, excluding User Management at `/admin/users`. |
| `business_user` | Business User | Business only | Shortages Cockpit, Power BI Reports, and business AI agent pages (`/fabric-data-agent`, `/recommendation-copilot`, `/ai-agents`). |
| `it_user` | IT User | Documentation + IT/Admin | System Design & Documentation pages and all IT/Admin operational pages. Cannot reach business pages. |

Role enforcement runs at three layers:
1. **API** — `_require_app_owner` dependency on all `/users` maintenance routes. The role of the calling user is derived from the directory via `/users/me`.
2. **Route guard** — [src/app/guards/role.guard.ts](src/app/guards/role.guard.ts) (`requireSections(...sections)`) attached to every route in [src/app/app.routes.ts](src/app/app.routes.ts). Unauthorized navigation is redirected to a section the user CAN see.
3. **Navigation chrome** — [src/app/app.component.ts](src/app/app.component.ts) filters all navigation entries using section requirements. The Users menu is only shown to `app_owner`.

One-click role migration and audit:
- `/admin/users` now provides one-click promote/demote actions between `admin` and `app_owner`.
- API endpoint: `POST /users/{email}/migrate-role` (`targetRole: app_owner|admin`) writes audit rows to [api/data/users-role-audit-log.json](api/data/users-role-audit-log.json).
- API endpoint: `GET /users/role-audit` returns recent role migration entries for Admin review.
- Safety guard: demotion of the last remaining `app_owner` is blocked server-side.

### Seed users
On API startup the directory is seeded (idempotently) with baseline records so the platform is never locked out before someone signs in.
Seed policy in this repository:
- `Admin (Demo Tenant)` -> `app_owner`
- `Michael Yaacoub (myaacoub@microsoft.com)` -> `app_owner`
- all other seeded users -> `admin`

Operators can re-run the seed at any time from the UI ("Re-run seed" on `/admin/users`) or by `POST /users/seed`.

### Bootstrap safety
The admin guard contains a deliberate bootstrap exception: when the directory contains zero users, any authenticated caller may create the first record. This prevents the chicken-and-egg lockout if Cosmos is wiped or the seed is bypassed.

## Private Networking
After verification, the API is moved into a private VNet and Cosmos DB is fronted by a private endpoint. The UI continues to be reachable on the public internet, but its calls to the API are proxied through App Service Regional VNet Integration.

### Topology

```
Browser --HTTPS--> fabriciq-shortages-ui-b3.azurewebsites.net (public)
                       |-- static SPA from dist/.../browser
                       |-- Node Express host (server.js)
                       +--/api/*-->  Regional VNet Integration
                                    +--> snet-appservice (10.1.1.0/24)
                                         +--> Private Endpoint for API
                                              (snet-private-endpoints 10.1.2.0/24)
                                              +--> fabriciq-shortages-api-b3
                                                   (publicNetworkAccess=Disabled)
                                                   |
                                                   +--> Private Endpoint for Cosmos
                                                        +--> cosmos-fabriciq-demo-01
                                                             (publicNetworkAccess=Disabled)
```

### Components
- **UI proxy** — [server.js](server.js) is a small Node.js + Express host that serves the compiled Angular SPA and proxies `/api/*` to the API. The browser never knows or needs the API hostname; all requests are same-origin to `/api`. UI app-config now sets `auth.apiBaseUrl=/api`.
- **VNet integration** — Both the UI and API web apps are integrated into `vnet-salespoc-westus2 / snet-appservice` (delegated to `Microsoft.Web/serverFarms`). Requires the App Service Plan to be Standard (S1) or higher.
- **Private endpoint for API** — Created in `snet-private-endpoints` with a DNS zone group attached to `privatelink.azurewebsites.net`. The UI's outbound traffic resolves the API to its private IP via the linked private DNS zone.
- **Private endpoint for Cosmos** — Created in `snet-private-endpoints` with `privatelink.documents.azure.com` DNS zone. The API uses `DefaultAzureCredential` against `AUTH_COSMOS_ENDPOINT` (https://cosmos-fabriciq-demo-01.documents.azure.com:443/) so no connection string is required.
- **Cosmos data-plane RBAC** — The API web app's system-assigned managed identity is granted the built-in "Cosmos DB Built-in Data Contributor" role at scope `dbs/fabriciq`.

### Provisioning
The script [scripts/setup_private_networking.ps1](scripts/setup_private_networking.ps1) is fully idempotent and runs each of the above steps. It is written for Windows PowerShell 5.1 (no `-Depth` on `ConvertFrom-Json`).

```powershell
# Day-1: upgrade plan if needed, integrate VNets, create PEs, assign Cosmos role
./scripts/setup_private_networking.ps1 -UpgradePlan -SetGitHubSecret

# After verifying UI->API proxy works through the VNet, lock down public access
./scripts/setup_private_networking.ps1 -DisablePublic
```

Workflows are aligned with this topology: `.github/workflows/05-dataflow-deploy-ui.yml` packages `server.js` + a minimal `package.json` next to the SPA, sets `WEBSITE_NODE_DEFAULT_VERSION=~20`, `SCM_DO_BUILD_DURING_DEPLOYMENT=true`, and the startup file `node server.js`. `.github/workflows/04-dataflow-deploy-api.yml` pushes `AUTH_COSMOS_ENDPOINT`, `AUTH_COSMOS_DATABASE`, and `AUTH_COSMOS_CONTAINER` from GitHub secrets to the API's app settings.

## Observability, Reliability, and DR
Operational telemetry recommendations:
- API request volume, latency, failure rates, and dependency failures.
- Agent execution metrics including model latency and tool-call outcomes.
- Dataflow freshness and topic payload completeness checks.
- Model quality trend dashboards (precision/recall by severity tier).

Reliability patterns:
- Graceful handling when optional services or payloads are unavailable.
- Retry with backoff for transient service dependencies.
- Clear failure isolation by workflow stage and component boundary.

DR strategy guidance:
- Define environment-specific backup/restore strategy for configuration, artifacts, and feedback data.
- Validate restore procedures during controlled DR drills.
- Maintain runbooks for failover decisioning and communication.

## Environment Strategy and Release Governance
Environment model:
- Dev: rapid iteration and integration checks.
- Test/UAT: production-like validation for workflow and policy gates.
- Prod: controlled promotion with security/network prerequisites enforced.

Release controls:
- Pull-request validation required for model, config, and workflow changes.
- Deployment approvals for production stages.
- Change traceability across code, config, model artifacts, and workflow runs.

## Customer Portability for Existing Fabric and OneLake
This repository can be moved to a customer tenant with minimal configuration changes. If the customer already has a Fabric workspace, Lakehouse, and production data in OneLake, use the non-destructive onboarding flow below.

### Portability goal
- Reuse existing customer Fabric and OneLake assets.
- Avoid table/data overwrite in customer production zones.
- Keep onboarding to config updates and identity/permission setup.

Start from onboarding template:
- [CUSTOMER_ONBOARDING_TEMPLATE.md](CUSTOMER_ONBOARDING_TEMPLATE.md)

### Clone and bootstrap in customer environment
1. Clone the repository:
```bash
git clone https://github.com/csdmichael/Fabric-IQ-Ontology-Parts-Shortages.git
cd Fabric-IQ-Ontology-Parts-Shortages
```

2. Create a customer configuration branch:
```bash
git checkout -b customer/<customer-name>-config
```

3. Update only the minimum configuration files:
- [deployments/config/deployment.target.json](deployments/config/deployment.target.json)
  - workspaceId
  - tenantId
  - subscriptionId
  - powerBiUrl
  - fabricItems names (must match existing customer Lakehouse/Warehouse and optional semantic model)
- [fabric/config/runtime.config.json](fabric/config/runtime.config.json)
  - workspace.fabricWorkspaceId
  - workspace.lakehouse
  - workspace.warehouse
  - workspace.semanticModel (optional, only if customer already has compatible semantic model definitions)
  - azure subscription/resource group/location
  - foundry endpoint/auth settings if customer will use Foundry chat runtime
- [src/config/app-config.json](src/config/app-config.json)
- [src/config/profiles/dev.app-config.json](src/config/profiles/dev.app-config.json)
- [src/config/profiles/prod.app-config.json](src/config/profiles/prod.app-config.json)
  - point UI/API endpoints to customer-hosted services

### Non-destructive deployment behavior
Current Fabric deployment flow is designed to avoid direct overwrite of customer operational tables/data:
- It validates workspace access and verifies core item presence.
- It does not execute destructive SQL operations against customer Warehouse/Lakehouse tables.
- It publishes deployment artifacts under OneLake Files deployment paths for traceability.
- Notebook and semantic model item creation is attempted through Fabric APIs and falls back to warnings when definitions are not compatible.

### Safe onboarding sequence (recommended)
1. Validate config and permissions first:
- Run workflow 01 validate.
- Run workflow 03 in what-if mode to confirm identity and target mapping without mutation.

2. Confirm customer access prerequisites:
- GitHub OIDC app has Fabric workspace role (Admin or Contributor).
- Tenant allows service principal Fabric API usage.
- Azure RBAC assignments are set for deployment identity and runtime identity.

3. Run deploy workflows in order after validation:
- 03 deploy fabric
- 04 deploy API
- 05 deploy UI
- 06 smoke tests
- 07 Foundry agent deployment (if customer enables Foundry integration)

### Workflow tags (customer-safe vs demo)
Workflow [03-dataflow-deploy-fabric.yml](.github/workflows/03-dataflow-deploy-fabric.yml) includes explicit mode tags:

- `[CUSTOMER-SAFE]` (default)
  - mock data generation disabled
  - use this for customer onboarding to existing OneLake data

- `[NON-CUSTOMER/DEMO]`
  - enable `workflow_dispatch` input `enable_mock_data=true`
  - runs synthetic data generation and uploads under `deployment/output/objects`
  - use only for demo/sandbox unless customer explicitly approves

Workflow [08-dataflow-demo-populate-lakehouse.yml](.github/workflows/08-dataflow-demo-populate-lakehouse.yml) is explicitly `[NON-CUSTOMER/DEMO]`:
- generates mock CSVs
- publishes to OneLake deployment paths
- runs a Fabric notebook job that loads those CSVs into Lakehouse Delta tables

### Customer handoff checklist
- Workspace and tenant IDs mapped to customer values.
- Lakehouse/Warehouse names mapped to existing customer assets.
- Endpoint profiles updated for customer domains.
- What-if run output reviewed and approved.
- Production run executed with no destructive schema/data steps.
- Smoke test evidence captured in workflow artifacts.

### Important note for existing customer data
If customer policy requires strict no-write behavior in OneLake, run workflow 03 in what-if mode until customer approves artifact publication paths. The workflow can still validate access and target resolution without applying changes.

## Execution Runbook
1. Validate and build
```bash
npm run build
python -m compileall fabric
python -m compileall scripts
```

2. Validate runtime config completeness.
- Confirm endpoint/topic contracts in `src/config/app-config.json`.
- Confirm Foundry private endpoint posture and managed identity mode.

3. Run workflow sequence 01 -> 07.

4. Functional verification.
- Verify prompt lab can execute prompts and receive chat responses.
- Validate Power BI and feedback pages consume topic-driven API data.
- Validate routing between predictions, feedback, and report drill-through paths.

5. Operational verification.
- Confirm workflow artifacts and logs are captured.
- Confirm private endpoint and RBAC prerequisites remain compliant after deployment.
- Run API smoke tests locally (health, signals, feedback, lakehouse topic, chat):
```bash
uvicorn api.main:app --host 127.0.0.1 --port 8080
python scripts/api_smoke_test.py --base-url http://127.0.0.1:8080
```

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
  semantic-model/
  output/
  sql/
.github/workflows/
scripts/
src/
```

## License and Attribution
- License: MIT ([LICENSE](LICENSE))
- Attribution: Michael Yaacoub at Microsoft
