# Fabric IQ Ontology | Part Shortages Intelligence

![Fabric IQ Re-Architected Architecture](docs/Architecture.png)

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
15. [Managed Identity and RBAC](#managed-identity-and-rbac)
16. [Observability, Reliability, and DR](#observability-reliability-and-dr)
17. [Environment Strategy and Release Governance](#environment-strategy-and-release-governance)
18. [Execution Runbook](#execution-runbook)
19. [Repository Structure](#repository-structure)
20. [License and Attribution](#license-and-attribution)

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
  ECC_ZSPM_SHORTAGES ||--o{ ECC_ZSPM_SHORTAGES_FEEDBACK : reviewed_by_spm
```

### 4. Semantic Model Star
```mermaid
flowchart LR
  D1[dim_date] --> F1[fact_shortage_events]
  D2[dim_material] --> F1
  D3[dim_supplier] --> F1
  D4[dim_plant] --> F1
  F1 --> F2[fact_shortage_feedback]
```

### 5. Fabric Ontology Concept Model
```mermaid
flowchart LR
  M[Material]
  S[Supplier]
  P[Plant]
  O[ProductionOrder]
  E[ShortageEvent]
  R[RecommendationPath]
  F[FeedbackEvent]
  X[AgentExecution]
  K[SemanticMeasure]

  M -->|belongsToPlant| P
  M -->|providedBySupplier| S
  O -->|drivesShortageRisk| E
  E -->|hasRecommendationPath| R
  F -->|relatesToShortage| E
  F -->|approvedBySPM| S
  R -->|generatedByAgent| X
  X -->|usesSemanticModel| K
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
  NAV[Left Navigation]
  NAV --> SO[Solution Overview]
  NAV --> PIPE[End-to-End Pipeline]
  NAV --> RPT[Reports and Dashboards]
  NAV --> AG[AI Agents]

  AG --> A1[Foundry Agent Layer]
  AG --> A2[Agent Prompt Lab 50]
  AG --> A3[Agent Packaging]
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
1. Forecasting
- Target: next-horizon shortage persistence/rate
- Algorithm: weighted ensemble of GradientBoostingRegressor + RandomForestRegressor
- Metrics: MAE, RMSE, R2

2. Risk Classification
- Targets: shortage risk and severity class
- Algorithm: RandomForestClassifier (binary + multiclass) with grid-search tuning
- Metrics: accuracy, F1, class report

3. Recommendation (Prescriptive)
- Models: policy + calibrated outcome model
- Ranking score:

$$
score = 0.5 \times P(success) + 0.3 \times TimeFitness + 0.2 \times CostFitness
$$

### Applied ML Best Practices for Accuracy + Interpretability
Forecasting (t+1 shortage rate):
- Time-aware cross-validation using TimeSeriesSplit.
- Two-model ensemble (GBR + RandomForestRegressor) weighted by inverse validation MAE.
- Grid-search tuning for tree depth, estimators, and learning dynamics.
- Holdout evaluation on latest time window to avoid leakage and overfitting.

Risk classification (binary shortage + severity):
- Stratified holdout split to preserve class distributions.
- Grid-search tuning for both binary and severity classifiers.
- Class-weight balancing to reduce minority-class underfitting.
- Brier score monitoring for probability quality (binary classifier).
- Top feature-importance reporting for model explainability.

Recommendation models (policy + outcome success):
- Grid-search tuning for policy and outcome random-forest models.
- CalibratedClassifierCV (sigmoid) for more reliable outcome probabilities.
- Composite ranking score combining policy likelihood and calibrated success likelihood.
- Feature-importance export and strict holdout validation for governance.

Implementation artifact:
- [fabric/notebooks/train_shortage_model.py](fabric/notebooks/train_shortage_model.py)

## Semantic Model and Ontology
- Ontology artifact: [fabric/ontology/fabric_iq_ontology.ttl](fabric/ontology/fabric_iq_ontology.ttl)
- Semantic model artifact: [fabric/semantic-model/fabric_iq_semantic_model.json](fabric/semantic-model/fabric_iq_semantic_model.json)

Semantic model coverage:
- Facts: shortage events, shortage feedback
- Dimensions: date, material, supplier, plant
- KPIs: total shortages, critical shortages, average probability, SPM approval rate, recommendation success rate

## AI Agents Layer (Foundry)
Foundry project endpoint:
- `https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default`

Design:
- Authentication mode: managed identity
- Foundry access path: private endpoint only
- Public network access for Foundry project: disabled
- UI prompt lab executes through chat assistant API endpoint

UI integration:
- Foundry overview page: [src/app/pages/ai-agents/ai-agents.page.ts](src/app/pages/ai-agents/ai-agents.page.ts)
- Prompt lab page (50 prompts, copy/edit/execute/history): [src/app/pages/prompts/prompts.page.ts](src/app/pages/prompts/prompts.page.ts)
- Prompt dataset: [src/assets/data/fabric-agent-prompts.json](src/assets/data/fabric-agent-prompts.json)

Agent interaction model:
- Prompt lab supports load, edit, copy, execute, and execution history.
- API call includes prompt, optional session identifier, model metadata, and auth mode.
- Response contract includes assistant output with optional session and trace identifiers.

Private endpoint policy for Foundry:
- Foundry traffic is routed through private endpoint and private DNS resolution.
- Public network access to Foundry is disabled in runtime posture.
- Deployment checks validate Foundry private endpoint and DNS resource presence before promotion.

## Service URLs and Swagger
Current service endpoints (from runtime config):

| Service | URL |
|---|---|
| UI Base URL | https://fabriciq-shortages-ui-b3.azurewebsites.net |
| API Base URL | https://fabriciq-shortages-api-b3.azurewebsites.net |
| API Chat Assistant | https://fabriciq-shortages-api-b3.azurewebsites.net/agents/chat |
| API Prompts | https://fabriciq-shortages-api-b3.azurewebsites.net/data-agents/prompts |
| API Lakehouse Query | https://fabriciq-shortages-api-b3.azurewebsites.net/lakehouse/query |
| Foundry Project | https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default |
| Swagger UI | https://fabriciq-shortages-api-b3.azurewebsites.net/docs |
| OpenAPI JSON | https://fabriciq-shortages-api-b3.azurewebsites.net/openapi.json |

Swagger/OpenAPI configuration:
- Swagger UI: `/docs`
- ReDoc: `/redoc`
- OpenAPI spec: `/openapi.json`
- FastAPI implementation: [api/main.py](api/main.py)
- API setup notes: [api/README.md](api/README.md)

Example URLs in deployed environment:
- Swagger UI: `https://fabriciq-shortages-api-b3.azurewebsites.net/docs`
- OpenAPI JSON: `https://fabriciq-shortages-api-b3.azurewebsites.net/openapi.json`

## Data Contracts and Topic Model
The UI and orchestration pages are topic-driven through API contracts.

Core endpoint contracts:
- `shortageSignals`: shortage prediction and recommendation results.
- `shortageFeedback`: SPM decisions and outcome updates.
- `dataAgentPrompts`: curated prompt catalog.
- `chatAssistant`: Foundry-backed conversational execution endpoint.
- `lakehouseQuery`: topic-based retrieval for dataflow and analytics views.

Core topics powering the experience:
- `dataflowSteps`, `mlProblems`
- `ingestionVolume`, `ingestionQuality`
- `featureImportance`, `coefficientMatrix`
- `trainingMetrics`, `predictionsInsights`
- `agentStages`, `feedbackLearning`
- `powerBiAssets`, `recentFeedback`

Contract design rules:
- Version topic payloads without breaking existing consumers.
- Keep schema evolution backward compatible when possible.
- Treat null/empty payloads as valid operational states and surface clear UX messaging.

## UI Pages and Navigation
Main UI routes:
- Home and architecture
- Data ingestion
- Feature engineering
- Model training
- Predictions and insights
- Agent orchestration
- Visualization layer
- Feedback and learning
- Power BI reports
- AI Agents:
  - Foundry Agent Layer
  - Agent Prompt Lab (50)
  - Agent Packaging

## Configuration Files
1. [fabric/config/runtime.config.json](fabric/config/runtime.config.json)
- runtime targets for Fabric, networking, training, and Foundry agent layer
- includes Foundry project endpoint, managed identity auth mode, private endpoint requirement, and public network disable flag

2. [src/assets/config/app-config.json](src/assets/config/app-config.json)
- UI runtime contract
- includes endpoint maps, topic maps, chat assistant endpoint, and Foundry metadata used by agent pages

3. [src/assets/config/profiles/local.app-config.json](src/assets/config/profiles/local.app-config.json)
4. [src/assets/config/profiles/dev.app-config.json](src/assets/config/profiles/dev.app-config.json)
5. [src/assets/config/profiles/prod.app-config.json](src/assets/config/profiles/prod.app-config.json)
- environment profiles with base URL wiring for local and deployed API/UI targets
- synchronized through [scripts/sync_fabric_ui_config.py](scripts/sync_fabric_ui_config.py)

3. [fabric/config/deployment.target.json](fabric/config/deployment.target.json)
- deployment-time environment mapping

Config-only onboarding policy:
- onboard customer by updating config values and loading customer OneLake data
- no hardcoded tenant values in source code

Configuration governance:
- Keep environment overlays separated (dev/test/prod) with explicit promotion controls.
- Validate config schema in CI before deployment workflows run.
- Restrict production config changes to approved pipeline paths.

## MLOps and Continuous Learning Lifecycle
Training and evaluation flow:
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
Numbered workflows align to dataflow sequence:
1. [01-dataflow-validate.yml](.github/workflows/01-dataflow-validate.yml)
2. [02-dataflow-model-train.yml](.github/workflows/02-dataflow-model-train.yml)
3. [03-dataflow-deploy-fabric.yml](.github/workflows/03-dataflow-deploy-fabric.yml)
4. [04-dataflow-deploy-api.yml](.github/workflows/04-dataflow-deploy-api.yml)
5. [05-dataflow-deploy-ui.yml](.github/workflows/05-dataflow-deploy-ui.yml)
6. [06-dataflow-smoke-test.yml](.github/workflows/06-dataflow-smoke-test.yml)
7. [07-dataflow-deploy-foundry-agents.yml](.github/workflows/07-dataflow-deploy-foundry-agents.yml)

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

## Managed Identity and RBAC
Required identity model:
- User-assigned managed identity for agent API/runtime
- OIDC for workflow deployment identity

Minimum RBAC roles:
1. `Cognitive Services OpenAI User`
- scope: Foundry AI Services resource
- purpose: invoke model/agent inference APIs

2. `Reader`
- scope: Foundry project resource group
- purpose: metadata discovery and health validation in deployment workflow

3. `Fabric Workspace Contributor` (or equivalent Fabric workspace role)
- scope: Fabric workspace
- purpose: read semantic data and persist feedback loop outputs

Private endpoint requirements:
- Foundry project endpoint must resolve through private DNS zone `privatelink.services.ai.azure.com`
- Foundry private endpoint resource must be present before promotion
- data plane private endpoints must remain active for Fabric lakehouse/warehouse

Least-privilege principles:
- Assign roles to managed identities only at required scope.
- Avoid wildcard or overly broad subscription-level grants.
- Review role assignment drift on a regular governance cadence.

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

## Execution Runbook
1. Validate and build
```bash
npm run build
python -m compileall fabric
python -m compileall scripts
```

2. Validate runtime config completeness.
- Confirm endpoint/topic contracts in `src/assets/config/app-config.json`.
- Confirm Foundry private endpoint posture and managed identity mode.

3. Run workflow sequence 01 -> 07.

4. Functional verification.
- Verify prompt lab can execute prompts and receive chat responses.
- Validate Power BI and feedback pages consume topic-driven API data.
- Validate routing between predictions, feedback, and report drill-through paths.

5. Operational verification.
- Confirm workflow artifacts and logs are captured.
- Confirm private endpoint and RBAC prerequisites remain compliant after deployment.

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
