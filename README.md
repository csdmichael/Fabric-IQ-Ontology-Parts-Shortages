# Fabric IQ Ontology | Part Shortages Intelligence

Deployed UI: https://fabriciq-shortages-ui-b3.azurewebsites.net/

> **Deploying into a customer tenant?** Follow [docs/deployment/README.md](docs/deployment/README.md) -- one focused runbook per component (10 components, each <= 2 pages). Manual steps = create RG + Fabric capacity + Foundry; everything else is automated by idempotent PowerShell scripts. Total wall time ~= one half-day.

> **Executive briefing deck (PDF):** [docs/Fabric-IQ-Ontology-Part-Shortages-AI-Intelligence.pdf](docs/Fabric-IQ-Ontology-Part-Shortages-AI-Intelligence.pdf) -- solution overview, architecture, and AI intelligence narrative for stakeholder review.

![Fabric IQ Re-Architected Architecture](docs/Architecture.png)

![Fabric IQ Enterprise Numbered Dataflow](docs/enterprise-dataflow-numbered.png)

Numbered enterprise dataflow (source to continuous learning) using Microsoft official Azure architecture icons for implementation-ready handoff.

Core flow: OneLake source data -> feature processing -> multi-model AI pipeline -> Foundry agent layer (private endpoint + managed identity) -> SPM feedback loop -> continuous learning.

## Table of Contents
1. [Overview](#overview)
2. [Business Scope and Outcomes](#business-scope-and-outcomes)
3. [Requirements Traceability Matrix](#requirements-traceability-matrix)
4. [Architecture and Diagram Gallery](#architecture-and-diagram-gallery)
5. [Data Flow Sequence](#data-flow-sequence)
6. [Scale and Non-Functional Requirements](#scale-and-non-functional-requirements)
7. [Machine Learning Problems and Algorithms](#machine-learning-problems-and-algorithms)
8. [Semantic Model and Ontology](#semantic-model-and-ontology)
9. [AI Agents Layer (Foundry)](#ai-agents-layer-foundry)
10. [AI Agents in Business Operations](#ai-agents-in-business-operations)
11. [Operations Agent (Fabric Real-Time Intelligence)](#operations-agent-fabric-real-time-intelligence)
12. [Service URLs and Swagger](#service-urls-and-swagger)
13. [OneLake Source Tables](#onelake-source-tables)
14. [Data Contracts and Topic Model](#data-contracts-and-topic-model)
15. [UI Pages and Navigation](#ui-pages-and-navigation)
16. [Configuration Files](#configuration-files)
17. [MLOps and Continuous Learning Lifecycle](#mlops-and-continuous-learning-lifecycle)
18. [Deployment](#deployment)
19. [Authentication, Identity, and Roles](#authentication-identity-and-roles)
20. [Observability, Reliability, and DR](#observability-reliability-and-dr)
21. [Environment Strategy and Release Governance](#environment-strategy-and-release-governance)
22. [Repository Structure](#repository-structure)
23. [Business Value and Cost Benefit Analysis](#business-value-and-cost-benefit-analysis)
24. [License and Attribution](#license-and-attribution)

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
| R1 | Predict part shortages before line impact | [fabric/notebooks/](fabric/notebooks/) (01-03 design + 04-06 prediction notebooks) | Implemented | Fabric Spark notebooks train (01_ml_design_risk_classifier, 02_ml_design_action_recommender, 03_ml_design_demand_forecast) and score (04-06 prediction notebooks) against the live `lh_part_shortages_v2` lakehouse. Outputs land in the `ml.pred_*` Lakehouse Delta tables. |
| R2 | Classify severity and prescribe action | [fabric/notebooks/](fabric/notebooks/) (01-03 design + 04-06 prediction notebooks) | Implemented | Severity classifier and action recommender are trained by 01_ml_design_risk_classifier + 02_ml_design_action_recommender and scored by 04_ml_prediction_risk_classifier + 05_ml_prediction_action_recommender; final insights write into `ml.pred_action_recommendation` and `ml.pred_shortage_insights` (the latter rebuilt by 06_ml_prediction_demand_forecast). |
| R3 | Keep SPM in human approval loop | [docs/architecture/feedback-loop.md](docs/architecture/feedback-loop.md), [fabric/semantic-model/fabric_iq_semantic_model.json](fabric/semantic-model/fabric_iq_semantic_model.json), [scripts/generate_scaled_lakehouse_data.py](scripts/generate_scaled_lakehouse_data.py), [api/main.py](api/main.py) | Implemented | Live approval capture is available through `POST /shortages/feedback`, with retrieval via `GET /shortages/feedback`. |
| R4 | Use ontology context for business-aware AI recommendations | [fabric/ontology/fabric_iq_ontology.ttl](fabric/ontology/fabric_iq_ontology.ttl), [docs/architecture/fabric-ontology.md](docs/architecture/fabric-ontology.md), [fabric/semantic-model/fabric_iq_semantic_model.json](fabric/semantic-model/fabric_iq_semantic_model.json) | Implemented | Ontology + semantic model artifacts are versioned and referenced by architecture/runtime config. |
| R5 | Prioritize high-persistence shortages and week-8 to week-1 transition logic | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [fabric/notebooks/](fabric/notebooks/) (01_ml_design_risk_classifier + 03_ml_design_demand_forecast), [README.md](README.md) | Partial | Config and model framing exist; explicit persistence KPI gate/monitor implementation is still largely documentation/config driven. |
| R6 | Use weighted recommendation scoring (success/time/cost) and clearing-event strategy | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [docs/architecture/solution-architecture.md](docs/architecture/solution-architecture.md), [fabric/notebooks/02_ml_design_action_recommender.fabric.py](fabric/notebooks/02_ml_design_action_recommender.fabric.py) | Implemented | Weight definitions and recommendation score computation are present. |
| R7 | Private endpoint + private DNS for Foundry and data plane | [.github/workflows/07-dataflow-deploy-foundry-agents.yml](.github/workflows/07-dataflow-deploy-foundry-agents.yml), [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [src/config/app-config.json](src/config/app-config.json) | Implemented | Workflow validates private endpoint and DNS resources before deployment promotion. |
| R8 | Managed identity-based Foundry invocation | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [.github/workflows/07-dataflow-deploy-foundry-agents.yml](.github/workflows/07-dataflow-deploy-foundry-agents.yml), [api/main.py](api/main.py) | Implemented | `POST /agents/chat` now performs runtime Foundry invocation with managed-identity token flow (and API-key fallback mode). |
| R9 | UI remains public while data plane stays private | [src/config/app-config.json](src/config/app-config.json), [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [src/app/pages/ai-agents/ai-agents.page.ts](src/app/pages/ai-agents/ai-agents.page.ts) | Implemented | Public URL and private endpoint requirements are explicitly configured. |
| R10 | Config-driven onboarding (no hardcoded tenant/runtime values) | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [src/config/app-config.json](src/config/app-config.json), [scripts/sync_fabric_ui_config.py](scripts/sync_fabric_ui_config.py) | Implemented | Runtime and environment values are externalized in config profiles and sync script. |
| R11 | 730-day lookback synthetic/object generation fallback | [scripts/generate_scaled_lakehouse_data.py](scripts/generate_scaled_lakehouse_data.py), [fabric/config/runtime.config.json](fabric/config/runtime.config.json) | Implemented | Generator defaults to 730 days with data-quality and manifest outputs. |
| R12 | Scalable ML training best practices (pipeline, CV/grid search, caching, parallel jobs) | [fabric/notebooks/](fabric/notebooks/) (01-03 design notebooks), [api/onelake_sql.py](api/onelake_sql.py), [.github/workflows/02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml) | Implemented | Workflow 02 invokes the 01-03 design notebooks via the Fabric Jobs API; each notebook reads training data from OneLake as Spark DataFrames, runs CV/grid search, and writes Delta predictions and registry rows in parallel. |
| R13 | CI/CD staged numbered workflows with validation and smoke checks | [.github/workflows/01-dataflow-validate.yml](.github/workflows/01-dataflow-validate.yml), [.github/workflows/02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml), [.github/workflows/03-dataflow-deploy-fabric.yml](.github/workflows/03-dataflow-deploy-fabric.yml), [.github/workflows/04-dataflow-deploy-api.yml](.github/workflows/04-dataflow-deploy-api.yml), [.github/workflows/05-dataflow-deploy-ui.yml](.github/workflows/05-dataflow-deploy-ui.yml), [.github/workflows/06-dataflow-smoke-test.yml](.github/workflows/06-dataflow-smoke-test.yml), [.github/workflows/07-dataflow-deploy-foundry-agents.yml](.github/workflows/07-dataflow-deploy-foundry-agents.yml) | Implemented | End-to-end sequence exists and is documented in deployment section. |
| R14 | Integrate SAP, Kinaxis, MAST in phase 1 | [fabric/config/runtime.config.json](fabric/config/runtime.config.json), [docs/architecture/solution-architecture.md](docs/architecture/solution-architecture.md) | Partial | Sources are declared in config/docs; concrete ingestion connector implementation is not fully represented in this repository. |
| R15 | Prompt lab and Foundry agent UX (load/edit/copy/execute/history) | [src/app/pages/prompts/prompts.page.ts](src/app/pages/prompts/prompts.page.ts), [src/assets/data/fabric-agent-prompts.json](src/assets/data/fabric-agent-prompts.json), [api/main.py](api/main.py) | Implemented | Prompt execute route is wired to live Foundry runtime (`POST /agents/chat`) with session/trace metadata in responses. |
| R16 | AI agent pages accessible in navigation for business users | [src/app/app.component.ts](src/app/app.component.ts), [src/app/pages/fabric-data-agent/fabric-data-agent.page.ts](src/app/pages/fabric-data-agent/fabric-data-agent.page.ts), [src/app/pages/recommendation-copilot/recommendation-copilot.page.ts](src/app/pages/recommendation-copilot/recommendation-copilot.page.ts) | Implemented | Business users can access live agent consoles for Fabric Data Agent, Foundry Orchestration Agent, and Recommendation Copilot. |
| R17 | Separate business operations navigation from IT documentation navigation | [src/app/app.component.ts](src/app/app.component.ts) | Implemented | Navigation restructured into Business & Operations (top), AI Agents, and IT sections (Solution Overview, Data Platform, AI Pipeline, Agent Infrastructure, Operations & Learning). |
| R18 | End-user authentication: OTP-by-email for external users, Microsoft Entra ID for internal users; unrecognized users get a one-click "Request access" mailto button on the login screen targeting the configured technical owner | [api/auth.py](api/auth.py), [api/main.py](api/main.py), [api/config/auth.config.json](api/config/auth.config.json), [src/app/services/auth.service.ts](src/app/services/auth.service.ts), [src/app/services/auth.interceptor.ts](src/app/services/auth.interceptor.ts), [src/app/guards/auth.guard.ts](src/app/guards/auth.guard.ts), [src/app/pages/login/login.page.ts](src/app/pages/login/login.page.ts), [src/app/pages/login/login.page.html](src/app/pages/login/login.page.html), [src/config/app-config.json](src/config/app-config.json), [scripts/bootstrap_entra_auth.ps1](scripts/bootstrap_entra_auth.ps1) | Implemented | All non-public API endpoints are guarded by `Depends(get_current_user)`; UI guards/interceptors enforce session; Entra app registrations + GitHub secrets are provisioned by the bootstrap script. The login page reads `branding.technicalOwner.supportEmail` from `src/config/app-config.json` and renders a "Request access" button that opens a pre-filled mailto with the user's entered email; the button silently hides when no `supportEmail` is configured. |
| R19 | Role-based user directory (App Owner / Admin / Business User / IT User) backed by Cosmos DB, managed from the IT/Admin UI | [api/users_store.py](api/users_store.py), [api/users_api.py](api/users_api.py), [src/app/pages/admin-users/admin-users.page.ts](src/app/pages/admin-users/admin-users.page.ts), [src/app/services/user-management.service.ts](src/app/services/user-management.service.ts), [src/app/guards/role.guard.ts](src/app/guards/role.guard.ts) | Implemented | Directory stored in Cosmos DB (file fallback for local dev); users maintenance at `/admin/users` is restricted to App Owner; Admin no longer has Users maintenance permission. |
| R20 | API reachable only through the private VNet (UI proxies `/api/*` via App Service VNet Integration; Cosmos behind private endpoint) | [server.js](server.js), [scripts/setup_private_networking.ps1](scripts/setup_private_networking.ps1), [.github/workflows/05-dataflow-deploy-ui.yml](.github/workflows/05-dataflow-deploy-ui.yml) | Implemented | UI runs a Node Express host that serves the SPA and proxies `/api/*` to the API over Regional VNet Integration; networking script provisions VNet integration, private endpoints for API + Cosmos, DNS zones, and optional public-network lockdown. |
| R21 | Customer-editable ML configuration (algorithm + hyperparameters per task, feature inclusion list, severity-to-action-path mapping) without code changes | [fabric/notebooks/](fabric/notebooks/) (00 config-seed notebook + 01-03 design notebooks), [api/onelake_queries.py](api/onelake_queries.py), [api/onelake_ml_reads.py](api/onelake_ml_reads.py) | Implemented | Four config tables (`ml_config_model_selection`, `ml_config_feature_engineering`, `ml_config_action_paths`, `ml_config_training_params`) live in the Lakehouse Delta `mlcfg.*` schema as the single source of truth and drive the 01-03 design + 04-06 prediction notebooks at runtime. Edits are made directly to the Delta tables (Fabric SQL endpoint / notebook) and picked up on the next pipeline run. |
| R22 | No hardcoded data fallbacks -- UI and API must always reflect live OneLake data and surface an explicit error banner when it is unavailable | [api/main.py](api/main.py), [api/onelake_queries.py](api/onelake_queries.py), [src/app/services/integration-data.service.ts](src/app/services/integration-data.service.ts), [src/app/components/data-availability-banner/data-availability-banner.component.ts](src/app/components/data-availability-banner/data-availability-banner.component.ts), [src/app/services/data-availability.service.ts](src/app/services/data-availability.service.ts) | Implemented | API raises `503 ONELAKE_UNAVAILABLE` / `ONELAKE_TOPIC_UNAVAILABLE` instead of serving stale JSON. UI removed `getFallbackTopicData()`, the `powerBiAssets`/`feedbackLearning` mock catalogs, and the `FALLBACK_ONTOLOGY_ROWS` array. Pages now render the shared `<app-data-availability-banner>` with retry when a topic 503s. |
| R23 | Versioned ML model registry with active-version pointer, feature importance, coefficient matrix, training metrics, rolling production performance, and inference efficiency | [fabric/notebooks/](fabric/notebooks/) (01-03 design notebooks), [api/onelake_queries.py](api/onelake_queries.py), [api/onelake_ml_reads.py](api/onelake_ml_reads.py), [src/app/pages/ml-performance/ml-performance.page.ts](src/app/pages/ml-performance/ml-performance.page.ts) | Implemented | Seven `ml_*` registry tables (`ml_model_registry`, `ml_training_metrics`, `ml_feature_importance`, `ml_coefficient_matrix`, `ml_selected_features`, `ml_performance`, `ml_efficiency`) plus four `pred_*` outputs all live in the Lakehouse Delta `ml.*` schema and are partitioned by table name with per-`model_version_id` rows. MLflow Spark `PipelineModel` directories remain in OneLake at `Files/ml_artifacts/{model_version_id}/{task}_lightgbm/`. The `/admin/ml-performance` page surfaces the active version, training metrics, and rolling production performance directly from the lakehouse. |
| R24 | Admin browsing of platform tables must distinguish customer CSV inputs (OneLake) from ML output / config tables (OneLake Delta) and from system tables (Cosmos DB) | [fabric/config/onelake-table-descriptions.json](fabric/config/onelake-table-descriptions.json), [api/main.py](api/main.py), [api/onelake_queries.py](api/onelake_queries.py), [src/app/services/integration-data.service.ts](src/app/services/integration-data.service.ts), [src/app/pages/data-sources/onelake-tables.page.ts](src/app/pages/data-sources/onelake-tables.page.ts), [src/app/pages/data-sources/cosmos-tables.page.ts](src/app/pages/data-sources/cosmos-tables.page.ts) | Implemented | `/admin/onelake-tables` lists the 20 customer CSV input tables plus the ML output/config Delta tables (`ml.*`, `mlcfg.*`). `/admin/cosmos-tables` (visible to App Owner + Admin only) groups the remaining Cosmos containers (`users`, `audit`, `agentchat`) and lists every table with row counts, PK, and a per-table CSV download. |
| R25 | Separate ML **design** (drift-triggered re-training of feature engineering + algorithm selection + ensemble assembly) from ML **execution** (frequent prediction scoring against the active model version) | [fabric/notebooks/](fabric/notebooks/) (01-03 design + 04-06 prediction notebooks), [src/app/pages/ml-performance/ml-performance.page.ts](src/app/pages/ml-performance/ml-performance.page.ts) | Implemented | Design notebooks (01-03) run as scheduled Fabric jobs when drift is detected: snapshot config -> feature scan -> model selection -> ensemble assembly -> stage new `model_version_id` with `status='active'` into the `ml.ml_model_registry` Lakehouse Delta table (and persist the MLflow Spark `PipelineModel` under OneLake `Files/ml_artifacts/{version_id}/{task}_lightgbm/`). Prediction notebooks (04-06) resolve the active version, load the MLflow Spark `PipelineModel`, and write the full `pred_*` prediction set to Lakehouse Delta `ml.pred_*` -- no re-training. The `/admin/ml-performance` page surfaces rolling performance and efficiency directly from `ml.ml_performance` / `ml.ml_efficiency`. |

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
The `on_part_shortages` ontology (v1) binds 20 entities to the 20 customer-provided OneLake tables and exposes 21 verifiable joins between them. A second ontology, `on_part_shortages_business` (v2), lives **alongside** v1 in the same workspace and binds 10 business-view entities to composite `bv.vw_*` views over the same physical lakehouse — v1 is intentionally preserved unchanged so the side-by-side comparison demonstrates that the Fabric IQ ontology layer is **dynamic and adaptable**. The diagram below is a condensed view of v1; see [docs/architecture/fabric-ontology.md](docs/architecture/fabric-ontology.md), [docs/architecture/erd-diagram.md](docs/architecture/erd-diagram.md), and [fabric/ontology/v2-business/README.md](fabric/ontology/v2-business/README.md) for the full v1 graph, property catalog, and the v1→v2 entity map.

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
- **Design entrypoints** (run when drift breaches the threshold; each trains exactly one task and writes one row of `ml.ml_model_registry` with `status='active'`). Triggered as scheduled Fabric jobs.
  - [fabric/notebooks/01_ml_design_risk_classifier.fabric.py](fabric/notebooks/01_ml_design_risk_classifier.fabric.py) -- binary at-risk classifier (SynapseML `LightGBMClassifier`, `isUnbalance=true`).
  - [fabric/notebooks/02_ml_design_action_recommender.fabric.py](fabric/notebooks/02_ml_design_action_recommender.fabric.py) -- 4-class action policy (SynapseML `LightGBMClassifier`, `objective="multiclass"`).
  - [fabric/notebooks/03_ml_design_demand_forecast.fabric.py](fabric/notebooks/03_ml_design_demand_forecast.fabric.py) -- next-horizon demand regression (SynapseML `LightGBMRegressor`).
- **Execution entrypoints** (run on a frequent cadence; resolve the active `model_version_id` from `ml.ml_model_registry`, load the MLflow Spark `PipelineModel` from `Files/ml_artifacts/{version_id}/{task}_lightgbm/`, score via Spark, and write the full prediction set to Lakehouse Delta `ml.pred_*`; none re-train). Notebook 06 MUST run last because it rebuilds `ml.pred_shortage_insights` by joining the other two `pred_*` tables.
  - [fabric/notebooks/04_ml_prediction_risk_classifier.fabric.py](fabric/notebooks/04_ml_prediction_risk_classifier.fabric.py) -- overwrites `ml.pred_shortage_risk`.
  - [fabric/notebooks/05_ml_prediction_action_recommender.fabric.py](fabric/notebooks/05_ml_prediction_action_recommender.fabric.py) -- overwrites `ml.pred_action_recommendation`.
  - [fabric/notebooks/06_ml_prediction_demand_forecast.fabric.py](fabric/notebooks/06_ml_prediction_demand_forecast.fabric.py) -- overwrites `ml.pred_demand_forecast` and rebuilds `ml.pred_shortage_insights`.
- All six notebooks read input tables from the schema-qualified `ecc.*`, `mdm.*`, `scm.*`, `quality.*`, `eng.*` layout of the v2 lakehouse and ML config from the `mlcfg.*` Delta schema. All ML output is written to the `ml.*` Delta schema via Spark. No Cosmos DB writes, no `%pip install`, no external auth. Scheduled execution is owned by [.github/workflows/02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml), which invokes the Fabric Jobs REST API via [scripts/run_fabric_notebook.py](scripts/run_fabric_notebook.py).
- [api/onelake_ml_reads.py](api/onelake_ml_reads.py) -- read-only API readers that load the `mlcfg.*` config tables and the `ml.*` registry/prediction tables from the OneLake SQL endpoint and surface them to the UI.
- Output tables in Lakehouse Delta `ml.*` schema (4 predictions + 7 ML diagnostics): `pred_shortage_risk`, `pred_action_recommendation`, `pred_demand_forecast`, `pred_shortage_insights`, plus `ml_model_registry`, `ml_training_metrics`, `ml_feature_importance`, `ml_coefficient_matrix`, `ml_selected_features`, `ml_performance`, `ml_efficiency`. Every row carries `model_version_id` so the registry's active version determines what the UI surfaces. MLflow Spark `PipelineModel` directories remain in OneLake at `Files/ml_artifacts/{model_version_id}/{task}_lightgbm/`.
- Customer-editable config tables in Lakehouse Delta `mlcfg.*` schema: `ml_config_model_selection`, `ml_config_feature_engineering`, `ml_config_action_paths`, `ml_config_training_params`. The Delta tables are the single source of truth; edits are made through the Fabric SQL endpoint / notebook and picked up by the design notebooks on every run.
- Input tables (customer CSV imports, 20 total) live in OneLake and are exposed at **Admin Operations -> OneLake Tables**. ML output and config tables (`ml.*`, `mlcfg.*`) are also in OneLake and accessible through the Fabric SQL endpoint. Audit, users, and agent chat system tables remain in Cosmos DB and are surfaced at **Admin Operations -> Cosmos DB Tables** (visible to App Owner + Admin only).

### Per-algorithm reference tables
Quick-reference summary of each task, its notebook pair, source features, output table + format, and the alternatives that were evaluated. The deeper formulas and algorithm-comparison detail follow in the per-problem sections below.

#### Task 1: `risk_classifier` — binary at-risk scoring

| Attribute | Value |
|---|---|
| Algorithm | SynapseML `LightGBMClassifier` (Spark) — `objective="binary"`, `isUnbalance=true`, CrossValidator-tuned over `ParamGridBuilder` |
| Description | Scores every open shortage with a calibrated `P(at-risk)` probability that drives the cockpit, the at-risk parts view, and the severity bucket roll-ups. Single distributed model trained on the full 30M+ shortage event volume. |
| Main features used | `shortage_probability_inputs`, `lead_time_days`, `supplier_health_score`, `gap_qty`, `demand_qty` — sourced from `ecc.zspm_shortages` (`gap_qty`, `demand_qty`, `days_until_need`), `mdm.parts` (`lead_time_days`), `scm.supplier_health` (`supplier_health_score`), plus rolling lag features computed in the training pipeline. Live per-version ranking lives in `ml.ml_feature_importance` (gain values). |
| Design notebook | [fabric/notebooks/01_ml_design_risk_classifier.fabric.py](fabric/notebooks/01_ml_design_risk_classifier.fabric.py) |
| Prediction notebook | [fabric/notebooks/04_ml_prediction_risk_classifier.fabric.py](fabric/notebooks/04_ml_prediction_risk_classifier.fabric.py) |
| Output prediction table | `ml.pred_shortage_risk` (Lakehouse Delta) |
| Output format + example | Numeric + class. Per-row schema: `risk_score` *(numeric, ∈ [0.0, 1.0])* + `risk_band` *(class, ∈ {LOW, MEDIUM, HIGH, CRITICAL})* + `gap_qty` *(numeric)* + `days_until_need` *(numeric)* + `model_version_id`. Example: `part_number=Z-1842, plant=PL07, risk_score=0.873, risk_band=HIGH, gap_qty=420, days_until_need=4`. |
| Model Registry alternatives | `GBTClassifier` (Spark MLlib), `RandomForestClassifier` (Spark MLlib), `LogisticRegression` (Spark MLlib), `XGBoost-on-Spark` (xgboost4j-spark). All are seeded as inactive benchmark candidates in `mlcfg.ml_config_model_selection`; ops promote one to active by editing the Delta table. |
| Pros / cons of alternatives | `GBTClassifier`: zero extra deps + proven scalability, **but** no native `isUnbalance` equivalent and slower per-iteration than LightGBM histogram splits. `RandomForestClassifier`: stable on noisy panels + explainable feature importance, **but** lower predictive lift than gradient boosting on this feature frame. `LogisticRegression`: signed coefficients populate `ml.ml_coefficient_matrix` and are highly interpretable, **but** underfits without heavy non-linear feature engineering. `XGBoost-on-Spark`: strong predictive lift, **but** extra cluster dependencies versus SynapseML LightGBM (pre-installed on every Fabric Spark pool). |
| Chosen | SynapseML `LightGBMClassifier(Spark)` — native `isUnbalance=true` removes the need for row-level resampling, histogram-binned splits scale linearly to 30M+ rows, and the single `pyspark.ml.Pipeline` (Imputer median + StringIndexer `handleInvalid="keep"` + VectorAssembler + LightGBM) serves both training and scoring with no train/serve skew. Registered as `LightGBMClassifier(Spark) \| model_id = lgbm_spark \| ensemble_weight = 1.0`. |

#### Task 2: `action_recommender` — 4-class mitigation policy

| Attribute | Value |
|---|---|
| Algorithm | SynapseML `LightGBMClassifier` (Spark) — `objective="multiclass"` over the 4 mitigation paths, CrossValidator-tuned over `ParamGridBuilder` |
| Description | Recommends one of 4 mitigation paths per open shortage — **A**: Expedite supplier allocation, **B**: Pull regional buffer stock, **C**: Re-sequence production, **D**: Monitor only — with per-class confidence and a USD impact estimate. Drives the AI Action Queue with SPM-approval feedback flowing back into the next redesign via `POST /agent/feedback`. |
| Main features used | `shortage_probability_inputs`, severity buckets, `lead_time_days`, `supplier_health_score` — sourced from `ml.pred_shortage_risk` (`risk_score`, `risk_band`), `ecc.zspm_shortages` (severity, `gap_qty`), `mdm.parts` (`lead_time_days`), `scm.supplier_health` (`supplier_health_score`). Live per-class gain ranking lives in `ml.ml_feature_importance`. |
| Design notebook | [fabric/notebooks/02_ml_design_action_recommender.fabric.py](fabric/notebooks/02_ml_design_action_recommender.fabric.py) |
| Prediction notebook | [fabric/notebooks/05_ml_prediction_action_recommender.fabric.py](fabric/notebooks/05_ml_prediction_action_recommender.fabric.py) |
| Output prediction table | `ml.pred_action_recommendation` (Lakehouse Delta) |
| Output format + example | Class + numeric. Per-row schema: `recommended_path` *(class, ∈ {A, B, C, D})* + `expected_impact_usd` *(numeric, USD)* + per-class probabilities (4 numeric columns) + `rationale` *(string, model-generated)* + `model_version_id`. Example: `part_number=Z-1842, plant=PL07, recommended_path=A, expected_impact_usd=128400, p_A=0.61, p_B=0.22, p_C=0.11, p_D=0.06, rationale="Lead time 4d < need 4d; expedite supplier"`. |
| Model Registry alternatives | `RandomForestClassifier(multiclass)` (Spark MLlib), `LogisticRegression(multinomial)` (Spark MLlib), contextual bandits / reinforcement learning, causal uplift / treatment-effect models, learning-to-rank (LambdaMART). |
| Pros / cons of alternatives | `RandomForestClassifier(multiclass)`: zero extra deps + explainable feature importance, **but** lower predictive lift on imbalanced path classes and slower per-iteration. `LogisticRegression(multinomial)`: signed coefficients per class populate `ml.ml_coefficient_matrix` for explainability, **but** underfits non-linear interactions across operational features. Contextual bandits / RL: improves long-run policy through online exploration/exploitation, **but** exploration risk + higher safety and governance complexity. Causal uplift: closer to true incremental treatment effect, **but** strong assumptions and counterfactual data requirements. Learning-to-rank: directly optimizes ranking quality, **but** needs high-quality relevance labels and ranking pipelines. |
| Chosen | SynapseML `LightGBMClassifier(Spark,multiclass)` — a single multiclass model emits per-class probabilities directly (no policy/outcome decomposition to maintain), histogram-binned splits scale linearly to 30M+ rows, and SPM approvals/rejections from the AI Action Queue flow back through `/agent/feedback` into the next redesign as a continuous-retraining signal. Registered as `LightGBMClassifier(Spark,multiclass) \| model_id = lgbm_spark \| ensemble_weight = 1.0`. Weighted F1 / weighted precision / weighted recall are evaluated via `MulticlassClassificationEvaluator`. |

#### Task 3: `demand_forecast` — next-horizon shortage-rate regression

| Attribute | Value |
|---|---|
| Algorithm | SynapseML `LightGBMRegressor` (Spark), CrossValidator-tuned over `ParamGridBuilder` (`numLeaves`, `learningRate`, `numIterations`) |
| Description | Predicts the next-period plant-level shortage rate (target = `demand_qty / shortage_rate`) from rolling demand, on-hand, lead-time, and lagged shortage signals to give SPMs a forward signal before material shortages impact production. Single distributed model trained on the full 30M+ shortage event volume. **Notebook 06 MUST run last** because it rebuilds `ml.pred_shortage_insights` by joining the other two `pred_*` tables. |
| Main features used | `rolling_demand_*`, `mean_lead_time`, `lag_*_rate`, `supplier_health_score` — sourced from `ecc.zspm_shortages` (rolling demand, lag rates, `gap_qty`), `mdm.parts` (`mean_lead_time`), `scm.supplier_health` (`supplier_health_score`). Live per-version gain ranking lives in `ml.ml_feature_importance`. |
| Design notebook | [fabric/notebooks/03_ml_design_demand_forecast.fabric.py](fabric/notebooks/03_ml_design_demand_forecast.fabric.py) |
| Prediction notebook | [fabric/notebooks/06_ml_prediction_demand_forecast.fabric.py](fabric/notebooks/06_ml_prediction_demand_forecast.fabric.py) (runs last; also rebuilds `ml.pred_shortage_insights`) |
| Output prediction table | `ml.pred_demand_forecast` (Lakehouse Delta) — plus a rebuild of `ml.pred_shortage_insights` from the joined `pred_*` set |
| Output format + example | Numeric only (point estimate + confidence interval). Per-row schema: `forecast_qty` *(numeric, units/week)* + `forecast_low` *(numeric, CI lower bound)* + `forecast_high` *(numeric, CI upper bound)* + `forecast_week_starting` *(date, ISO Monday)* + `forecast_horizon_weeks` *(numeric, 1..N)* + `model_version_id`. Example: `part_number=Z-1842, plant=PL07, forecast_week_starting=2025-01-13, forecast_horizon_weeks=4, forecast_qty=1820, forecast_low=1605, forecast_high=2042`. |
| Model Registry alternatives | `GBTRegressor` (Spark MLlib), `RandomForestRegressor` (Spark MLlib), `LinearRegression` (Spark MLlib), `ARIMA` / `SARIMA` / `Prophet` (per-series), `XGBoost-on-Spark` (xgboost4j-spark), single-machine `sklearn` / `XGBoost`. |
| Pros / cons of alternatives | `GBTRegressor`: zero extra deps + proven scalability, **but** slower per-iteration than LightGBM histogram splits and weaker on sparse categorical features. `RandomForestRegressor`: stable on noisy panels + explainable feature importance, **but** lower predictive lift than gradient boosting on this feature frame. `LinearRegression`: signed coefficients populate `ml.ml_coefficient_matrix`, **but** underfits non-linear operational dynamics. `ARIMA` / `SARIMA` / `Prophet`: interpretable trend/seasonality diagnostics, **but** per-series fitting does not scale to thousands of (plant, part) panels and ignores rich exogenous features. `XGBoost-on-Spark`: strong predictive lift, **but** extra cluster dependencies versus SynapseML LightGBM. Single-machine `sklearn` / `XGBoost`: easy local iteration, **but** cannot scale to the 30M+ row prod feature frame and introduces train/serve skew. |
| Chosen | SynapseML `LightGBMRegressor(Spark)` — histogram-binned splits scale linearly to 30M+ rows (unlike per-series classical models or single-machine sklearn), native sparse + categorical handling plus `featureFraction` / `baggingFraction` for variance reduction removes the need for a hand-rolled blender, and the same `pyspark.ml.Pipeline` (Imputer median + StringIndexer `handleInvalid="keep"` + VectorAssembler + LightGBM) trains and scores with no train/serve skew. Registered as `LightGBMRegressor(Spark) \| model_id = lgbm_spark \| ensemble_weight = 1.0`. Headline metrics: RMSE / MAE / R². |

### Problem 1: Forecasting next-horizon shortage rate
Goal:
- Predict $\hat{y}_{t+1}$, the next-period shortage rate, from plant-level lag, rolling, and operational features.

Chosen approach:
- Single distributed SynapseML `LightGBMRegressor` trained on Spark, CrossValidator-tuned over a `ParamGridBuilder` grid.

Why this was chosen:
- Histogram-binned LightGBM splits scale linearly to the full prod feature frame (30M+ shortage rows), unlike per-series classical models or single-machine sklearn estimators.
- Native sparse + categorical handling, plus `featureFraction` / `baggingFraction` for variance reduction, removes the need for a hand-rolled blender.
- Wrapped in a `pyspark.ml.Pipeline` (Imputer median + StringIndexer `handleInvalid="keep"` + VectorAssembler) so the same Pipeline object trains and scores — no train/serve skew.

Core formulas:
- Single-model error metrics:
$$
MAE = \frac{1}{n}\sum_{i=1}^{n}|y_i - \hat{y}_i|,\qquad
RMSE = \sqrt{\frac{1}{n}\sum_{i=1}^{n}(y_i - \hat{y}_i)^2}
$$
- LightGBM gradient boosting update (regression, MSE objective):
$$
F_t(x) = F_{t-1}(x) + \eta \cdot h_t(x),\qquad
h_t = \arg\min_h \sum_i \big(y_i - F_{t-1}(x_i) - h(x_i)\big)^2
$$

How training is implemented:
- `CrossValidator` (`pyspark.ml.tuning.CrossValidator`) with `RegressionEvaluator(metricName="rmse")` over a `ParamGridBuilder` grid (`numLeaves`, `learningRate`, `numIterations`).
- Single learner per task (`ensemble_weight = 1.0`); LightGBM's internal bagging handles within-model variance reduction.
- MLflow Spark logs the run; the trained `PipelineModel` is saved under `Files/ml_artifacts/{model_version_id}/demand_forecast_lightgbm/` and pointed at by the active row in `ml.ml_model_registry`.

Algorithm comparison (forecasting):

| Algorithm family | Use case fit | Pros | Cons | Selection note |
|---|---|---|---|---|
| **Chosen:** `LightGBMRegressor` (SynapseML on Spark, CrossValidator-tuned) | Distributed tabular forecasting at 30M+ row scale with rich exogenous features | Histogram splits scale linearly; native sparse/categorical handling; bagging + featureFraction reduce variance; single MLflow Spark model serves the prediction notebook | Lower native temporal interpretability than classical statistical models — mitigated by `ml_feature_importance` gain rankings | Chosen — currently trained by `03_ml_design_demand_forecast.fabric.py` |
| `GBTRegressor` (Spark MLlib) | Spark-native gradient boosting benchmark on the same feature frame | Zero extra dependencies (pyspark.ml only); proven scalability | Slower per-iteration than LightGBM histogram splits; weaker on sparse categorical features | Seeded as inactive benchmark candidate in `ml_config_model_selection` |
| `RandomForestRegressor` (Spark MLlib) | Variance-reducing tree ensemble baseline | Stable on noisy panels; explainable feature importance | Lower predictive lift than gradient boosting on this feature frame | Seeded as inactive benchmark candidate |
| `LinearRegression` (Spark MLlib) | Linear governance baseline | Signed coefficients populate the `ml.ml_coefficient_matrix` view | Underfits non-linear operational dynamics | Inactive governance baseline |
| `ARIMA` / `SARIMA` / `Prophet` (per-series) | Classical univariate or seasonal baselines | Interpretable trend / seasonality diagnostics | Per-series fitting does not scale to thousands of (plant, part) panels; ignores rich exogenous features | Benchmark families for segmented plants only |
| `XGBoost on Spark` (xgboost4j-spark) | Alternative distributed gradient boosting | Strong predictive lift on tabular data | Extra cluster dependencies vs SynapseML LightGBM (pre-installed on every Fabric Spark pool) | Dropped due to dependency overhead vs LightGBM parity |
| Single-machine `sklearn` / `XGBoost` | Small-data prototypes | Easy local iteration | Cannot scale to the 30M+ row prod feature frame; introduces train/serve skew vs the Spark prediction notebook | Not used in production |

### Problem 2: Risk classification (binary `is_at_risk`)
Goal:
- Binary: predict whether an open shortage will hit the at-risk band, with a calibrated probability that drives the cockpit + at-risk parts views.

Chosen approach:
- Single distributed SynapseML `LightGBMClassifier` (`objective = "binary"`, `isUnbalance = true`) trained on Spark, CrossValidator-tuned.

Why this was chosen:
- `isUnbalance=true` handles class imbalance natively (no row-level resampling required).
- Histogram splits scale to the full event volume; bagging controls variance.
- Same `pyspark.ml.Pipeline` (Imputer + StringIndexer + VectorAssembler) serves training and scoring.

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
| **Chosen:** `LightGBMClassifier` (SynapseML on Spark, binary, `isUnbalance=true`) | Distributed binary risk scoring at 30M+ row scale with imbalanced classes | Histogram splits scale linearly; native `isUnbalance` handling; bagging + featureFraction reduce variance; single MLflow Spark model serves the prediction notebook | Less interpretable than linear baselines — mitigated by `ml_feature_importance` gain | Chosen — currently trained by `01_ml_design_risk_classifier.fabric.py` |
| `GBTClassifier` (Spark MLlib) | Spark-native gradient boosting benchmark | Zero extra dependencies; proven scalability | No native `isUnbalance` equivalent; slower per-iteration than LightGBM histogram splits | Seeded as inactive benchmark candidate |
| `RandomForestClassifier` (Spark MLlib) | Variance-reducing tree ensemble baseline | Stable on noisy panels; explainable feature importance | Lower predictive lift than gradient boosting on this feature frame | Seeded as inactive benchmark candidate |
| `LogisticRegression` (Spark MLlib) | Linear governance baseline | Signed coefficients populate the `ml.ml_coefficient_matrix` view | Underfits without advanced non-linear feature engineering | Inactive governance baseline |
| `XGBoost on Spark` (xgboost4j-spark) | Alternative distributed gradient boosting | Strong predictive lift | Extra cluster dependencies vs SynapseML LightGBM | Dropped due to dependency overhead |
| Single-machine `sklearn` / `XGBoost` | Small-data prototypes | Easy local iteration | Cannot scale to 30M+ row feature frame | Not used in production |

### Problem 3: Prescriptive recommendation ranking (4-class action policy)
Goal:
- Recommend one of 4 mitigation paths per open shortage (A: Expedite supplier allocation, B: Pull regional buffer stock, C: Re-sequence production, D: Monitor only) with per-class confidence.

#### Where the 4 paths come from (customer source)
The 4-path catalog is **driven by the customer's severity vocabulary, not inferred from any OneLake input table**. The label set traces back to two MVP source documents:

- **AI Driven Shortage Prediction and resolution** (customer Word draft) §4.3 — *"Recommendation (Prescriptive AI): Determine the most effective resolution action based on historical outcomes and context."* (No explicit path names given.)
- **MS Ontology POC Materials 1.pptx, slide 7 — "Shortage clearing events (not exhaustive)"** — defines **13 events in 3 categories** (Supplier, Internal, Demand). Slide 9 then asks the MVP to *"Predict likelihood of resolving open shortages with one or combination of multiple shortage clearing events on the slide above."*

The 5 customer severity bands (`BRICKRED, BLACK, RED, YELLOW, GREEN`) come directly from `ecc.zspm_shortages.ztype`. Two of them (BRICKRED + BLACK = "Critical") share the same path, so 5 severities collapse to **4 mitigation paths**. The mapping is the single source of truth in [api/config/severity_vocabulary.json](api/config/severity_vocabulary.json) and is projected into the Lakehouse Delta table `mlcfg.ml_config_action_paths` by [scripts/seed_mlcfg_delta_tables.py](scripts/seed_mlcfg_delta_tables.py). The notebooks read that Delta table at runtime to build the class vocabulary — see [fabric/notebooks/02_ml_design_action_recommender.fabric.py](fabric/notebooks/02_ml_design_action_recommender.fabric.py) (train) and [fabric/notebooks/05_ml_prediction_action_recommender.fabric.py](fabric/notebooks/05_ml_prediction_action_recommender.fabric.py) (score).

| Path | Severity (`ecc.zspm_shortages.ztype`) | Project label ([severity_vocabulary.json](api/config/severity_vocabulary.json)) | Customer slide 7 clearing event(s) — verbatim | Driver | Source systems |
|---|---|---|---|---|---|
| **A** | BRICKRED + BLACK (Critical) | *Expedite Alternate Source* | **Supplier › Expedite / consignment** — *"New PO during lead time at premium cost or consignment bins drawn down"* ▸ combined with **Supplier › Sub-tier issue resolution** — *"Supplier escalates within their own supply chain or finds alternate source"* | SBM | MyLam, consignment system, MAST, email/phone |
| **B** | RED (High) | *Pull Regional Buffer Stock* | **Internal › Cross-site reallocation** — *"Inventory exists at another Lam site and is transferred"* ▸ combined with **Internal › Spares inventory pull** — *"Parts held in spares depot are pulled to fulfill shortage"* | SCNP + Factory Support | Kinaxis, SAP, WMS, MAST |
| **C** | YELLOW (Medium) | *Re-sequence Production* | **Demand › Demand change (PPPC)** — *"Push, pull, place, or cancel change removes or shifts requirement; automatic resolution"* ▸ combined with **Internal › Pegging change** — *"Inventory reallocated across demands, pushing due date out for associated part"* | SCNP | SAP, Kinaxis |
| **D** | GREEN (Low) | *Monitor Only* | **Supplier › Supplier data update** — *"SBM contacted supplier and supplier hadn't updated system (not a real shortage)"* — watch-list, no active intervention | SBM | MyLam, MAST |

Customer clearing events not promoted to a top-level path label (the Recommendation Copilot can still suggest them as secondary tactics within an existing path):

| Customer event (slide 7) | Description (verbatim) | Naturally rolls into |
|---|---|---|
| Supplier intervention | *"SBM contacts suppliers directly and supplier commits to earlier delivery date"* | Path A (precursor to Expedite) |
| Problem report resolution | *"Part was not originally available due to quality or engineering issue"* | Path A (when severity is high) |
| Substitute part identification | *"Approved alternate part found and substituted"* | Path B |
| De-kitting upper assemblies | *"Parts exist inside higher-level assembly that can be broken down"* | Path B |
| Engineering stock pull | *"Engineers test and hold parts that can be requisitioned to fill shortage"* | Path B |
| In-house fabrication | *"Manufacturing can build specific parts internally"* | Path B |

Why 4 and not 13:
- The customer ask in slide 9 explicitly allows *"one or combination of multiple shortage clearing events"* — so the path catalog is open.
- 4 paths give the multiclass `action_recommender` a balanced class vocabulary with enough training rows per class and map 1:1 to the 4 KPI tiles (Critical / High / Medium / Low) on the cockpit.
- The catalog is **customer-editable**: adding a fifth path (for example, promoting "Substitute part identification" to its own Path E) is a JSON edit in [api/config/severity_vocabulary.json](api/config/severity_vocabulary.json) plus a re-run of [scripts/seed_mlcfg_delta_tables.py](scripts/seed_mlcfg_delta_tables.py) — no notebook or UI code changes required.

Chosen approach:
- Single distributed SynapseML `LightGBMClassifier` with `objective = "multiclass"` over the 4-path label, trained on Spark and CrossValidator-tuned.

Why this was chosen:
- A single multiclass model emits per-class probabilities directly — no policy/outcome decomposition to maintain.
- Same scaling and Pipeline story as Problem 2; `weightedF1` / `weightedPrecision` / `weightedRecall` are evaluated via `MulticlassClassificationEvaluator` and logged to MLflow + Cosmos `ml_training_metrics`.
- SPM approvals / rejections from the AI Action Queue are written back via `/agent/feedback` and consumed by the next redesign as a continuous-retraining signal.

Core formulas:
- Per-class probability used for ranking:
$$
\hat{p}_c(x) = P(path = c \mid x),\qquad
\text{recommended\_path}(x) = \arg\max_c \hat{p}_c(x)
$$
- Architectural decision score (business weighting layered over the model probability):
$$
score = 0.5 \times \hat{p}_c(x) + 0.3 \times TimeFitness + 0.2 \times CostFitness
$$

Algorithm comparison (prescriptive recommendation):

| Algorithm family | Use case fit | Pros | Cons | Selection note |
|---|---|---|---|---|
| **Chosen:** `LightGBMClassifier(Spark,multiclass)` over 4 mitigation paths | Distributed multiclass action policy at 30M+ row scale with human-in-loop feedback | Single model emits per-class probabilities; histogram splits scale linearly; SPM approvals flow back through `/agent/feedback` into retraining | Less interpretable than linear baselines — mitigated by `ml_feature_importance` gain rankings per class | Chosen — currently trained by `02_ml_design_action_recommender.fabric.py` |
| `RandomForestClassifier(SparkML,multiclass)` | Spark-native multiclass baseline | Zero extra dependencies; explainable feature importance | Lower predictive lift on imbalanced path classes | Seeded as inactive benchmark candidate |
| `LogisticRegression(SparkML,multinomial)` | Linear multiclass governance baseline | Signed coefficients per class populate the `ml.ml_coefficient_matrix` view for explainability | Underfits non-linear interactions across operational features | Inactive governance baseline |
| Contextual bandits / reinforcement learning | Continuous online policy optimization | Improves long-run policy via exploration / exploitation | Exploration risk, safety controls, higher governance burden | Future-state maturity path |
| Causal uplift / treatment-effect models | Estimate incremental impact of an action | Closer to causal action effect | Strong assumptions and counterfactual data requirements | High-value when intervention-effect estimation matures |
| Learning-to-rank (LambdaMART, pairwise ranking) | Directly optimize ranking quality | Good top-k ranking performance | Needs high-quality relevance labels and ranking pipelines | Strong option once ranking labels mature |

### Scalability and ML engineering best practices in source code
The pipeline targets Fabric Spark pools and is engineered for the full prod data volume (30M+ shortage rows). Patterns shared across the six task notebooks under `fabric/notebooks/` (01-03 design + 04-06 prediction):

- **End-to-end `pyspark.ml.Pipeline`** wraps every model so the exact same DAG (Imputer + StringIndexer + VectorAssembler + LightGBM estimator) is used for both training and scoring — no train/serve skew.
- **Distributed gradient boosting via SynapseML** (`synapse.ml.lightgbm.LightGBMClassifier` / `LightGBMRegressor`) with `numIterations`, `numLeaves`, `learningRate`, `featureFraction`, `baggingFraction`, `baggingFreq`, and `isUnbalance` (binary) / `objective="multiclass"` (action policy) for native class handling — no row-level resampling.
- **Preprocessing on Spark**:
  - `Imputer(strategy="median")` for numeric features,
  - `StringIndexer(handleInvalid="keep")` for categorical features (unseen labels at scoring time map to a dedicated index, never raise),
  - `VectorAssembler` to materialise the feature vector.
- **Hyperparameter tuning** via `pyspark.ml.tuning.CrossValidator` + `ParamGridBuilder`, parallelised across the Spark executors (notebook parameter: `parallelism = 4`, `cv_folds = 3` by default — bump folds for higher accuracy on bigger pools).
- **Metrics** via `BinaryClassificationEvaluator` (AUC / AUPRC), `MulticlassClassificationEvaluator` (weighted F1 / precision / recall), and `RegressionEvaluator` (RMSE / MAE / R²).
- **MLflow Spark tracking** (`mlflow.spark.log_model`) writes the trained `PipelineModel` to OneLake under `Files/ml_artifacts/{model_version_id}/{task}_lightgbm/` and appends a row per task to the Lakehouse Delta `ml.ml_model_registry` table carrying the URI plus `ensemble_weight = 1.0` and `status = "active"` (single-active invariant).
- **Date-column pushdown** on the source Delta reads (`zspm_shortages`, `marc`, `mbew`, `mdkp`, `zmmforecast`, `supplier`, `rpt_purchase_orders`, `rpt_nci_legacy`) so the feature frame is built from only the relevant window — no whole-table scans.
- **Horizontal scaling**: a Fabric small Spark pool completes a full design run (3 tasks, CrossValidator-tuned) in ~15-25 minutes on 30M rows. Bump the pool size to shorten the CV; the notebooks contain no driver-side `collect()` of the feature frame.
- **Lakehouse-only writes**: all ML output (registry rows, metrics, feature importance, predictions) is written to Lakehouse Delta via Spark. No Cosmos DB writes, no `%pip install`, no external auth. The notebooks run entirely within the default lakehouse the notebook is attached to.

Useful notebook parameters (override at run time via the Fabric notebook parameter cell):
- `cv_folds` — number of CrossValidator folds (default 3; raise to 5+ on bigger pools for accuracy).
- `parallelism` — CrossValidator parallel model count.
- `sample_fraction` — stratified-sample fraction for fast iterations (default 1.0 = full data).
- `date_from` / `date_to` — restrict the feature window (`YYYYMMDD`).
- `aggregate_children` — pre-aggregate PO + NCI tables at SQL pushdown time.
- `dry_run` — skip MLflow + Delta writes (smoke-test mode).

## Semantic Model and Ontology

![Ontology Process Diagram](docs/Ontology%20Process%20Diagram.png)

- TTL ontology artifact: [fabric/ontology/fabric_iq_ontology.ttl](fabric/ontology/fabric_iq_ontology.ttl)
- Ontology item source-of-truth (entities + relationships): [fabric/ontology/entities/](fabric/ontology/entities)
- Semantic model artifact: [fabric/semantic-model/fabric_iq_semantic_model.json](fabric/semantic-model/fabric_iq_semantic_model.json)

Ontology deployment behavior:
- A native Fabric **Ontology item** (preview) named `on_part_shortages` is deployed into the workspace via `scripts/deploy_fabric_ontology.py` (invoked by `fabric/deploy/deploy-fabric-components.ps1`).
- The script is idempotent: it looks up the ontology by display name and either creates it or overwrites its definition (`updateDefinition?updateMetadata=True`), so re-runs converge to the source-of-truth tree under `fabric/ontology/entities/`.
- The TTL artifact is also published as a OneLake file under `Files/deployment/ontology/` for downstream SPARQL/RDF tooling.

### v2 — `on_part_shortages_business` (business-view ontology)

A second ontology, **`on_part_shortages_business`** (v2), is published as a sibling to v1 in the same Fabric workspace. It was authored in response to seven customer enhancement asks from the 2026-06-04 demo (LAM Research technical IT). v1 is intentionally not modified — the v1/v2 side-by-side **is** the demonstration that the Fabric IQ ontology layer is dynamic and adaptable.

Key differences:

| Aspect                     | v1 — `on_part_shortages`                        | v2 — `on_part_shortages_business`                              |
|----------------------------|-------------------------------------------------|------------------------------------------------------------------|
| Entity count               | 20                                              | 10                                                               |
| Binding kind               | 1:1 to raw OneLake tables (`ecc`, `mdm`, …)     | Composite / virtual views (`bv.vw_*`) over the same lakehouse    |
| Clearing events            | Column on `ShortageEvent`                       | First-class `ClearingEvent` entity (timeline, days-to-clear)     |
| Top recommendation         | Only top action exposed                         | `ClearingPathOption` ranks all four candidate paths per shortage |
| Machine config chain       | 5 entities (head → item → detail → product)     | Collapsed into one `MachineBuild` business view                  |
| Lakehouse                  | `lh_part_shortages_v2` (raw schemas)            | `lh_part_shortages_v2` + `bv` view schema                        |
| Materialization notebook   | n/a                                             | `07_materialize_business_views` (Ontology v2 folder)             |

Full design + entity catalog: [fabric/ontology/v2-business/README.md](fabric/ontology/v2-business/README.md). View definitions: [fabric/ontology/v2-business/views/](fabric/ontology/v2-business/views).

### Fabric workspace folder layout

The Fabric workspace is organized into six folders so the (now 31-item) inventory is browseable. The deployment script [fabric/deploy/deploy-fabric-components.ps1](fabric/deploy/deploy-fabric-components.ps1) ensures these folders exist on every run and places newly-created items into the right folder (idempotent; honors Fabric's move-endpoint rate limit + skips the auto-generated Ontology child items that follow the parent automatically).

| Folder         | Contents                                                                                                            |
|----------------|---------------------------------------------------------------------------------------------------------------------|
| *(root)*       | `lh_part_shortages_v2` (Lakehouse + SQLEndpoint), `wh_part_shortages` (Warehouse) — the live data plane             |
| `ML Notebooks` | `01_ml_design_risk_classifier` … `06_ml_prediction_demand_forecast` — model training + scoring notebooks            |
| `Ontology v1`  | `on_part_shortages` (+ auto-gen GraphModel + Lakehouse + SQLEndpoint as child items)                                |
| `Ontology v2`  | `on_part_shortages_business` (+ children) and the `07_materialize_business_views` notebook that builds `bv.vw_*`    |
| `Reporting`    | 2 Dashboards (`Shortages Executive`, `SPM Feedback and Resolution`), 2 Reports, `sm_part_shortages` semantic model  |
| `Agents`       | `agent_part_shortages` (DataAgent), `opsAgent_part_shortages` (OperationsAgent), `ApproveClearingPath`, `DailyBrief` Reflexes |
| `old`          | `lh_part_shortages_old` (retired Lakehouse + SQLEndpoint), `ml_design_pipeline` + `ml_design_smoke` MLExperiments    |

One-time folder reorganization of a pre-existing workspace was performed by two helper scripts and is captured for reuse:
- [scripts/_organize_fabric_workspace.ps1](scripts/_organize_fabric_workspace.ps1) — Phase 1: create `ML Notebooks` + `old`, move the 6 design/prediction notebooks, archive the retired lakehouse, delete orphan GraphModels/Lakehouses from earlier ontology deploys.
- [scripts/_organize_fabric_workspace_phase2.ps1](scripts/_organize_fabric_workspace_phase2.ps1) — Phase 2: create `Ontology v1`, `Ontology v2`, `Reporting`, `Agents`; move all remaining items with 429-aware retry pacing.

Fabric Folders API gotchas (captured in both helpers and in the deploy script):
- An Ontology item auto-generates three child items (`*_graph_<hash>` GraphModel, `*_lh_<hash>` Lakehouse, and a matching SQLEndpoint). They are **not** independently movable — `POST /items/{id}/move` returns 400 — but they follow the parent Ontology automatically.
- The move endpoint rate-limits aggressively (~5–6 ops per burst, then 429). Pace each call ~1.5s apart and retry honoring `Retry-After`.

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
The Ontology Explorer page (`/docs/data-sources/ontology-explorer`) ships with a **Generate Word Document** action that produces a portable `.docx` of the entire ontology directly in the browser -- no API call, no server round-trip. The exported document includes:

1. **Title page** with ontology name, namespace, lakehouse, entity / relationship counts, and generation timestamp.
2. **Overview** -- the catalog description.
3. **Entity Relationship Diagram** -- the live ERD SVG from the page is rasterized to PNG and embedded as Figure 1.
4. **Fabric IQ screenshots** -- the three reference captures from `docs/Screenshots/Fabric IQ Ontology/` (`ShortageEvent.png`, `MaterialPlant.png`, `MachineConfigHeader.png`), each captioned.
5. **Bound OneLake Tables** -- entity -> source table -> domain -> description mapping for all 20 entities.
6. **Relationships** -- every directed relationship with from/to entity, source table, description, and join keys.
7. **Entities and Attributes** -- one section per entity with description, source-table binding, and a full field table (name, type, description) with primary-key fields flagged.

Implementation:
- Browser-side generator: [src/app/pages/data-sources/ontology-document.service.ts](src/app/pages/data-sources/ontology-document.service.ts) (uses [`docx`](https://docx.js.org/) + [`file-saver`](https://github.com/eligrey/FileSaver.js)).
- UI wiring: [src/app/pages/data-sources/ontology-explorer.page.ts](src/app/pages/data-sources/ontology-explorer.page.ts) / [.html](src/app/pages/data-sources/ontology-explorer.page.html).
- Screenshot assets exposed at runtime under `/assets/ontology-screenshots/` via the build-time copy rule in [angular.json](angular.json).
- Source of truth: [src/app/pages/data-sources/ontology-catalog.generated.ts](src/app/pages/data-sources/ontology-catalog.generated.ts) (regenerated by `scripts/build_ontology_artifacts.py`).

Output file name pattern: `fabric-iq-ontology-on_part_shortages-<utc-timestamp>.docx`.

### Users Guide Word Document Export
The Home page (`/home`) hero card ships with a **Download Users Guide (DOCX)** button that produces a portable, fully branded users guide in the browser -- no API call, no server round-trip. Every page carries a right-aligned **Microsoft logo header** and a centered footer with the system name plus *"prepared by Michael Yaacoub | Sr Solution Engineer"* and live **Page X of Y** numbering. The exported document includes:

1. **Title page** with system name, tagline, and generation timestamp.
2. **Login & Authentication** -- sign-in flow screenshot, role matrix (Admin / Business User / Read-Only / Auditor) and the supported authentication methods (Email + One-Time Password, Microsoft Entra ID).
3. **Business Operations** -- every business-side surface (Operations Cockpit, Shortage Insights, At-Risk Parts, Supplier Health, Pipeline Health, Action Recommendations, Feedback Learning, Fabric Data Agent, Recommendation Copilot, Foundry Orchestrator, Prompt Lab, ...) with a captioned screenshot for each page.
4. **Admin Operations** -- User Management, ML Configuration (Model Selection, Feature Engineering, Action Paths), Login Audit, OneLake Tables browser, and the Packaging Center.
5. **System Documentation** -- Architecture diagram, Solution Dataflow, ML Algorithms tab, Ontology Explorer, Application URLs, and the bundled README/Prompts surfaces.
6. **Foundry Agents** -- three captures from the Foundry portal (Fabric Data Agent skill, Foundry orchestrator project, Recommendation Copilot deployment).
7. **Fabric Items** -- Fabric workspace items capture and three Ontology captures (`ShortageEvent`, `MaterialPlant`, `MachineConfigHeader`).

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
| Daily Brief | `fabric-data-agent` (narrative) + OneLake topics (tables/charts) | Live | `/daily-brief` | Auto-loaded operations briefing combining a Fabric Data Agent executive summary with deterministic OneLake KPI tiles, severity pie + plant bar charts, Top 10 at-risk parts grouped by plant, shortages sorted by severity with recommended actions, and a Path A/B/C/D playbook. Includes a multi-select Send Email modal that ships the fully formatted HTML brief (with inline charts) to any subset of users in the users table via Azure Communication Services. |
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
- Prompt lab supports load, edit, copy, execute, history -- and now **Try in Chat** (pushes the prompt into the floating chat assistant and auto-sends).
- API call includes prompt, optional session identifier, model metadata, auth mode, and a `tool` key that selects the system prompt persona.
- Response contract includes assistant output with optional session and trace identifiers and the `tool` echo.

Private endpoint policy for Foundry:
- Foundry traffic is routed through private endpoint and private DNS resolution.
- Public network access to Foundry is disabled in runtime posture.
- Deployment checks validate Foundry private endpoint and DNS resource presence before promotion.

## AI Agents in Business Operations

The business operations subsite hosts three production agent surfaces plus a floating chat companion. All three are backed by **persistent Microsoft Foundry agents** (`fabric-data-agent`, `foundry-orchestrator`, `chat-assistant`) provisioned by [scripts/provision_foundry_agents.ps1](scripts/provision_foundry_agents.ps1). Each agent carries its own business-language instructions plus the `fabric_dataagent_preview` tool, so every chat turn is grounded in the live parts-shortages warehouse via the Microsoft Fabric data agent.

`POST /api/agents/chat` selects the agent by the `tool` field in the request body, then invokes the **Foundry threads/runs API** (`POST /threads` -> `POST /threads/{id}/messages` -> `POST /threads/{id}/runs` -> poll -> read messages). Because the routing is agent-resident, the same agent definition serves the Fabric IQ web UI **and** any Microsoft Teams or M365 Copilot package built from the [Packaging Console](src/app/pages/packaging/packaging.page.ts) -- operators get identical answers across every surface. The legacy chat-completion path remains as a soft fallback for local dev or short Foundry outages.

### Surfaces

1. **Fabric Data Agent** (`/fabric-data-agent`) -- live chat console for natural-language access to Microsoft Fabric OneLake. Uses `tool: "fabric-data-agent"`. The page now includes 12 quick-start prompts and a direct **Open Fabric AI Skill** link that opens the managed Power BI AI Skill URL in a new tab.
2. **Daily Brief** (`/daily-brief`) -- auto-loaded executive briefing for operations leaders. On open the page (a) calls the `fabric-data-agent` once for a business-language narrative (live badge if grounded, fallback badge if the agent is offline) and (b) fans out to five OneLake topics (`shortageKpis`, `shortageSeverity`, `topAtRiskParts`, `shortagesBySeverity`, `shortagesByPlant`) to render KPI tiles, a severity pie chart, a plant bar chart, a Top 10 at-risk-parts table grouped by plant, a shortages-sorted-by-severity table with recommendation explanations, and a Path A/B/C/D recommended-actions playbook sourced from [api/config/severity_vocabulary.json](api/config/severity_vocabulary.json). Operators click **Send Email** to open a multi-select modal listing every user in the users table (all selected by default, with a searchbar and select-all / clear controls) and dispatch the same HTML brief -- with inline-rendered chart images and styled tables -- to the chosen subset via `POST /api/briefing/send-email`. The backend relays each message through Azure Communication Services (`AUTH_ACS_CONNECTION_STRING` + `AUTH_ACS_SENDER_ADDRESS`) and returns a per-recipient success/failure summary.
3. **Foundry Orchestration Agent** (`/ai-agents`) -- live chat console for multi-step shortage response coordination, escalation drafting, and mitigation path comparison. Uses `tool: "foundry-orchestrator"`.
4. **Agent Prompt Lab** (`/prompts`) -- 50 curated shortage intelligence prompts organized into 4 categories (Source Data, Reports/Dashboards, Prediction/Prescriptive, Feedback/Continuous Learning). Each prompt card now exposes **Load**, **Copy**, and **Try in Chat** buttons. **Try in Chat** opens the floating chat assistant, sets the prompt, and auto-sends.
5. **Floating Chat Assistant** -- a persistent launcher in the bottom-right corner of every business-operations screen (only rendered when `siteMode === 'business'`). Click to expand into a 420x640 panel that supports tool switching (Shortage Assistant / Fabric Data Agent / Foundry Orchestrator), chat history (25 turns), copy-response, and per-turn thumbs up / thumbs down feedback with an optional comment.

### Feedback Loop

Every agent response -- in either the inline consoles or the floating chat -- has a thumbs up / thumbs down control. Choosing one reveals an optional comment box.

Persistence happens in two places:

1. **Cosmos DB `agentchat` container (primary)** -- every `POST /api/agents/chat` call writes one document per turn into the [agent_chat_log](src/app/pages/data-sources/cosmos-tables.page.ts) logical table (PK `/tool`, one of `fabric-data-agent` / `foundry-orchestrator` / `chat-assistant`). The document captures `prompt`, `response`, `responseSource`, `submittedBy` (lowercased email of the calling user), `sessionId`, `traceId`, an API-computed `accuracyScore` (0.0-1.0) with its component `accuracyBreakdown` + `accuracyRationale`. When the user clicks thumbs up/down, `POST /api/agents/feedback` patches the matching document in-place with `feedbackRating`, `feedbackComments`, `feedbackBy`, and `feedbackAtUtc` -- preserving the full prompt -> response -> score -> feedback chain on a single Cosmos record. The Admin Operations -> Cosmos DB Tables -> **Agent Chat** view (App Owner + Admin only) renders every row with a CSV download.
2. **Local JSON store (fallback)** -- `POST /api/agents/feedback` also appends a low-fidelity row to `api/data/agent-feedback-store.json` (capped at 2000 rows) so the API stays operable when Cosmos data-plane RBAC is incomplete. Operators can retrieve the latest 200 entries via `GET /api/agents/feedback?tool=<tool>&rating=<rating>`; the API serves from Cosmos when available, otherwise from the JSON fallback.

The accuracy score is a deterministic heuristic (NOT an LLM judge): six equally-weighted components -- `hasContent`, `citesTables`, `noFabrication`, `inDomain`, `properFormat`, `sourceLive`. The score is shown as a colour-coded chip (green ≥ 0.75, amber 0.5-0.74, red < 0.5) next to each assistant response in both the inline console and the floating chat; hovering the chip reveals the rationale.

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
  "source": "agent",            // "agent" = persistent Foundry agent run; "fallback" = chat-completion fallback; "error" = both paths failed
  "chatId": "<cosmos document id>",
  "accuracyScore": 0.83,
  "accuracyRationale": "Cites tables; in-domain; ...",
  "accuracyBreakdown": { "hasContent": true, "citesTables": true, "noFabrication": true, "inDomain": true, "properFormat": true, "sourceLive": true }
}
```

The `source` field surfaces the runtime path that produced the answer:

| `source` | Meaning |
|---|---|
| `agent` | Routed through the persistent Foundry agent (`/threads` + `/runs`). Fabric data agent tool can be called inside the run. **Production default.** |
| `fallback` | Agent run was unreachable, so the API answered with a plain chat completion + the per-tool system prompt. No tools called. |
| `error` | Both the agent path and the chat-completion fallback failed. The response text contains the joined error chain. |

Set the `FOUNDRY_AGENT_RUN_ENABLED=false` App Setting to force every call onto the chat-completion fallback (useful when iterating on local dev or while Foundry is being reprovisioned).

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
  "chatId": "<cosmos document id from prior /agents/chat>",
  "comments": "Optional reviewer comment",
  "surface": "fabric-data-agent-page" | "floating-chat" | "agent-lab"
}

// response -- 200 OK
{ "status": "accepted", "feedbackId": "<uuid>", "chatId": "<...>", "persistedToCosmos": "true" }
```

### Deploy Automation

The API deploy workflow ([.github/workflows/04-dataflow-deploy-api.yml](.github/workflows/04-dataflow-deploy-api.yml)) now pushes the Foundry endpoint and model deployment as App Settings on every run:

| Setting | Source | Default |
|---|---|---|
| `FOUNDRY_PROJECT_ENDPOINT` | GitHub Actions variable (optional) | `https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default` |
| `FOUNDRY_MODEL_DEPLOYMENT` | GitHub Actions variable (optional) | `gpt-4.1-shortages` |
| `FABRIC_DATAAGENT_CONNECTION_ID` | GitHub Actions secret (required for provisioning) | _(unset)_ -- full Foundry connection resource ID `/subscriptions/.../accounts/{account}/projects/{project}/connections/{name}`. Read by [scripts/provision_foundry_agents.ps1](scripts/provision_foundry_agents.ps1) to attach the `fabric_dataagent_preview` tool to every agent. |
| `FOUNDRY_AGENT_RUN_ENABLED` | App Setting (optional) | `true` -- when `false`, `/agents/chat` skips the persistent-agent threads/runs path and always uses the chat-completion fallback. |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | App Setting (optional) | _(unset)_ -- provisioned by [scripts/deploy/01_provision_infra.ps1](scripts/deploy/01_provision_infra.ps1) (Log Analytics workspace + Application Insights). When set, [api/telemetry.py](api/telemetry.py) traces every `/agents/chat` call and emits per-user usage telemetry to Log Analytics. Report on it with [deployments/kql/agent-usage-by-user.kql](deployments/kql/agent-usage-by-user.kql) in KQL / Power BI. No-op when unset. |

Agent usage telemetry -- each `/agents/chat` call passes the caller's identity to the Foundry agent (the Responses-API `user` field + `metadata`) and records an `agent_usage` row (Log Analytics `AppTraces`) plus an `agent.chat` dependency span (`AppDependencies`), both tagged with the user's Entra object id (`userId`). Build the "agent usage by user" Power BI report from [deployments/kql/agent-usage-by-user.kql](deployments/kql/agent-usage-by-user.kql).

### Agent Usage Logging & Analytics (Log Analytics + Power BI)

The API logs one telemetry record per agent turn to Azure Monitor / Log Analytics so agent usage can be reported per user (including token consumption) in KQL and Power BI.

#### What gets logged (code map)

| Concern | Where | Notes |
|---|---|---|
| Telemetry init + emit | [api/telemetry.py](api/telemetry.py) | `init_telemetry()` calls `configure_azure_monitor(connection_string, logger_name="fabriciq.agent.usage")` once. `record_agent_usage(...)` writes the log record + span. Both are **no-ops** unless `APPLICATIONINSIGHTS_CONNECTION_STRING` is set, and never raise. |
| Per-call recording | [api/main.py](api/main.py) `execute_prompt` | Builds `_build_agent_user_context(user, session_id)`, measures latency, harvests token usage, and calls `telemetry.record_agent_usage(...)`. |
| User -> agent | [api/main.py](api/main.py) `_apply_user_to_agent_body` / `_invoke_foundry_chat` | Sets the Foundry `user` field + `metadata` (Responses API) and the `user` field (chat completions). |
| Token capture | [api/main.py](api/main.py) `_extract_token_usage` | Normalizes the Foundry `usage` block (`input/output/total_tokens` or `prompt/completion/total_tokens`) to `promptTokens` / `completionTokens` / `totalTokens`. |

Each call produces:
- an **`AppTraces`** row where `Message == "agent_usage"` and every dimension is in the dynamic `Properties` column: `userId` (Entra `oid`), `userEmail`, `userName`, `tenantId`, `isInternal`, `tool`, `agentName`, `responseSource`, `latencyMs`, `promptTokens`, `completionTokens`, `totalTokens`, `promptChars`, `responseChars`, `accuracyScore`, `attempts`, `retried`, `sessionId`, `traceId`; and
- an **`AppDependencies`** span where `Name == "agent.chat"` carrying `DurationMs` and the same user id (`enduser.id`) + token attributes.

> Classic (non-workspace) Application Insights uses table `traces` with column `customDimensions` instead of `AppTraces` / `Properties`. Swap those two names in the queries below.

#### Steps to enable and connect Power BI

1. **Provision + wire the connection string.** Run [scripts/deploy/01_provision_infra.ps1](scripts/deploy/01_provision_infra.ps1) (section 4b creates the Log Analytics workspace + workspace-based Application Insights and sets `APPLICATIONINSIGHTS_CONNECTION_STRING` on the API), or set the App Setting manually. The API deploy workflow also pushes it from the `APPLICATIONINSIGHTS_CONNECTION_STRING` repo secret.
2. **Generate traffic + verify.** Call `/agents/chat`, then in the Azure portal open the Log Analytics workspace -> **Logs** and run `AppTraces | where Message == "agent_usage" | take 20` (data appears within a few minutes).
3. **Author the query.** Paste a query from [deployments/kql/agent-usage-by-user.kql](deployments/kql/agent-usage-by-user.kql) into the **Logs** editor and **Run** to confirm results.
4. **Export to Power BI.** In the Log Analytics **Logs** toolbar choose **Export > Power BI (as an M query)** (opens in Power BI Desktop) or **Power BI (new Dataset)** (creates a dataset in the Power BI service). Include a `datetime` column (e.g. `TimeGenerated` or `bin(TimeGenerated, 1d)`) if you want incremental refresh.
5. **Build visuals** sliced by `userId` / `userEmail` / `agentName` / `tool`, using `TotalTokens` as the value.

#### Example KQL -- agent usage by user (tokens by agent and user)

```kusto
// Tokens consumed by each user, per agent, over the last 30 days.
AppTraces
| where Message == "agent_usage"
| where TimeGenerated > ago(30d)
| extend
    userId           = tostring(Properties.userId),
    userEmail        = tostring(Properties.userEmail),
    tool             = tostring(Properties.tool),
    agentName        = tostring(Properties.agentName),
    promptTokens     = toint(Properties.promptTokens),
    completionTokens = toint(Properties.completionTokens),
    totalTokens      = toint(Properties.totalTokens)
| summarize
    Calls            = count(),
    PromptTokens     = sum(promptTokens),
    CompletionTokens = sum(completionTokens),
    TotalTokens      = sum(totalTokens),
    AvgTokensPerCall = round(avg(totalTokens), 0)
    by userId, userEmail, tool, agentName
| order by TotalTokens desc
```

See [deployments/kql/agent-usage-by-user.kql](deployments/kql/agent-usage-by-user.kql) for the full set (flat Power BI feed, daily token trend, per-user response health, latency by user).

#### References

- Enable OpenTelemetry (Python) in Application Insights: <https://learn.microsoft.com/azure/azure-monitor/app/opentelemetry-enable?tabs=python>
- Add/modify custom telemetry (dimensions): <https://learn.microsoft.com/azure/azure-monitor/app/opentelemetry-add-modify?tabs=python>
- Create a workspace-based Application Insights resource: <https://learn.microsoft.com/azure/azure-monitor/app/create-workspace-resource>
- Connect Log Analytics to Power BI (export query): <https://learn.microsoft.com/azure/azure-monitor/logs/log-powerbi>
- Create a Power BI dataset directly from Log Analytics: <https://learn.microsoft.com/power-bi/connect-data/create-dataset-log-analytics>
- Kusto Query Language (KQL) reference: <https://learn.microsoft.com/azure/data-explorer/kusto/query/>
- Azure Monitor OpenTelemetry Distro for Python (GitHub): <https://github.com/Azure/azure-sdk-for-python/tree/main/sdk/monitor/azure-monitor-opentelemetry>
- OpenTelemetry Python (GitHub): <https://github.com/open-telemetry/opentelemetry-python>

RBAC requirement -- the API web app's managed identity must hold **Cognitive Services OpenAI User** on the Foundry resource. Without it, `/agents/chat` responds with a fallback message and `source: "fallback"` in the response payload.

Foundry provisioning note:
- Persistent agents are created idempotently from [scripts/provision_foundry_agents.ps1](scripts/provision_foundry_agents.ps1) on the v1 `/agents` route (Persistent Agents API). Each agent uses the `PromptAgentDefinition` shape `{ name, description, definition: { kind: "prompt", model, instructions, tools } }`.
- Instructions are authored in **business language only** -- no table names, schema names, column names, SQL, or warehouse identifiers. The agent's sole grounding source is the attached `fabric_dataagent_preview` tool (Microsoft Fabric data agent, preview).
- Severity bands referenced in instructions: BRICKRED, BLACK, RED, AMBER, GREEN. Clearing-event paths referenced: Path A Expedite Alternate Source (SBM), Path B Materials Pull-in / Buffer Stock (SCSP/Procurement), Path C PPO Re-sequence / Production Reschedule (MFG/PMO), Path D Monitor / Demand Change (PMO).
- The same persistent agent that backs the Fabric IQ web UI is the agent the [Packaging Console](src/app/pages/packaging/packaging.page.ts) exports for Microsoft Teams and M365 Copilot -- operators get identical answers across surfaces.
- If endpoint validation rejects the configured endpoint string, UI agent pages still operate through the `/agents/chat` chat-completion fallback path with explicit diagnostic messaging so operators do not see unhandled runtime errors.

Direct REST provisioning workflow (MCP-bypass):
- Script: [scripts/provision_foundry_agents.ps1](scripts/provision_foundry_agents.ps1)
- Workflow: .github/workflows/10-dataflow-provision-foundry-agents-rest.yml
- Target agents: `fabric-data-agent`, `foundry-orchestrator`, `chat-assistant`
- Behavior: idempotent create-if-missing provisioning. The script first probes each agent and skips mutation when it already exists; if missing, it acquires an AAD token via Azure CLI and upserts over REST (PUT/PATCH/POST across multiple preview API versions) for maximum compatibility.

Admin health/status endpoint:
- `GET /agents/status` (admin-protected) returns:
  - Foundry endpoint reachability
  - model deployment configured status
  - auth mode validity and credential readiness
  - issue list and timestamp

## Operations Agent (Fabric Real-Time Intelligence)

While the three persistent Foundry agents above answer **when an operator asks**, the
**`on_part_shortages` Operations Agent** is the *always-on* counterpart that watches the
warehouse on a 5-minute cadence and pushes one-click Approve / Decline cards into
Microsoft Teams the moment a Critical or High shortage appears — before the SLA window
closes. It runs inside **Microsoft Fabric Real-Time Intelligence** (preview), bound to the
same `lh_part_shortages_v2` lakehouse and the ontology that powers the rest of the platform.

- **Portal config:** [`operationalagents/19b27ae5-6c88-4a9d-9833-8cbf82f9f041/config`](https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/operationalagents/19b27ae5-6c88-4a9d-9833-8cbf82f9f041/config?ctid=b158173c-91f6-4f99-b5e9-aa9bcb463863&experience=power-bi)
- **Canonical spec (source of truth):** [`fabric/operations-agent/operations_agent_spec.json`](fabric/operations-agent/operations_agent_spec.json)
- **Playbook (incl. Microsoft Teams playbook):** [`fabric/operations-agent/PLAYBOOK.md`](fabric/operations-agent/PLAYBOOK.md)
- **Microsoft Teams adaptive-card templates:** [`fabric/operations-agent/teams-cards/`](fabric/operations-agent/teams-cards/)
- **Provisioning script (overwrites if exists, 4-attempt fallback):** [`scripts/provision_operations_agent.ps1`](scripts/provision_operations_agent.ps1)
- **Preview-API echo-back diagnostic:** [`scripts/_probe_opsagent_echo.ps1`](scripts/_probe_opsagent_echo.ps1)
- **Deployment runbook:** [`docs/deployment/11-operations-agent.md`](docs/deployment/11-operations-agent.md)
- **Reference screenshots (Fabric portal + delivered email):** [`docs/Screenshots/Fabric Agents/`](docs/Screenshots/Fabric%20Agents/)

**Operations Agent — agent setup in Fabric portal** (knowledge bound to `on_part_shortages` ontology, `Daily Brief - Operations Manager` action connected):

![Operations Agent — Main](docs/Screenshots/Fabric%20Agents/1.%20Operations%20Agent%20-%20Main.png)

**Daily Brief delivered as HTML email via Power Automate + Azure Communication Services** (KPI tiles, severity mix, plant load, Top 10 parts at risk):

![Daily Parts Shortage Brief — Top 10 at risk](docs/Screenshots/Fabric%20Agents/2.a.%20Email%20-%20Daily%20Parts%20Shortage%20Brief.png)

**Same email — Shortages by severity table + Recommended action playbook (paths A–D, SLA windows, owners):**

![Daily Parts Shortage Brief — Shortages by severity](docs/Screenshots/Fabric%20Agents/2.b.%20Email%20-%20Daily%20Parts%20Shortage%20Brief%20-%20Shortages%20by%20Severity.png)

### How it complements the Foundry agents

```mermaid
flowchart LR
  subgraph Fabric_RTI [Microsoft Fabric — Real-Time Intelligence]
    OPS["on_part_shortages\n(Operations Agent)\nautonomous, 5-min tick"]
  end
  subgraph Foundry [Azure AI Foundry]
    FDA["fabric-data-agent"]
    ORC["foundry-orchestrator"]
    CHT["chat-assistant"]
  end
  LH[("lh_part_shortages_v2\n+ ml.pred_* tables")]
  T[Microsoft Teams]
  PA[Power Automate flows]
  UI[Fabric IQ UI]

  LH --> OPS
  LH --> FDA
  OPS --> T
  OPS --> PA
  UI  --> FDA
  UI  --> ORC
  UI  --> CHT
  FDA --> LH
```

### Knowledge binding — `on_part_shortages`

A single ontology binding gives the agent both the live operational tables **and** the ML
prediction outputs:

| Entity | Backing table | Used for |
|---|---|---|
| `ShortageEvent` | `ecc.zspm_shortages` | Live shortage queue (severity on column `ztype`). |
| `Supplier` / `SupplierActionCode` | `mdm.supplier` / `ecc.zsupp_code_mstr` | Ownership and remediation short-codes. |
| `MaterialPlant` | `ecc.marc` | Safety stock (`eisbe`) + reorder min (`minbe`). |
| `PurchaseOrder` / `PurchaseOrderLine` | `ecc.ekko` / `scm.rpt_purchase_orders` | Open PO coverage. |
| `DemandForecast` | `ecc.zmmforecast` | Operator-supplied baseline forecast. |
| **`PredictedShortageRisk`** | `ml.pred_shortage_risk` | Risk classifier: `risk_band`, `risk_score`, `days_until_need`. |
| **`PredictedAction`** | `ml.pred_action_recommendation` | Action recommender: `recommended_path` (PATH A..D), `expected_impact_usd`. |
| **`PredictedDemand`** | `ml.pred_demand_forecast` | Demand forecaster: `forecast_qty`, prediction interval, horizon. |
| **`PredictedInsight`** | `ml.pred_shortage_insights` | Composite per-shortage insight (preferred for one-row summaries). |

### Business goals

1. Identify every open shortage at risk of slipping a launch inside the 1-8 week horizon and surface it to the SBM before the SLA window closes.
2. Continuously score the open queue against the ML risk classifier and action recommender; escalate on any risk-band change.
3. For every Critical or High shortage, recommend exactly one of the four clearing paths (PATH A..D) with the expected USD impact so the SBM can approve or decline in Teams.
4. Detect supplier-health regressions early (rolling OTD below the configured floor).
5. Detect demand spikes early (`forecast_qty` > on-hand cover + open PO coverage).
6. **Be Teams-first** — every Critical/High shortage, supplier breach, demand spike, weekly retrospective, and shift hand-off is delivered as an Adaptive Card v1.5 in the launch-blockers channel with one-click Approve / Decline / Snooze / Open in Cockpit buttons.
7. Close the human-in-the-loop — every approve / decline / comment feeds the next ML retraining cycle.

### Operational rules (single-condition, ordered by priority)

| ID | Trigger | Action |
|---|---|---|
| **R1** | `ml.pred_shortage_risk.risk_band` ∈ {Critical, High} without an approved action | `ApproveClearingPath` |
| **R2** | `ShortageEvent.ztype` ∈ {BRICKRED, BLACK} **and** `days_until_need < launchWindowDays` | `ApproveClearingPath` |
| **R3** | `recommended_path` changed vs. the prior scoring run for the same `shortage_id` | `ApproveClearingPath` (rationale = path-swap) |
| **R4** | Supplier rolling OTD < `otdFloorPct` **and** ≥ 1 open Critical-or-High shortage at that supplier | `EscalateToProcurement` |
| **R5** | `forecast_qty > on_hand_cover + open_po_coverage` within `forecastHorizonWeeks` | `FlagDemandSpike` |
| **R6** | Once per business day at `dailyDigestHourUtc` | `PostDailyDigest` |
| **R7** | New BRICKRED/BLACK shortage **or** risk-band entering Critical | `PostCriticalWarRoomAlert` (war-room card with @-mentions) |
| **R8** | `days_until_need < slaBreachWindowHours` on open Critical/High with no approval | `SlaBreachProactiveAlert` (escalates one tier above normal owner) |
| **R9** | Weekly at `weeklyRetroHourUtc` (Friday 21:00 UTC) | `WeeklyExecRetrospective` |
| **R10** | Weekly at `supplierScorecardHourUtc` (Monday 13:00 UTC) | `SupplierScorecardDigest` |
| **R11** | At each entry in `handoffHoursUtc` (06:00 / 14:00 / 22:00 UTC) | `HandoffToNextShift` |
| **R12** | On any operator response to a card (Approve / Decline / Snooze) | `ResolveShortageWithFeedback` (logs to feedback table) |

### Custom actions

| Action | Connector | Adaptive card template | Parameters (summary) |
|---|---|---|---|
| `Daily Brief - Operations Manager` | Power Automate (portal-managed) | _(portal-managed)_ | Preserved by displayName across re-runs (GUID `1789e245-...`). |
| `ApproveClearingPath` | Power Automate | [`approve_clearing_path.adaptive.json`](fabric/operations-agent/teams-cards/approve_clearing_path.adaptive.json) | `shortage_id`, `recommended_path`, `risk_band`, `expected_impact_usd`, `owner_role`, `rationale` |
| `EscalateToProcurement` | Power Automate | [`escalate_to_procurement.adaptive.json`](fabric/operations-agent/teams-cards/escalate_to_procurement.adaptive.json) | `supplier_code`, `otd_pct`, `open_critical_count` |
| `FlagDemandSpike` | Power Automate | [`flag_demand_spike.adaptive.json`](fabric/operations-agent/teams-cards/flag_demand_spike.adaptive.json) | `part_number`, `plant`, `forecast_qty`, `available_cover`, `horizon_weeks` |
| `PostDailyDigest` | Teams message | [`post_daily_digest.adaptive.json`](fabric/operations-agent/teams-cards/post_daily_digest.adaptive.json) | `open_critical_count`, `open_high_count`, `path_swap_count_24h`, `top5_parts_json`, `supplier_watch_json` |
| `PostCriticalWarRoomAlert` | Teams message | [`post_critical_war_room.adaptive.json`](fabric/operations-agent/teams-cards/post_critical_war_room.adaptive.json) | `shortage_id`, `severity_band`, `risk_band`, `recommended_path`, `expected_impact_usd`, `owner_role`, `plant`, `supplier_code` |
| `WeeklyExecRetrospective` | Teams message | [`weekly_exec_retrospective.adaptive.json`](fabric/operations-agent/teams-cards/weekly_exec_retrospective.adaptive.json) | `week_starting`, `cleared_count`, `added_count`, `avg_time_to_decision_hrs`, `path_win_rate_pct`, `learning_note` |
| `SupplierScorecardDigest` | Teams message | [`supplier_scorecard_digest.adaptive.json`](fabric/operations-agent/teams-cards/supplier_scorecard_digest.adaptive.json) | `scorecard_json` (top 10 by composite risk) |
| `SlaBreachProactiveAlert` | Teams message | [`sla_breach_proactive_alert.adaptive.json`](fabric/operations-agent/teams-cards/sla_breach_proactive_alert.adaptive.json) | `shortage_id`, `hours_to_breach`, `current_owner`, `escalation_target` |
| `HandoffToNextShift` | Teams message | [`handoff_to_next_shift.adaptive.json`](fabric/operations-agent/teams-cards/handoff_to_next_shift.adaptive.json) | `shift_label`, `open_critical_count`, `open_high_count`, `pending_approval_count`, `expiring_snooze_count` |
| `ResolveShortageWithFeedback` | Power Automate | _(no card — log only)_ | `shortage_id`, `decision`, `decided_path`, `decline_reason_code`, `decline_reason_comment`, `operator_email` |

Every recommendation requires explicit human approval in Teams before any downstream
connector executes. The agent never writes back into the warehouse.

> **Microsoft Teams Playbook.** The agent is wired to the launch-blockers Teams channel
> (`19:93f2111f-..._d7dd3481-...@unq.gbl.spaces`). Every actionable notification is an
> Adaptive Card v1.5 with a consistent button order (Approve -> Decline -> Snooze 4h ->
> Open in Cockpit), a severity-driven header colour (BRICKRED/BLACK -> attention,
> RED -> warning, YELLOW -> accent, GREEN -> good), and risk-band-driven @-mentions
> (SBM-on-call / SCSP / MFG / PMO). Suppression: snooze re-cards no sooner than 4h,
> declines re-card no sooner than 24h, BRICKRED/BLACK override both. See the full flow
> diagram, escalation-chain table, and refusal sentence in
> [`fabric/operations-agent/PLAYBOOK.md#microsoft-teams-playbook`](fabric/operations-agent/PLAYBOOK.md#microsoft-teams-playbook).

### Provision / overwrite

```powershell
# Validate the spec, no REST mutation
powershell -NoProfile -File scripts\provision_operations_agent.ps1 -WhatIfOnly

# Real upsert (overwrites the existing agent at the configured itemId)
powershell -NoProfile -File scripts\provision_operations_agent.ps1
```

The script is idempotent. It reads back the **live** definition first and preserves
(a) any `dataSources` already wired in the portal (e.g. the `on_part_shortages` Ontology
binding) and (b) any actions added in the portal — keyed by displayName so their GUIDs
and Power Automate connector bindings survive across re-runs (today that's the
portal-managed `Daily Brief - Operations Manager`).

If the `OperationsAgentV1.updateDefinition` REST surface is unavailable or returns
`InternalError` (the preview backend is currently 500-flaky — see
[`scripts/_probe_opsagent_echo.ps1`](scripts/_probe_opsagent_echo.ps1) for a one-shot
echo-back diagnostic), the provisioner cascades through **four progressively-stripped
payload attempts** (full -> drop new dataSources -> minimal 5-key action shape ->
instructions/goals only with live actions verbatim) and then gracefully falls back to a
**Manual portal completion** mode that prints copy/paste-ready blocks for Business
Goals, Operational Instructions, Knowledge Source, Custom Actions, and the
Microsoft Teams Playbook — so the operator can finish the wire-up from the portal
config screen in under two minutes. The canonical spec JSON + 9 adaptive-card templates
under [`fabric/operations-agent/teams-cards/`](fabric/operations-agent/teams-cards/) are
the source of truth either way.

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
| 1 | `ecc.zspm_shortages` | Shortage records -- primary input that seeds the whole pipeline. |
| 2 | `ecc.mdkp` | MRP run header (snapshot metadata for each planning run). |
| 3 | `ecc.mdtb` | MRP run line items -- supply and demand elements. |
| 4 | `ecc.zmmforecast` | Material forecast / planned demand. |
| 5 | `ecc.marc` | Material plant master -- per-plant material attributes. |
| 6 | `ecc.mbew` | Material valuation / standard cost data. |
| 7 | `ecc.ekko` | Purchase order headers. |
| 8 | `ecc.resb` | Reservations / dependent requirements (BOM allocations). |
| 9 | `ecc.vbap` | Sales order line items -- downstream customer demand. |
| 10 | `ecc.zsupp_code_mstr` | Supplier code master (Lam-internal supplier classification). |
| 11 | `ecc.zpp_lpr_mch_head` | Production order header (machine / work-center routing). |
| 12 | `ecc.zpp_lpr_mch_detl` | Production order detail rows. |
| 13 | `ecc.zpp_lpr_mch_item` | Production order item-level data. |
| 14 | `ecc.zpp_lpr_pom` | Production order operations (routing steps). |
| 15 | `ecc.zpp_lpr_product` | Product master metadata used by production planning. |

### Supply Chain Reporting (1 table)
| # | Table | Description |
|---|-------|-------------|
| 16 | `scm.rpt_purchase_orders` | Reporting view of POs with supplier comms, confirmed dates and qty -- the "communications" the Triage Agent actually classifies. |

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
| 19 | `eng.zt_iplm_problem_report` | Engineering problem reports -- drives "sub-tier issue" routing. |
| 20 | `eng.zt_iplm_part_pr` | Part-to-problem-report linkage table. |

### System / Operational Tables (1 table)
The lakehouse hosts customer CSV input tables and all ML output / config tables (`ml.*`, `mlcfg.*`). Audit, users, and agent chat system tables remain in Cosmos DB and surface in the **Admin Operations -> Cosmos DB Tables** page (App Owner + Admin only).

| # | Table | Container | Description |
|---|-------|-----------|-------------|
| 21 | `login_audit_log` | Cosmos `audit` (PK `/email`) | Append-only sign-in audit log -- one row per email / OTP request / OTP verify / Entra sign-in / allowlist-deny step with a success or failure outcome. Powers the **Admin Operations -> Login Audit** dashboard (src/app/pages/admin/login-audit.page.ts, App Owner only). Records are written by [api/audit_store.py](api/audit_store.py) directly to Cosmos via the API's system-assigned managed identity. Schema: `eventId`, `eventType`, `occurredAtUtc`, `email`, `provider`, `success`, `message`, `clientIp`, `userAgent`, `sessionHint`. |

> **No manual provisioning needed.** The `audit` container is created by `scripts/deploy/01_provision_infra.ps1`. The API writes rows on demand; there is no schema-creation step. For local dev without Cosmos, the API falls back to the ring buffer at `api/data/login-audit-log.json`.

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

Operations cockpit topics (new -- see the Shortages Operations Cockpit page):
- `shortageKpi` -- 8 KPI tiles (open shortages, at-risk 24h, MTTR, supplier OTD, approval rate, action queue, AI value-capture, line-down avoidance) with delta, polarity, target, and format hints for client formatting.
- `shortageSeverity` -- distribution by severity tier with color and SLA hours.
- `shortagesByPlant` -- open / at-risk / resolved-7d per plant for stacked breakdown.
- `shortageTrend` -- 14-week rolling trend of open, at-risk, resolved, and forecast horizon.
- `topAtRiskParts` -- top at-risk parts with risk score, forecast rate, lead time, on-hand days, recommended path, and impact USD.
- `supplierHealth` -- per-supplier OTD, quality, open shortages, lead time, and `healthy|watch|critical` risk band.
- `actionMixQueue` -- queued/approved/rejected/success-rate per remediation Path (A/B/C/D).
- `pipelineHealth` -- IT-facing per-stage SLA, last run, status, latency, and freshness (e.g. ingestion, feature build, training, recommender scoring, agent orchestration).

Contract design rules:
- Version topic payloads without breaking existing consumers.
- Keep schema evolution backward compatible when possible.
- Treat null/empty payloads as valid operational states and surface clear UX messaging.

## UI Pages and Navigation
The UI is separated into three subsites under the same application service and base domain, each with its own left-side menu.

### UI Site Map (route + access section)

```
/
+- Business & Operations (section: business)
|  +- /shortages-cockpit
|  +- /shortages-top-at-risk
|  +- /shortages-by-severity
|  +- /shortages-action-queue
|  +- /shortages-by-plant
|  +- /shortages-supplier-health
|  +- /powerbi-reports
|  +- /powerbi-dashboards
|  +- /powerbi-predictions
|  +- /powerbi-feedback
|  +- /ai-agents
|  +- /fabric-data-agent
|  +- /recommendation-copilot
|  +- /ontology-graph-queries
|  +- /ontology-data-queries
+- System Design & Documentation (section: docs)
|  +- /docs/home
|  +- /docs/data-sources/onelake-tables
|  +- /docs/data-sources/ontology-explorer
|  +- /prompts
+- Admin Operations (section: admin)
   +- /admin/data-ingestion
   +- /admin/feature-engineering
   +- /admin/model-training
   +- /admin/ml-performance
   +- /admin/predictions-insights
   +- /admin/agent-orchestration
   +- /admin/packaging
   +- /admin/visualization-layer
   +- /admin/feedback-learning
   +- /admin/users (requires sections: admin + users_admin)
   +- /admin/login-audit (App Owner only -- login & site-visit audit log)
```

### Business Portal (`/`)
The Business & Operations subsite is split into priority-driven views so SBMs and planners do not need to vertically scroll a single mega-dashboard. Each page has cross-links to its siblings in the same group.

- **Business & Operations**
  - **Shortages Cockpit (overview)** -- `/shortages-cockpit` -- KPI strip, severity mix, 13-week trend
  - **Top At-Risk Parts** -- `/shortages-top-at-risk` -- Critical / Watch / Monitor bands, top-10 by USD impact, full parts detail table
  - **Shortages by Severity** -- `/shortages-by-severity` -- severity distribution and SLA risk segmentation
  - **AI Action Queue** -- `/shortages-action-queue` -- Path distribution (expedite, substitute, transfer, escalate), 7-day throughput, success rate per path
  - **Shortages by Plant** -- `/shortages-by-plant` -- Open / At-risk / Resolved per plant, exposure share donut, per-plant table
  - **Supplier Health** -- `/shortages-supplier-health` -- OTD by supplier (colored by risk band), risk-band mix, supplier scorecard table
- **Power BI**
  - **Fabric Reports** -- `/powerbi-reports` -- Power BI / Fabric REPORTS only (inline previews + Open in Fabric)
  - **Fabric Dashboards** -- `/powerbi-dashboards` -- Power BI / Fabric DASHBOARDS only
  - **Predictions & Recommendations** -- `/powerbi-predictions` -- Predictions feed table, top-10 by impact, recommendation mix
  - **Feedback Learning** -- `/powerbi-feedback` -- Weekly precision / recall / approval line chart and detail table
- **AI Agents**
  - **Fabric Data Agent** -- `/fabric-data-agent` *(live console)*
  - **Recommendation Copilot** -- `/recommendation-copilot` *(live preview console)*
  - **Foundry Orchestration Agent** -- `/ai-agents` *(live console)*
  - **Agent Prompt Lab (50 prompts)** -- `/prompts` *(docs-scoped route)*
- **Ontology Query Workbench**
  - **Ontology Graph Queries** -- `/ontology-graph-queries` -- 20 sample business prompts that hit `POST /ontology/graph-query`. The answer panel exposes two **segment tabs (`Table & Chart` | `JSON`)**: the Table tab renders supporting triples in a bordered table with `Subject / Predicate / Object / Object Type / Ontology` headers plus a Chart.js bar chart of **triples grouped by predicate**; the JSON tab shows the raw `OntologyGraphQueryResponse` payload. An **expand/collapse Trace panel** at the bottom reveals the answer's graph trace: matched keywords, ontology graph sources, triple count, executed-at timestamp, and the **effective (pseudo-SPARQL) query** the API ran against `fabric/ontology/entities/*.yml`.
  - **Ontology Data Queries** -- `/ontology-data-queries` -- 20 sample business prompts that hit `POST /ontology/data-query`. Same two-tab layout: the Table tab auto-derives headers from the row keys returned by the topic resolver and the Chart.js bar chart auto-picks the first non-numeric column as labels and the first numeric column(s) as series; the JSON tab shows the raw `OntologyDataQueryResponse`. The **Trace panel** shows the resolved topic (e.g. `shortagesByPlant`, `topAtRiskParts`), matched keywords, source OneLake tables (e.g. `dbo.zspm_shortages`, `dbo.pred_shortage_risk`), row count, executed-at timestamp, and the **representative SQL query** that produced the answer.

#### MVP Objectives & Persona Coverage

The Business Portal was scoped against the three Lam-defined MVP objectives:

1. **Shortage severity prediction** for all active shortages 8 weeks to launch with a likelihood-to-persist through to launch -- lets Lam teams focus only on high-risk shortages.
2. **Resolution-likelihood prediction** per shortage-clearing event (expedite, substitute, transfer, escalate, alternate source) -- lets Lam teams pick the path most likely to clear each shortage.
3. **Agentic actioning** -- a set of agents that can automate or assist the chosen mitigation path.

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
- **Ontology Explorer** (ontology entities and relationships, plus one-click **Generate Word Document** export -- see [Ontology Word Document Export](#ontology-word-document-export))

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
- **Data Explorer** -- master/detail OneLake table browser. The left rail
  lists every OneLake table (grouped by category: input / output / config),
  the right pane renders paginated rows with three demo-grade controls:
  (1) **Exact-match keyword search** -- case-insensitive equality match across
  every column (no partial matches; "USFR" matches only `USFR`, not `USFRX`).
  (2) **Per-column funnel filters** -- a funnel icon next to each column header
  opens a popover where you type an exact value to filter that column; active
  filters surface as amber chips above the table with a per-chip remove `x`
  and a single **Clear all** button. Multiple column filters compose with AND
  semantics. Filters round-trip to the server as repeated `cf=<column>=<value>`
  query params on `GET /onelake/tables/{name}/rows`.
  (3) **CSV import/export** -- replace or append rows from CSV; append mode
  de-duplicates on the table's natural keys. See
  [src/app/pages/data-explorer/data-explorer.page.ts](src/app/pages/data-explorer/data-explorer.page.ts).
- **Login Audit & Site Visits** *(App Owner only)* -- records every step of the
  sign-in flow (email entered, OTP requested, OTP verified, Entra ID sign-in,
  allow-list denials) with a success/failure outcome plus client IP and user
  agent. Renders a Successful-vs-Failed doughnut, a daily site-visits bar
  chart, and a paginated, filterable audit table. Backed by
  `api/data/login-audit-log.json` and, when `FABRIC_AUDIT_ONELAKE_ENABLED=1`
  plus `FABRIC_AUDIT_WORKSPACE_ID`/`FABRIC_AUDIT_LAKEHOUSE_ID` are set,
  mirrored to the OneLake Delta table `dbo.login_audit_log` via the API's
  system-assigned managed identity.

### Curated Demo Prompts (per AI assistant)
All three AI assistants (Fabric Data Agent, Recommendation Copilot, Foundry
Orchestration Agent) and the Agent Prompt Lab ship with **demo-tested**
prompts. Each prompt explicitly asks the assistant to return a markdown
table with named columns -- this both guarantees readable output and lets
the chart auto-derivation in [src/app/components/chat-charts.ts](src/app/components/chat-charts.ts)
produce a doughnut (small tables, <= 8 rows) or a bar chart (larger tables)
without the assistant needing to know about chart syntax.

**Fabric Data Agent** (chats on raw OneLake tables):
- Return a markdown table with columns Plant | Open Shortages summarising current open shortages across plants USFR, USOR, MYJB and DEMU.
- Return a markdown table with columns Severity | Count for the current open-shortage mix across BRICKRED, BLACK, RED, YELLOW and GREEN.
- Return a markdown table with columns Supplier Code | Open Shortages for the top 10 suppliers by current open shortage count.
- For supplier VOR-100 (Vortex Components Inc), return a markdown table with columns Material | Plant | Severity | Gap Quantity for every open shortage.
- For material CHM-1000 (Vacuum Chamber Assembly), return a markdown table with columns Plant | Supplier Code | Severity | Gap Quantity for every open shortage.

**Recommendation Copilot** (chats on `pred_*` model output tables):
- Return a markdown table with columns Risk Band | Shortage Count summarising the predicted risk band distribution across all 100 shortages.
- Return a markdown table with columns Recommended Path | Shortage Count summarising the clearing path mix (Path A / B / C / D).
- List the top 10 shortages by expected USD impact as a markdown table with columns Shortage Id | Part | Plant | Recommended Path | Expected USD Impact.
- For shortage SHRT-2026-0001, return the recommended clearing path with severity, expected USD impact and rationale.

**Foundry Orchestration Agent** (multi-step end-to-end execution):
- Triage the top 5 Critical-band shortages end-to-end: return a markdown table with columns Shortage Id | Part | Plant | Supplier | Recommended Path | Expected USD Impact, then a one-paragraph daily ops briefing.
- For shortage SHRT-2026-0001 on part MTL-1008 at plant DEMU, draft a Supplier Business Manager approval package: severity, gap, recommended path, expected USD impact and next action.

Source of truth for these prompts:
[src/assets/data/agent-chat-suggestions.json](src/assets/data/agent-chat-suggestions.json)
(per-assistant suggestion dropdown + packaging samples) and
[src/assets/data/fabric-agent-prompts.json](src/assets/data/fabric-agent-prompts.json)
(Agent Prompt Lab catalogue, grouped by category). Every chat response that
returns a GFM table with a numeric column auto-renders a chart underneath
the table -- see [src/app/components/chat-charts.ts](src/app/components/chat-charts.ts)
for the derivation rules (>= 2 finite numeric cells, <= 30 rows, doughnut for
<= 8 rows, bar otherwise).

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

| Phase | Entrypoints | Cadence | What it does | What it does *not* do |
|---|---|---|---|---|
| **Design** | [fabric/notebooks/01_ml_design_risk_classifier.fabric.py](fabric/notebooks/01_ml_design_risk_classifier.fabric.py), [fabric/notebooks/02_ml_design_action_recommender.fabric.py](fabric/notebooks/02_ml_design_action_recommender.fabric.py), [fabric/notebooks/03_ml_design_demand_forecast.fabric.py](fabric/notebooks/03_ml_design_demand_forecast.fabric.py) | Drift-triggered scheduled Fabric jobs | Snapshot config -> feature scan -> algorithm selection -> single-active enforcement -> stage new `model_version_id` with `status='active'` into the `ml.ml_model_registry` Lakehouse Delta table (and persist the MLflow Spark `PipelineModel` under OneLake `Files/ml_artifacts/{version_id}/{task}_lightgbm/`) | Score new rows. Touch `pred_*` tables. |
| **Execution** | [fabric/notebooks/04_ml_prediction_risk_classifier.fabric.py](fabric/notebooks/04_ml_prediction_risk_classifier.fabric.py), [fabric/notebooks/05_ml_prediction_action_recommender.fabric.py](fabric/notebooks/05_ml_prediction_action_recommender.fabric.py), [fabric/notebooks/06_ml_prediction_demand_forecast.fabric.py](fabric/notebooks/06_ml_prediction_demand_forecast.fabric.py) (06 MUST run last) | Frequent (scheduled / on-demand) | Resolve the active `model_version_id` from `ml.ml_model_registry`, load the MLflow Spark `PipelineModel`, score on Spark, write the full prediction set to Lakehouse Delta `ml.pred_*` | Retrain. Rank algorithms. Re-scan features. Mutate the registry. |

Design jobs are triggered as scheduled Fabric notebook runs (see [.github/workflows/02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml)). The `/admin/ml-performance` page reads rolling production performance and efficiency directly from `ml.ml_performance` / `ml.ml_efficiency` via [api/onelake_ml_reads.py](api/onelake_ml_reads.py).

Implementation modules:
- [fabric/notebooks/](fabric/notebooks/) -- 01-03 design notebooks stage new versions into `ml.ml_model_registry`; 04-06 prediction notebooks resolve the active version and write to `ml.pred_*`.
- [api/onelake_ml_reads.py](api/onelake_ml_reads.py) -- read-only readers backing the ML admin pages.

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

## Deployment

The full step-by-step procedure lives in **[docs/deployment/README.md](docs/deployment/README.md)** -- one focused runbook per component (10 components, each <= 2 pages). Manual prerequisites = 3 resources (RG, Fabric capacity, Foundry account + project + gpt-4.1). Everything else is provisioned, wired, and verified by idempotent PowerShell scripts.

### Five-script deployment pipeline ([scripts/deploy/](scripts/deploy/))

| # | Script | What it provisions |
|---|---|---|
| 1 | `01_provision_infra.ps1` | VNet + subnets, 4 private DNS zones, App Service plan, API + UI web apps, Cosmos DB + 5 containers (`users`, `audit`, `agentchat`, `mlconfig`, `mloutput`), 2 UAMIs |
| 2 | `02_bootstrap_identity.ps1` | Entra app regs (API + UI SPA), GitHub OIDC federated credential, RG + Foundry + Fabric workspace RBAC, ~18 GitHub repo secrets |
| 3 | `03_deploy_application.ps1` | Triggers workflow 09 (Fabric items -> data load -> ML train -> API -> UI -> smoke -> Foundry agents). `-Local` for Kudu fallback |
| 4 | `04_lockdown_network.ps1` | VNet integration + private endpoints + Cosmos data-plane RBAC. `-ApplyDeny` sets `publicNetworkAccess=Disabled` on the API |
| 5 | `05_verify_deployment.ps1` | Eight read-only assertions (HTTP, Cosmos, Foundry, smoke suite, OTP, Entra config); exit 0 on full pass |

All scripts read [deployments/config/azure.config.json](deployments/config/azure.config.json) as the single source of truth. For a brand-new tenant, copy [deployments/config/azure.config.template.json](deployments/config/azure.config.template.json) over the live file and fill the `<PLACEHOLDER>` values.

### Underlying GitHub workflows ([.github/workflows](.github/workflows))

| # | Workflow | Purpose | Tag |
|---|---|---|---|
| 00 | [00-contract-validate.yml](.github/workflows/00-contract-validate.yml) | PR gate: validate PBIX/dashboard contracts | CUSTOMER-SAFE |
| 01 | [01-dataflow-validate.yml](.github/workflows/01-dataflow-validate.yml) | Lint, type-check, contract checks across `api/`, `src/`, `fabric/`, `scripts/` | CUSTOMER-SAFE |
| 02 | [02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml) | Train forecasting, risk-classification, action-recommender; write 11 ML output tables to Lakehouse Delta `ml.*` schema | controlled retrain |
| 03 | [03-dataflow-deploy-fabric.yml](.github/workflows/03-dataflow-deploy-fabric.yml) | Deploy Fabric items (Lakehouse, Notebooks, Semantic Model, Reports, Dashboards, both ontologies) and organize the workspace into the canonical 6-folder layout (ML Notebooks / Ontology v1 / Ontology v2 / Reporting / Agents / old) | CUSTOMER-SAFE |
| 04 | [04-dataflow-deploy-api.yml](.github/workflows/04-dataflow-deploy-api.yml) | Build + deploy FastAPI to `fabriciq-shortages-api-b3` via AAD-only `az webapp deploy` | CUSTOMER-SAFE |
| 05 | [05-dataflow-deploy-ui.yml](.github/workflows/05-dataflow-deploy-ui.yml) | Build Angular SPA + Express host; deploy to `fabriciq-shortages-ui-b3` | CUSTOMER-SAFE |
| 06 | [06-dataflow-smoke-test.yml](.github/workflows/06-dataflow-smoke-test.yml) | Post-deploy smoke checks against deployed URLs | CUSTOMER-SAFE |
| 07 | [07-dataflow-deploy-foundry-agents.yml](.github/workflows/07-dataflow-deploy-foundry-agents.yml) | Validate private endpoint + DNS; provision 3 Foundry agents via `/agents` API | CUSTOMER-SAFE |
| 08 | [08-dataflow-demo-populate-lakehouse.yml](.github/workflows/08-dataflow-demo-populate-lakehouse.yml) | Load synthetic CSVs into Lakehouse Delta tables (raw input only) | NON-CUSTOMER/DEMO |
| 09 | [09-dataflow-orchestrator.yml](.github/workflows/09-dataflow-orchestrator.yml) | End-to-end chain 03 -> 08 -> 04 -> 02 -> 05 -> 06 -> 07 via `workflow_call`. Dispatched by script 03 | NON-CUSTOMER/DEMO |

### Private networking topology (target end state)

```
Browser --HTTPS--> fabriciq-shortages-ui-b3.azurewebsites.net (public)
                       |-- static SPA (Angular/Ionic)
                       |-- Express host (server.js)
                       +--/api/*-->  Regional VNet Integration (snet-appservice 10.1.1.0/24)
                                    +--> Private Endpoint  (snet-private-endpoints 10.1.2.0/24)
                                         +--> fabriciq-shortages-api-b3  (publicNetworkAccess=Disabled)
                                              +--> Private Endpoint --> cosmos-fabriciq-demo-01
                                              +--> Private Endpoint --> Foundry project
```

## Authentication, Identity, and Roles

End users sign in through two parallel flows that resolve to a single `AuthUser` principal on the API:

- **Internal users (Microsoft):** Microsoft Entra ID -- Authorization Code Flow + PKCE on the SPA. Internal email domains are listed in [src/config/auth-domain.json](src/config/auth-domain.json).
- **External users:** Six-digit one-time passcode emailed via SMTP. The API mints a short-lived HS256 application JWT on successful verification.
- **Guest users (demo/read-only):** shared guest sign-in via `POST /auth/guest`, backed by a seeded directory account (`guest@fabriciq.local`).

### Token model

| Audience | Issuer | Signing | TTL | Used by |
|---|---|---|---|---|
| `fabriciq-ui` | `fabriciq-api` (HS256) | `AUTH_JWT_SIGNING_KEY` | 8h | OTP-issued JWT for external users |
| `api://<api-app-id>` | `https://login.microsoftonline.com/<tid>/v2.0` (RS256) | Entra JWKS | Entra default | Tokens for internal users |

The API's `get_current_user` dependency inspects the `alg` claim, validates through the matching path, and returns a unified `AuthUser` regardless of source.

### OTP flow
1. UI posts `{ email }` to `POST /auth/otp/request`. Internal domains return `{ "status": "redirect_to_entra" }`.
2. API generates a 6-digit code, stores `sha256(email|code|salt)` in api/data/otp-store.json with 10-min TTL, and emails the user.
3. UI posts `{ email, code }` to `POST /auth/otp/verify` (max 5 attempts per code; max 5 codes per email per hour).
4. UI persists session under `fabriciq.auth.session` and attaches `Authorization: Bearer <token>` on every subsequent call.

### Guest flow
1. Login page exposes **Continue as Guest (read-only)**.
2. UI calls `POST /auth/guest` and receives a standard `AuthResponse` JWT payload.
3. API signs the token as provider `guest` and enforces directory allow-list on subsequent requests.
4. Seed policy guarantees a shared guest directory row with role `read_only`.

### Endpoint protection
- Public: `/health`, `/auth/meta`, `/auth/otp/request`, `/auth/otp/verify`, `/auth/guest`, `/auth/logout`.
- Authenticated: every other endpoint (`/shortages/*`, `/onelake/*`, `/lakehouse/query`, `/agents/chat`, `/users/*`, etc.).

### User directory and role-based access
The directory of authorized users lives in Cosmos DB (container `users` in database `fabriciq`). When Cosmos is unreachable (local dev) the API falls back to [api/data/users-store.json](api/data/users-store.json); the `/users/storage-info` endpoint reports which backend is in use.

| Role | Sections | Notes |
|---|---|---|
| `app_owner` | Business + Documentation + IT/Admin + Users | Full access including `/admin/users` (role migration UI) |
| `admin` | Business + Documentation + IT/Admin | Full access except user management |
| `business_user` | Business only | Shortages Cockpit, Power BI Reports, AI agent chat |
| `it_user` | Documentation + IT/Admin | Operational + design pages only |
| `read_only` | Business + Documentation + IT/Admin (no Cosmos DB browser) | Guest/demo role. Read-only access, no user management, no Cosmos DB table browser, no admin-gated API routes, no ML operations execution |

Role enforcement runs at three layers: API `require_admin` / `require_app_owner` dependencies (which always reject the shared guest identity), [src/app/guards/role.guard.ts](src/app/guards/role.guard.ts) on every Angular route, and navigation chrome filtering in [src/app/app.component.ts](src/app/app.component.ts).

### Demo reliability improvements
- Agent prompt catalogs in [src/assets/data/fabric-agent-prompts.json](src/assets/data/fabric-agent-prompts.json) and [src/assets/data/agent-chat-suggestions.json](src/assets/data/agent-chat-suggestions.json) now instruct every markdown-table prompt to broaden filters when exact matches are empty and still return a populated table.
- `POST /agents/chat` now performs a data-backed fallback when the agent returns a no-data refusal: it automatically fetches live OneLake summary topics and returns a populated markdown snapshot table instead of an empty answer.
- Agent response table rendering in [src/app/components/agent-chat-console/agent-chat-console.component.scss](src/app/components/agent-chat-console/agent-chat-console.component.scss) now uses compact cell padding with explicit borders for cleaner demo readability.

### System Design ML algorithms table
- **System Design & Documentation -> Machine Learning Algos** now includes a structured **Algorithm output contract** table per ML problem with:
  - algorithm description,
  - most important features and table/column references,
  - output table name,
  - sample output row,
  - output format.

One-click promote/demote between `admin` and `app_owner` is available at `/admin/users` (`POST /users/{email}/migrate-role`); audit rows land in [api/data/users-role-audit-log.json](api/data/users-role-audit-log.json). The last remaining `app_owner` is protected from demotion server-side.

### Identity model (Managed Identities + Entra)

| Identity | Type | Scope | Role |
|---|---|---|---|
| `gha-foundry-privatevnet-oidc` (UAMI) | GitHub Actions OIDC federated credential | Deployment RG | `Contributor` + `User Access Administrator` |
| `gha-foundry-privatevnet-oidc` | (same UAMI) | Fabric workspace | `Admin` (via Power BI Groups Users API) |
| `msi-fdryvnetgwapi-eastus` (UAMI) | Attached to API web app | Foundry project | `Cognitive Services OpenAI User` |
| API web app system-assigned MI | Auto-created | Cosmos DB scope `dbs/fabriciq` | `Cosmos DB Built-in Data Contributor` |

Tenant-level prerequisite (Power BI/Fabric admin): "Service principals can use Fabric APIs" must be ON. All identities + RBAC are wired by [scripts/deploy/02_bootstrap_identity.ps1](scripts/deploy/02_bootstrap_identity.ps1).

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
    entities/          # v1 source-of-truth (on_part_shortages)
    v2-business/       # v2 business-view ontology (on_part_shortages_business)
      README.md        # v2 design rationale + v1→v2 entity map
      entities/        # v2 entity definitions (bound to bv.vw_* views)
      views/           # bv.vw_* view DDL
  semantic-model/
  output/
  sql/
.github/workflows/
scripts/
  _organize_fabric_workspace.ps1          # Phase 1 folder reorg (ML Notebooks + old)
  _organize_fabric_workspace_phase2.ps1   # Phase 2 folder reorg (Ontology v1/v2 + Reporting + Agents)
src/
```

## Business Value and Cost Benefit Analysis
Quantified dollar impact of the MVP - labor, expedite premium, and revenue-timing savings modeled from the 90K-shortage baseline in `docs/customer-requirements/MS Ontology POC Materials 1.pptx` and the OneLake `ecc.zspm_shortages` schema. Sensitivity table covers 10% to 75% shortage-reduction scenarios at week 1; stated MVP goal of 50% reduction maps to **~$20.3M / year** in modeled savings. All assumptions are explicit and customer-editable.

Full analysis with formulas, source citations, and Mermaid diagrams: [docs/BUSINESS_VALUE.md](docs/BUSINESS_VALUE.md).

## License and Attribution
- License: MIT ([LICENSE](LICENSE))
- Attribution: Michael Yaacoub at Microsoft
