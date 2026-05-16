# Semantic Model

## Purpose
The semantic model standardizes shortage analytics for Power BI, Foundry agent retrieval, and governance metrics.

## Logical Star Model
```mermaid
flowchart LR
  D1[dim_date]
  D2[dim_material]
  D3[dim_supplier]
  D4[dim_plant]
  F1[fact_shortage_events]
  F2[fact_shortage_feedback]

  D1 --> F1
  D2 --> F1
  D3 --> F1
  D4 --> F1
  F1 --> F2
```

## Core Facts and Dimensions
- Fact: `fact_shortage_events`
- Fact: `fact_shortage_feedback`
- Dimensions: `dim_date`, `dim_material`, `dim_supplier`, `dim_plant`

## KPI Measures
- Total Shortages
- Critical Shortages
- Shortage Probability Avg
- SPM Approval Rate
- Recommendation Success Rate
- Open Critical Exposure

## Artifact
- [fabric/semantic-model/fabric_iq_semantic_model.json](fabric/semantic-model/fabric_iq_semantic_model.json)
