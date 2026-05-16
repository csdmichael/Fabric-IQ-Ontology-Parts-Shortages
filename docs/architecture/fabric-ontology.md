# Fabric IQ Ontology

## Purpose
The ontology adds business meaning to disconnected operational tables so the AI agent reasons with domain context, not only raw columns.

## Core Entities
- Material
- Supplier
- Plant
- ProductionOrder
- ShortageEvent
- RecommendationPath
- FeedbackEvent
- AgentExecution
- SemanticMeasure

## Key Relationships
- `belongsToPlant`
- `providedBySupplier`
- `drivesShortageRisk`
- `hasRecommendationPath`
- `approvedBySPM`
- `relatesToShortage`
- `generatedByAgent`
- `usesSemanticModel`

## Key Metrics
- `shortageProbability`
- `severityBand`
- `confidenceScore`
- `feedbackOutcome`
- `agentTraceId`
- `foundryProjectEndpoint`
- `privateEndpointRequired`
- `managedIdentityAuth`

## Ontology Artifact
- File: `fabric/ontology/fabric_iq_ontology.ttl`

## How Agent Uses Ontology
1. Resolve data entities across source schemas.
2. Map shortage event to impacted production context.
3. Recommend path based on severity and policy constraints.
4. Accept SPM feedback and record outcome.
5. Retrain model with ontology-aware features.
