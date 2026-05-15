# Best Practices

## Configuration
- Keep all endpoints, IDs, thresholds, and environment values in JSON config files.
- Never hardcode workspace IDs, model endpoints, or private endpoint identifiers.

## Security and Networking
- Use private endpoints and private VNet for data plane services.
- Keep UI public with authentication and least-privilege API access.
- Reuse vetted resources in resource group `ai-myaacoub` where applicable.

## Data Engineering
- Generate 730-day synthetic baseline when historical coverage is insufficient.
- Track schema drift for all source tables.
- Version ontology updates and feature definitions.

## AI and MLOps
- Monitor precision, recall, and false-positive rates by severity tier.
- Require SPM approval path outcomes in model retraining data.
- Gate production model promotion on operational KPI thresholds.

## Documentation
- Keep README as source of truth for architecture and operations.
- Keep prompt catalog organized and versioned under `docs/Prompts.txt`.
