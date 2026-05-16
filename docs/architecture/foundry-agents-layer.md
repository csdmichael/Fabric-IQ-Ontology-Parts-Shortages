# Foundry Agents Layer

## Purpose
This layer exposes recommendation and analysis capabilities through Azure AI Foundry using managed identity and private networking.

## Foundry Project Endpoint
- `https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default`

## Private Endpoint Topology
```mermaid
flowchart LR
  UI[Angular UI]
  API[Agent API Layer]
  VNET[Private VNet]
  PEFOUNDRY[Private Endpoint: Foundry]
  PEDATA[Private Endpoints: Fabric Data Plane]
  DNS[Private DNS Zones]
  FOUNDRY[Azure AI Foundry Project]
  FABRIC[Fabric OneLake and Warehouse]

  UI --> API
  API --> VNET
  VNET --> PEFOUNDRY
  VNET --> PEDATA
  PEFOUNDRY --> FOUNDRY
  PEDATA --> FABRIC
  DNS --> PEFOUNDRY
  DNS --> PEDATA
```

## Agent Execution Flow
```mermaid
sequenceDiagram
  participant U as User
  participant W as Web UI
  participant A as Agent API
  participant MI as Managed Identity
  participant F as Foundry Project
  participant D as Fabric Data

  U->>W: Select prompt and edit
  W->>A: POST /agents/chat
  A->>MI: Acquire token
  MI-->>A: Access token
  A->>F: Invoke Foundry agent (private endpoint)
  F->>D: Query curated shortage context
  D-->>F: Facts and features
  F-->>A: Agent response
  A-->>W: Response with trace metadata
  W-->>U: Render answer and history
```

## RBAC Baseline
- Managed identity for API/agent runtime
- `Cognitive Services OpenAI User` on Foundry AI Services resource
- `Reader` on Foundry project resource group scope
- Fabric workspace role for read/write to required semantic model and feedback tables
