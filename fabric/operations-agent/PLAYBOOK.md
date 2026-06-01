# Fabric IQ Operations Agent — `on_part_shortages` Playbook

> **Source of truth:** [`fabric/operations-agent/operations_agent_spec.json`](./operations_agent_spec.json)
> **Portal config:** https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/operationalagents/19b27ae5-6c88-4a9d-9833-8cbf82f9f041/config
> **Runtime:** Microsoft Fabric Real-Time Intelligence — **Operations Agent (preview)**
> **Provisioning:** [`scripts/provision_operations_agent.ps1`](../../scripts/provision_operations_agent.ps1)

The `on_part_shortages` agent is the *always-on* counterpart to the three persistent Foundry chat agents (`fabric-data-agent`, `foundry-orchestrator`, `chat-assistant`). Where those agents answer when an operator asks, the Operations Agent watches the warehouse on a 5-minute cadence, applies the playbook below, and pushes a one-click Approve/Decline card to Microsoft Teams the moment a Critical or High shortage appears — before the SLA window closes.

## Business goals

1. Identify every open parts shortage at material risk of slipping a customer launch inside the 1-8 week horizon, and surface it to the SBM before the SLA window closes.
2. Continuously score the open shortage queue against the ML risk classifier and the ML action recommender; escalate any shortage whose risk band has just changed.
3. For every Critical or High shortage, recommend exactly one of the four clearing paths (PATH A..D) with the expected USD impact so the SBM can approve or decline in Teams.
4. Detect supplier-health regressions early (rolling OTD below the configured floor).
5. Detect demand spikes early (forecast > on-hand cover + open PO coverage).
6. Close the human-in-the-loop — every approve/decline/comment captured for the next retraining cycle.

## Knowledge sources

A single ontology binding (Fabric IQ Parts Shortages Ontology, lakehouse `lh_part_shortages_v2`) gives the agent access to the live operational tables **and** the ML prediction tables in one model.

| Entity | Backing table | Purpose |
|---|---|---|
| `ShortageEvent` | `ecc.zspm_shortages` | Live shortage queue. Severity band lives on column `ztype`. |
| `Supplier` | `mdm.supplier` | Supplier master data (SBM, SCSP, SCM lead ownership). |
| `SupplierActionCode` | `ecc.zsupp_code_mstr` | Operational remediation short-codes. |
| `MaterialPlant` | `ecc.marc` | Per-plant material master; safety stock (`eisbe`), reorder min (`minbe`). |
| `PurchaseOrder` | `ecc.ekko` | PO header. |
| `PurchaseOrderLine` | `scm.rpt_purchase_orders` | Open PO coverage signal. |
| `DemandForecast` | `ecc.zmmforecast` | Operator-supplied baseline forecast. |
| `PredictedShortageRisk` | `ml.pred_shortage_risk` | Risk classifier output — `risk_score`, `risk_band`, `days_until_need`, `gap_qty`. |
| `PredictedAction` | `ml.pred_action_recommendation` | Action recommender output — `recommended_path`, `expected_impact_usd`, `rationale`. |
| `PredictedDemand` | `ml.pred_demand_forecast` | Demand forecaster output — `forecast_qty`, `forecast_low`, `forecast_high`, horizon. |
| `PredictedInsight` | `ml.pred_shortage_insights` | Composite per-shortage insight (preferred when one row per shortage is enough). |

## Operational rules

| ID | Rule | Action |
|---|---|---|
| **R1** | `ml.pred_shortage_risk.risk_band` ∈ {Critical, High} **and** no approved clearing action yet | `ApproveClearingPath` |
| **R2** | `ShortageEvent.ztype` ∈ {BRICKRED, BLACK} **and** `pred_shortage_risk.days_until_need < launchWindowDays` | `ApproveClearingPath` |
| **R3** | `pred_shortage_insights.recommended_path` changed vs. previous scoring run for the same `shortage_id` | `ApproveClearingPath` (rationale = path-swap) |
| **R4** | Supplier rolling OTD < `otdFloorPct` **and** supplier has ≥ 1 open Critical-or-High shortage | `EscalateToProcurement` |
| **R5** | `pred_demand_forecast.forecast_qty > on_hand_cover + open_po_coverage` within `forecastHorizonWeeks` | `FlagDemandSpike` |
| **R6** | Once per business day at `dailyDigestHourUtc` | `PostDailyDigest` |

The Operations Agent runtime only supports **single-condition** rules (no AND-chained conditions per the [preview limitations](https://learn.microsoft.com/fabric/real-time-intelligence/operations-agent-limitations)). Composite rules above (R2, R4, R5) are evaluated by combining a single-condition trigger with a filter expression on the entity binding.

## Custom actions

Each action becomes an entry in the agent's Teams card with a one-click Approve / Decline pair. The downstream connector is a Power Automate flow that runs **as the agent creator** — verify least-privilege RBAC before going live.

| Action | Trigger rules | Parameters | Connector |
|---|---|---|---|
| `ApproveClearingPath` | R1, R2, R3 | `shortage_id`, `recommended_path`, `risk_band`, `expected_impact_usd`, `owner_role`, `rationale` | Power Automate |
| `EscalateToProcurement` | R4 | `supplier_code`, `otd_pct`, `open_critical_count` | Power Automate |
| `FlagDemandSpike` | R5 | `part_number`, `plant`, `forecast_qty`, `available_cover`, `horizon_weeks` | Power Automate |
| `PostDailyDigest` | R6 | `open_critical_count`, `open_high_count`, `path_swap_count_24h` | Teams message |

## Thresholds

| Knob | Default | Notes |
|---|---|---|
| `launchWindowDays` | 56 | 8-week launch horizon. |
| `otdFloorPct` | 85.0 | Below this the supplier is paged. |
| `forecastHorizonWeeks` | 8 | Match the ML demand forecaster horizon. |
| `criticalRiskScoreFloor` | 0.80 | Mirrors `mlcfg.risk_band_thresholds`. |
| `highRiskScoreFloor` | 0.60 | Mirrors `mlcfg.risk_band_thresholds`. |
| `dailyDigestHourUtc` | 14 | 9 AM US-East / 10 AM US-East-DST. |

## Vocabulary (must match the data exactly)

- Severity bands worst-to-best: `BRICKRED`, `BLACK`, `RED`, `YELLOW`, `GREEN`. Never use AMBER, ORANGE, Watch, or Healthy.
- ML risk bands (title-case): `Critical`, `High`, `Medium`, `Low`.
- Clearing paths (exact labels): `PATH A: EXPEDITE ALTERNATE SOURCE`, `PATH B: PULL REGIONAL BUFFER STOCK`, `PATH C: RE-SEQUENCE PRODUCTION`, `PATH D: MONITOR ONLY`.
- Owner roles: `SBM` (Path A), `SCSP` / Procurement (Path B), `MFG` / `PMO` (Path C), `PMO` (Path D).

## Responsible AI

Every recommendation requires explicit human approval in Teams before any downstream connector executes. The agent **never** writes back into the warehouse. Operations expire if no action is taken within three days (preview platform default).
