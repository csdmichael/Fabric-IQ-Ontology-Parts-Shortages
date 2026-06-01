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
| Customer-editable ML configuration (algorithm, hyperparameters, features, action paths) without code changes | `ml_config_*` tables in the Lakehouse Delta `mlcfg.*` schema are the single source of truth; the 01-03 design notebooks under `fabric/notebooks/` read them at runtime, and `api/onelake_ml_reads.py` exposes them read-only to the UI | Implemented |
| Versioned model registry with active-version pointer, training metrics, feature importance, rolling performance and efficiency surfaced in UI | Seven `ml_*` diagnostic tables (`ml_model_registry`, `ml_training_metrics`, `ml_feature_importance`, `ml_coefficient_matrix`, `ml_selected_features`, `ml_performance`, `ml_efficiency`) in the Lakehouse Delta `ml.*` schema + Model Registry view on `/admin/ml-performance` (read-only; activation is performed by the design notebooks writing `status='active'` directly to the Delta table) | Implemented |
| All UI and API data must come from OneLake; show an explicit error banner instead of synthetic/mock data on failure | API returns `503 ONELAKE_UNAVAILABLE` / `ONELAKE_TOPIC_UNAVAILABLE`; UI removed `getFallbackTopicData()`, the `powerBiAssets`/`feedbackLearning` mock catalogs, and the `FALLBACK_ONTOLOGY_ROWS` array; pages render `<app-data-availability-banner>` with retry | Implemented |
| OneLake Tables admin page must distinguish input vs ML output vs customer-editable config tables | `OneLakeTableCategory = 'input' \| 'output' \| 'config'`; Data Sources → OneLake Tables exposes three filter chips and color-coded badges; catalog is `fabric/config/onelake-table-descriptions.json` | Implemented |
| Business operations experience | Business role routes expose reports, dashboards, predictions, feedback, and recommendation copilot | Implemented |
| Ontology-supported reasoning context | Ontology generation/deployment scripts and ontology explorer/report artifacts available | Implemented |

## Notes

- The website now includes a dedicated business report entry for shortages by criticality with drill-through to recommendation context.
- Foundry deployment workflow has been consolidated so workflow 07 both validates/provisions dependencies and deploys/provisions agent endpoints.
