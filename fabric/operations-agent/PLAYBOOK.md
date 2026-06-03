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
6. Run the entire operator loop **inside Microsoft Teams** — Adaptive Cards with one-click Approve / Decline / Snooze / Open in Cockpit, severity-colored headers, @-mentions for Critical-only escalations.
7. Close the human-in-the-loop — every approve/decline/snooze captured for the next retraining cycle.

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
| **R7** | `ShortageEvent.ztype` ∈ {BRICKRED, BLACK} **or** `pred_shortage_risk.risk_band = Critical` | `PostCriticalWarRoomAlert` |
| **R8** | Open Critical-or-High shortage has `days_until_need × 24 < slaBreachWindowHours` and no Approve recorded | `SlaBreachProactiveAlert` |
| **R9** | Every Friday at `weeklyRetroHourUtc` | `WeeklyExecRetrospective` |
| **R10** | Every Monday at `supplierScorecardHourUtc` | `SupplierScorecardDigest` |
| **R11** | At each entry in `handoffHoursUtc` (default 06/14/22 UTC) | `HandoffToNextShift` |
| **R12** | On every Approve / Decline / Snooze button click in any card | `ResolveShortageWithFeedback` |

The Operations Agent runtime only supports **single-condition** rules (no AND-chained conditions per the [preview limitations](https://learn.microsoft.com/fabric/real-time-intelligence/operations-agent-limitations)). Composite rules above (R2, R4, R5) are evaluated by combining a single-condition trigger with a filter expression on the entity binding.

## Custom actions

Each action becomes an entry in the agent's Teams card with a one-click Approve / Decline pair. The downstream connector is a Power Automate flow that runs **as the agent creator** — verify least-privilege RBAC before going live.

| Action | Trigger rules | Parameters | Connector | Card template |
|---|---|---|---|---|
| `Daily Brief - Operations Manager` | portal-scheduled | _none_ | Power Automate | (portal-managed, preserved across re-runs) |
| `ApproveClearingPath` | R1, R2, R3 | `shortage_id`, `recommended_path`, `risk_band`, `expected_impact_usd`, `owner_role`, `days_until_need`, `plant`, `part_number`, `supplier_code`, `rationale` | Power Automate | [approve_clearing_path](./teams-cards/approve_clearing_path.adaptive.json) |
| `EscalateToProcurement` | R4 | `supplier_code`, `otd_pct`, `open_critical_count` | Power Automate | [escalate_to_procurement](./teams-cards/escalate_to_procurement.adaptive.json) |
| `FlagDemandSpike` | R5 | `part_number`, `plant`, `forecast_qty`, `available_cover`, `horizon_weeks` | Power Automate | [flag_demand_spike](./teams-cards/flag_demand_spike.adaptive.json) |
| `PostDailyDigest` | R6 | `open_critical_count`, `open_high_count`, `path_swap_count_24h`, `top5_parts_json`, `supplier_watch_json` | Teams message | [post_daily_digest](./teams-cards/post_daily_digest.adaptive.json) |
| `PostCriticalWarRoomAlert` | R7 | `shortage_id`, `severity_band`, `risk_band`, `recommended_path`, `expected_impact_usd`, `owner_role`, `plant`, `supplier_code` | Teams message | [post_critical_war_room](./teams-cards/post_critical_war_room.adaptive.json) |
| `SlaBreachProactiveAlert` | R8 | `shortage_id`, `hours_to_breach`, `current_owner`, `escalation_target` | Teams message | [sla_breach_proactive_alert](./teams-cards/sla_breach_proactive_alert.adaptive.json) |
| `WeeklyExecRetrospective` | R9 | `week_starting`, `cleared_count`, `added_count`, `avg_time_to_decision_hrs`, `path_win_rate_pct`, `learning_note` | Teams message | [weekly_exec_retrospective](./teams-cards/weekly_exec_retrospective.adaptive.json) |
| `SupplierScorecardDigest` | R10 | `scorecard_json` (top 10 suppliers by composite risk) | Teams message | [supplier_scorecard_digest](./teams-cards/supplier_scorecard_digest.adaptive.json) |
| `HandoffToNextShift` | R11 | `shift_label`, `open_critical_count`, `open_high_count`, `pending_approval_count`, `expiring_snooze_count` | Teams message | [handoff_to_next_shift](./teams-cards/handoff_to_next_shift.adaptive.json) |
| `ResolveShortageWithFeedback` | R12 | `shortage_id`, `decision`, `decided_path`, `decline_reason_code`, `decline_reason_comment`, `operator_email` | Power Automate | (no card — invoked by card button POST) |

## Thresholds

| Knob | Default | Notes |
|---|---|---|
| `launchWindowDays` | 56 | 8-week launch horizon. |
| `otdFloorPct` | 85.0 | Below this the supplier is paged. |
| `forecastHorizonWeeks` | 8 | Match the ML demand forecaster horizon. |
| `criticalRiskScoreFloor` | 0.80 | Mirrors `mlcfg.risk_band_thresholds`. |
| `highRiskScoreFloor` | 0.60 | Mirrors `mlcfg.risk_band_thresholds`. |
| `dailyDigestHourUtc` | 14 | 9 AM US-East / 10 AM US-East-DST. |
| `weeklyRetroHourUtc` | 21 | Friday 4 PM US-East. |
| `supplierScorecardHourUtc` | 13 | Monday 8 AM US-East. |
| `slaBreachWindowHours` | 8 | Proactive escalation window. |
| `snoozeWindowHours` | 4 | Per-event re-card suppression window. |
| `handoffHoursUtc` | `[6, 14, 22]` | Day / Swing / Night shift hand-off cards. |

## Vocabulary (must match the data exactly)

- Severity bands worst-to-best: `BRICKRED`, `BLACK`, `RED`, `YELLOW`, `GREEN`. Never use AMBER, ORANGE, Watch, or Healthy.
- ML risk bands (title-case): `Critical`, `High`, `Medium`, `Low`.
- Clearing paths (exact labels): `PATH A: EXPEDITE ALTERNATE SOURCE`, `PATH B: PULL REGIONAL BUFFER STOCK`, `PATH C: RE-SEQUENCE PRODUCTION`, `PATH D: MONITOR ONLY`.
- Owner roles: `SBM` (Path A), `SCSP` / Procurement (Path B), `MFG` / `PMO` (Path C), `PMO` (Path D).

## Microsoft Teams Playbook

The Operations Agent runs the entire operator loop inside one Teams channel — the **Parts Shortages War Room** channel of the Fabric workspace. Cards arrive as **Adaptive Cards v1.5**; the card layout, severity colors, button order, mention strategy, escalation chain, and suppression windows are all encoded in [`operations_agent_spec.json`](./operations_agent_spec.json) under the top-level `teamsPlaybook` block so the agent prompt and the card surface stay in sync.

### Card layout

Every card uses the same three-region layout: a bleed `Container` with a severity-colored header → a `FactSet` body with the agent's evidence → an `ActionSet` footer with one-click buttons. The header color comes from the spec's `severityColorMap`:

| ShortageEvent.ztype | Adaptive Card style | Visual meaning |
|---|---|---|
| `BRICKRED` | `attention` | Critical war room |
| `BLACK` | `attention` | Critical war room |
| `RED` | `warning` | High — act this shift |
| `YELLOW` | `accent` | Medium — monitor |
| `GREEN` | `good` | Cleared / healthy |

### Button order (every actionable card)

1. **Approve** — fires the Power Automate flow with the recommended path; logs feedback via `ResolveShortageWithFeedback`.
2. **Decline** — opens an inline `Action.ShowCard` that prompts for a reason code + free-text comment, then fires the same feedback flow with `decision=Decline`.
3. **Snooze 4h** — fires the feedback flow with `decision=Snooze`. No re-card for the configured `snoozeWindowHours`.
4. **Open in Cockpit** — `Action.OpenUrl` to the shortages cockpit deep-linked to the `shortageId`.

### Mention strategy

- **Critical** → `@sbm-on-call` **and** `@plant-lead` (controlled by `teamsPlaybook.mentionPolicy.Critical`).
- **High** → `@sbm-on-call` only.
- **Medium / Low** → no @-mention (status only).

### Escalation chain (`teamsPlaybook.escalationChain`)

| Recommended path | Primary owner | Escalation target (R8 SLA breach) |
|---|---|---|
| PATH A: EXPEDITE ALTERNATE SOURCE | SBM | SBM Director |
| PATH B: PULL REGIONAL BUFFER STOCK | SCSP | SCSP Lead |
| PATH C: RE-SEQUENCE PRODUCTION | MFG | Plant Manager |
| PATH D: MONITOR ONLY | PMO | SBM |

### Suppression rules

- Per `shortage_id` re-card silence after Snooze: `snoozeWindowHours` (default **4 h**).
- Per `shortage_id` re-card silence after Decline: **24 h**.
- **Override:** re-card immediately when severity band escalates **or** when `recommended_path` changes — the operator must see path-swaps even inside a suppression window.

### Daily / weekly / shift cadences

- `PostDailyDigest` — once per business day at `dailyDigestHourUtc` (default 14:00 UTC).
- `WeeklyExecRetrospective` — every Friday at `weeklyRetroHourUtc` (default 21:00 UTC).
- `SupplierScorecardDigest` — every Monday at `supplierScorecardHourUtc` (default 13:00 UTC).
- `HandoffToNextShift` — at each entry of `handoffHoursUtc` (default `[6, 14, 22]` UTC).

### Approval / feedback flow

```mermaid
flowchart LR
    A[Open shortage in cockpit] --> B{Agent rule fires?}
    B -- R1/R2/R3 --> C[ApproveClearingPath card to Teams]
    B -- R7 --> D[War-room card to Teams]
    B -- R8 --> E[SLA-breach card to escalation owner]
    C -- Approve --> F[Power Automate opens SBM ticket]
    C -- Decline --> G[Reason captured]
    C -- Snooze --> H[4h suppression]
    F --> I[ResolveShortageWithFeedback writes ML feedback log]
    G --> I
    H --> I
```

### Card templates

All nine Adaptive Card v1.5 JSON templates live in [`./teams-cards/`](./teams-cards/) and are referenced from each action's `teamsCardTemplate` field in the spec. They use mustache-style placeholders that the Power Automate flow (or the OperationsAgent Teams connector at preview-GA) fills in with the action's parameter values.

### Refusal sentence

When the agent is asked something the ontology can't answer, it replies verbatim with `teamsPlaybook.refusalSentence` so operators learn to recognize a real data gap vs. a model hesitation:

> I do not have the requested signals in the connected parts-shortages ontology right now.

## Responsible AI

Every recommendation requires explicit human approval in Teams before any downstream connector executes. The agent **never** writes back into the warehouse. Operations expire if no action is taken within three days (preview platform default).
