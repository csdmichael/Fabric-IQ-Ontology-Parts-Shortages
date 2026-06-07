# Fabric IQ Operations Agent v2 Playbook

This playbook is the human-readable companion to `fabric/operations-agent/operations_agent_v2_spec.json` and reflects the v2 Operations Agent runtime that watches the BUSINESS ontology and the v2 semantic model.

## Operating rhythm
- Monitoring cadence: every 5 minutes.
- Primary outputs: Microsoft Teams and Power Automate-driven actions.
- Human in the loop: every recommendation requires operator confirmation before downstream actions execute.

## Core rules
1. `R1-critical-or-high`: If `PartShortage.ml_risk_band` is `Critical` or `High` and no matching `ClearingEvent` exists, invoke `ApproveClearingPath`.
2. `R2-severity-window`: If `severity_band` is `BRICKRED` or `BLACK` and `days_until_need` is within the configured launch window, invoke `ApproveClearingPath`.
3. `R3-path-swap`: If the recommended path changes from the previous scoring run, invoke `ApproveClearingPath` with a `path-swap` rationale.
4. `R4-supplier-otd-drop`: If `Supplier360.on_time_clearing_rate` falls below the configured threshold and open shortage count is positive, invoke `EscalateToProcurement`.
5. `R5-demand-spike`: If `MaterialDemandPlan.ml_forecast_mean_qty` exceeds available supply coverage for the same part/plant within the forecast horizon, invoke `FlagDemandSpike`.
6. `R6-daily-digest`: Once per business day at the configured hour, invoke `Daily Brief Email - Operations Manager` and `PostDailyDigest`.
7. `R7-critical-war-room`: If a `BRICKRED`/`BLACK` shortage or `Critical` ml risk appears, invoke `PostCriticalWarRoomAlert`.
8. `R8-sla-breach`: If an open Critical/High shortage is within the SLA breach window and no `ClearingEvent` exists, invoke `SlaBreachProactiveAlert`.
9. `R9-weekly-retro`: Every Friday, invoke `WeeklyExecRetrospective`.
10. `R10-supplier-scorecard`: Every Monday, invoke `SupplierScorecardDigest`.
11. `R11-shift-handoff`: At each handoff window, invoke `HandoffToNextShift`.
12. `R12-feedback-capture`: On each Approve / Decline / Snooze response, invoke `ResolveShortageWithFeedback`.

## Daily brief email action
- `Daily Brief Email - Operations Manager` is the email-oriented companion to the Teams daily brief.
- Use it for a business-day digest that includes open Critical/High shortages, recommended path shifts, and the current supplier watch list.

## Thresholds
- `launchWindowDays`: 56
- `otdFloorPct`: 85.0
- `forecastHorizonWeeks`: 8
- `dailyDigestHourUtc`: 14
- `weeklyRetroHourUtc`: 21
- `supplierScorecardHourUtc`: 13
- `slaBreachWindowHours`: 8
- `snoozeWindowHours`: 4
- `handoffHoursUtc`: 6, 14, 22
