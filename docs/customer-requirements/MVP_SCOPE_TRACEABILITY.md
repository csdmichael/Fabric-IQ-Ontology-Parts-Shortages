# MVP Scope Traceability (Customer Requirements)

This checklist maps the MVP intent in customer requirement notes to implemented system capabilities.

## Requirement Inputs Reviewed

- `2026.05.12. Part Shortages Fabric Ontology Use Case.txt`
- `Tables.txt`

## MVP Coverage Matrix

| Customer MVP intent | System implementation | Status |
|---|---|---|
| Predict part shortages from Fabric data | Model training pipeline (`02-dataflow-model-train.yml`) trains forecasting, risk, and recommendation models from OneLake extracts | Implemented |
| Classify shortage severity / criticality | Risk and severity outputs available in API lakehouse query topics (`shortageSeverity`, `predictionsInsights`) and rendered in business dashboards/reports pages | Implemented |
| Human-in-the-loop SPM workflow | Feedback table (`ecc.zspm_shortages_feedback`), feedback API endpoints, and feedback learning/report pages integrated in UI/API | Implemented |
| Recommend mitigation paths (Path A-D) | Recommendation outputs in predictions feed and recommendation copilot guidance; drill-through from criticality report to recommendation context | Implemented |
| Feedback loop into model lifecycle | Feedback learning visualizations and model training pipeline consume feedback datasets with fallback generation for schema mismatches | Implemented |
| Work from customer source tables (20 tables) | OneLake object tables and metadata catalog aligned with customer table inventory in `Tables.txt` | Implemented |
| Business operations experience | Business role routes expose reports, dashboards, predictions, feedback, and recommendation copilot | Implemented |
| Ontology-supported reasoning context | Ontology generation/deployment scripts and ontology explorer/report artifacts available | Implemented |

## Notes

- The website now includes a dedicated business report entry for shortages by criticality with drill-through to recommendation context.
- Foundry deployment workflow has been consolidated so workflow 07 both validates/provisions dependencies and deploys/provisions agent endpoints.
