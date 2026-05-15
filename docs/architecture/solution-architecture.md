# Solution Architecture

## 1. Goals
- Predict part shortages before line impact.
- Classify severity and prescribe action.
- Keep Supplier Business Manager (SPM) in the approval loop.
- Use Microsoft Fabric ontology context for business-aware AI recommendations.
- Reuse existing Azure resources where possible in resource group `ai-myaacoub`.
- Reduce late-stage shortage load by prioritizing high-persistence shortages first.

## 2. Deployment Constraints
- Data plane services run through private endpoints and private VNet integration.
- UI remains internet-accessible for authorized users.
- Runtime values are managed through config files only.

## 3. Logical Architecture
```mermaid
flowchart LR
  subgraph Public Zone
    UI[Ionic Angular UI]\n(Internet Accessible)
  end

  subgraph Private Data Plane
    FAB[Microsoft Fabric Workspace]\n(Lakehouse + Warehouse)
    ONT[Fabric IQ Ontology Model]
    MLP[Model Training Pipeline]
    ORC[Orchestrator Agent]
    SIA[Supplier Intelligence Agent]
    IRA[Inventory Rebalancing Agent]
    SBA[Substitution and BOM Agent]
    DSA[Demand Signal Agent]
    EDA[Escalation and Decision Agent]
    FB[SPM Feedback Table]
  end

  subgraph Azure Shared Resources
    RG[Resource Group: ai-myaacoub]
    PE[Private Endpoints]
    VNET[Private VNet]
  end

  UI -->|Prompt + Dashboard Requests| ORC
  ORC --> SIA
  ORC --> IRA
  ORC --> SBA
  ORC --> DSA
  ORC --> EDA
  ORC --> FAB
  FAB --> ONT
  FAB --> MLP
  ORC --> FB
  FB --> MLP

  PE --> FAB
  VNET --> PE
  RG --> VNET
  RG --> PE
```

## 4. Resolution Strategy
- Use severity prediction to estimate which week-8 shortages will persist to week 1.
- Rank all clearing options using weighted score:

$$
score = 0.5 \times P(success) + 0.3 \times TimeFitness + 0.2 \times CostFitness
$$

- Evaluate 13 clearing event classes in each recommendation cycle:
  - Supplier events: 5
  - Internal events: 7
  - Demand events: 1

## 5. Data and Feedback Lifecycle
```mermaid
sequenceDiagram
  participant D as Source Tables
  participant F as Fabric Lakehouse
  participant M as ML Pipeline
  participant A as Orchestrator Agent
  participant X as Specialist Agents
  participant S as Supplier Business Manager

  D->>F: Ingest and normalize daily snapshots
  F->>M: Build feature dataset (730 days)
  M->>A: Publish prediction model + thresholds
  A->>X: Dispatch best clearing path tasks
  X->>A: Return ranked recommendations
  A->>S: Recommend shortage path with rationale
  S->>A: Approve or reject with comments
  A->>F: Save feedback outcome
  F->>M: Retrain with accepted outcomes
```

## 6. Phased MVP
- Phase 1: Integrate SAP, Kinaxis, and MAST; deploy persistence/severity model.
- Phase 2: Enable Supplier Intelligence and Demand Signal agents for highest automation gain.
- Phase 3: Add Inventory Rebalancing and Substitution and BOM agents with deeper cross-site and engineering data.
- Phase 4: Run full Orchestrator with Escalation and Decision handoff summaries.

## 7. Severity Classification
- Critical: shortage probability >= 0.80
- High: shortage probability >= 0.65 and < 0.80
- Medium: shortage probability >= 0.45 and < 0.65
- Low: shortage probability < 0.45

## 8. Recommended Recovery Paths
- Path A: Expedite alternate supplier.
- Path B: Reallocate inventory across plants.
- Path C: Re-sequence production and controlled demand shaping.
- Path D: Monitor baseline replenishment.
