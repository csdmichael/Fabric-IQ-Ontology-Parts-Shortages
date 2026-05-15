# Human-in-the-Loop Feedback Loop

## Flow
1. Model predicts shortage probability and severity.
2. Orchestrator requests ranked options from specialist agents.
3. Specialist agents contribute supplier, inventory, substitution, and demand perspectives.
4. Orchestrator proposes one or more remediation paths with ranked rationale.
5. Supplier Business Manager approves or rejects path with rationale.
6. Unresolved cases are routed through escalation briefing.
7. Decision is persisted in `ecc.zspm_shortages_feedback`.
8. Retraining pipeline uses approved outcomes to update model.

## Specialist Agent Roles in Learning
- Supplier Intelligence Agent: labels stale supplier updates and commitment misses.
- Inventory Rebalancing Agent: records cross-site transfer success and lead-time impact.
- Substitution and BOM Agent: tracks approved substitute usage and engineering turnaround.
- Demand Signal Agent: captures auto-clearing events caused by push, pull, place, and cancel demand shifts.
- Escalation and Decision Agent: tracks unresolved reason codes and missing data categories.

## Feedback Signals Used for Training
- Approved path selection frequency.
- Realized service-level outcomes by path.
- False positive and false negative decisions.
- Time-to-resolution after recommendation.

## Governance
- All recommendation executions require explicit SPM approval.
- Approval and comments are immutable audit events.
- Retraining must publish model metrics before promotion.
- Escalation briefs must include attempted paths, data gaps, and supplier history.
