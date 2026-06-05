# Fabric IQ — v2 Business Ontology

> **Branch:** `feature/business-ontology-v2-clearing-events`
> **Lakehouse:** `lh_part_shortages_v2` (schemas-enabled), view schema `bv`
> **Ontology name:** `on_part_shortages_business`
> **Version:** `2.0.0-business`
> **Status:** designed and authored on this branch. Lives **alongside** the deployed v1 ontology (`on_part_shortages`, 24 entities, 1:1 physical bindings) — **v1 is intentionally not modified** so the side-by-side comparison is itself the demonstration that the Fabric IQ ontology layer is *dynamic and adaptable*.

---

## Why v2 exists — customer feedback from the 2026-06-04 demo

After the demo with Matthias Preisser, Krishan Chawla and Kenny Bhatia (LAM Research technical IT), the team raised seven concrete enhancement asks. v2 was authored to address all seven. The traceability table is the canonical record of intent.

| #  | Customer enhancement                                                                                              | v2 design element that addresses it |
|----|-------------------------------------------------------------------------------------------------------------------|--------------------------------------|
| E1 | Address the "accuracy" concern by giving operators **operational visibility** (the data they trust)               | `PartShortage` inlines ML signals (`ml_risk_band`, `ml_recommended_path`, `ml_expected_impact_usd`, `ml_rationale`) so the operator sees the recommendation *and* its provenance on a single card. |
| E2 | Model **clearing events** as a business entity                                                                    | New first-class entity `ClearingEvent` bound to `bv.vw_clearing_event`. Carries timeline (`shortage_logged_at` → `cleared_at`), `days_to_clear`, `severity_at_close`, `business_path`, `owner_role`. |
| E3 | Demonstrate the **ontology is dynamic / adaptable**                                                              | v2 is published **as a second ontology under the same workspace**, not as a replacement. The very ability to author v2 (different entities, different bindings, different cardinalities) on a side branch while v1 keeps serving the existing dashboards *is* the proof. |
| E4 | Entities should **not require 1:1 mapping** with physical tables — composite / virtual views are expected         | Every entity in v2 binds to a `bv.vw_*` view, never to a raw lakehouse table. `Supplier360` blends 4 tables. `PartShortage` blends 5. `MaterialDemandPlan` blends 5. See [`views/`](views/). |
| E5 | Show Copilot **binding the ontology to virtual views / composite models**                                         | All 10 entity `dataBinding` blocks point at `sourceSchema = "bv"` with `sourceKind = "VirtualView"` and explicit `composedFrom` arrays declaring the underlying physical tables. |
| E6 | Use the **Operations Agent on clearing events**                                                                   | `ClearingEvent` is queryable / filterable by `business_path`, `owner_role`, `severity_at_close`, `before_need_date` — exactly the slice-and-dice the ops agent needs for "How is SCSP doing on PATH B clears this week?" |
| E7 | Expand prediction scenarios with clearing events — top recommendation alone is not enough                         | New `ClearingPathOption` entity surfaces **all four candidate paths** per open shortage, each with `rank`, `expected_impact_usd`, `likelihood`, `feasibility_flag`, `rationale`, `owner_role`. The ops agent can now debate trade-offs ("approve PATH A or downgrade to PATH C?") inside one Teams adaptive card. |

---

## What changed: v1 → v2 entity map

| v1 entities                                                                                          | v2 entity                  | What changed                                                                                                       |
|------------------------------------------------------------------------------------------------------|-----------------------------|---------------------------------------------------------------------------------------------------------------------|
| `MaterialPlanning` (marc), `MaterialValuation` (mbew), `DemandForecast` (zmmforecast)                | **`Part`**                  | Three physical-table entities collapsed into one business view of a part-plant.                                    |
| `Supplier` (mdm.supplier)                                                                            | **`Supplier360`**           | Master + live shortage exposure + quality + ML health → one row, with a derived `risk_tier`.                       |
| `ShortageEvent` + `PredictedShortageRisk` + `PredictedShortageInsight` + `PredictedActionRecommendation` | **`PartShortage`**       | Four v1 entities merged. ML signals (`ml_risk_band`, `ml_recommended_path`, …) live on the operational entity itself. |
| `SupplierActionCode` (zsupp_code_mstr)                                                               | **`ClearingPathCatalog`**   | Promoted from a code lookup to a business reference entity with `business_path`, `owner_role`, `typical_lead_time_days`. |
| *(none — was a column on `ShortageEvent`)*                                                           | **`ClearingEvent`** *(new)* | First-class entity for the disposition event. Enables clearing analytics.                                          |
| *(none — `PredictedActionRecommendation` only exposed the top recommendation)*                       | **`ClearingPathOption`** *(new)* | Ranks all four candidate clearing paths per open shortage.                                                    |
| `SalesOrderItem` + `MachineConfigHeader` + `MachineConfigItem` + `MachineConfigDetail` + `Product`   | **`MachineBuild`**          | Five-entity chain collapsed; rolled-up `open_shortage_count`, `critical_shortage_count`, `total_at_risk_usd`.      |
| `MrpHeader` + `MrpElement` + `Reservation` + `DemandForecast` + `PredictedDemandForecast`             | **`MaterialDemandPlan`**    | Five-entity chain collapsed into the supply/demand picture per part-plant with baseline + ML forecast bands.       |
| `PurchaseOrderHeader` + `PurchaseOrderLine`                                                          | **`PurchaseCommitment`**    | Two physical-table entities collapsed into one row per PO line.                                                    |
| `NonConformanceRecord` + `ProblemReport` + `PartProblemReportLink`                                   | **`QualitySignal`**         | Three-entity chain rolled up to one row per material with `severity_rating`.                                       |

**Cardinality summary**: v1 = 24 entities, ~30 relationships. v2 = **10 entities, 14 relationships**.

---

## Repository layout

```
fabric/ontology/v2-business/
├── ontology.json                          # v2 metadata + design principles
├── entities/
│   ├── Part.json
│   ├── Supplier360.json
│   ├── PartShortage.json
│   ├── ClearingEvent.json                 ← customer ask E2
│   ├── ClearingPathCatalog.json
│   ├── ClearingPathOption.json            ← customer ask E7
│   ├── MachineBuild.json
│   ├── MaterialDemandPlan.json
│   ├── PurchaseCommitment.json
│   └── QualitySignal.json
├── relationships/                         # 14 relationship JSONs
│   ├── PartShortage_affectsPart.json
│   ├── PartShortage_sourcedFromSupplier.json
│   ├── PartShortage_impactsMachineBuild.json
│   ├── PartShortage_clearedByClearingEvent.json
│   ├── PartShortage_hasClearingOption.json
│   ├── ClearingEvent_usedClearingPath.json
│   ├── ClearingEvent_byClearedSupplier.json
│   ├── ClearingEvent_clearedPart.json
│   ├── ClearingPathOption_proposesClearingPath.json
│   ├── Part_hasDemandPlan.json
│   ├── Part_hasQualitySignal.json
│   ├── PurchaseCommitment_suppliedBy.json
│   ├── PurchaseCommitment_forPart.json
│   └── MachineBuild_consumesPart.json
├── views/                                 # SQL DDL for the bv.vw_* virtual views
│   ├── _create_all_views.sql              # ordered wrapper
│   ├── vw_part.sql
│   ├── vw_supplier_360.sql
│   ├── vw_part_shortage_360.sql
│   ├── vw_clearing_event.sql
│   ├── vw_clearing_path_catalog.sql
│   ├── vw_clearing_path_option.sql
│   ├── vw_machine_build.sql
│   ├── vw_material_demand_plan.sql
│   ├── vw_purchase_commitment.sql
│   └── vw_quality_signal.sql
└── fabric_iq_ontology_v2_business.ttl     # TTL companion to the JSON tree
```

---

## Deployment outline (NOT EXECUTED ON THIS BRANCH)

This branch is **author-only**. No deployment has been triggered. When the demo is ready, the steps are:

1. **Materialise the views** against the SQL analytics endpoint for `lh_part_shortages_v2`:
   ```
   sqlcmd -S <endpoint> -d lh_part_shortages_v2 -i fabric/ontology/v2-business/views/_create_all_views.sql
   ```
   (Or run each `vw_*.sql` in order from the Fabric SQL editor.)
2. **Regenerate the consolidated artifact** by running the existing scaffold (`scripts/build_ontology_artifacts.py`) pointed at `fabric/ontology/v2-business/`.
3. **Deploy as a NEW ontology** named `on_part_shortages_business` in the existing workspace via `scripts/deploy_fabric_ontology.py` (do NOT overwrite `on_part_shortages`).
4. **Point a separate Operations Agent instance** at the v2 ontology to host the side-by-side demo without disturbing v1.

> Until step 3 is executed, the v1 ontology continues to back the deployed dashboards and the existing Operations Agent unchanged.

---

## Operations Agent re-targeting

When a v2-bound Operations Agent is wired up:

* **Open-shortage triage card** → read `PartShortage` (already carries the inline ML recommendation + rationale).
* **"Show me all options" button** → expand `PartShortage_hasClearingOption` to render the ranked 4-path `ClearingPathOption` list.
* **Clearing-throughput weekly digest** → group `ClearingEvent` by `owner_role` + `business_path` + week-of-`cleared_at`.
* **Supplier escalation drill-down** → read `Supplier360.risk_tier` + traverse `PartShortage_sourcedFromSupplier`.
* **Machine-at-risk dashboard** → read `MachineBuild.total_at_risk_usd` + `critical_shortage_count`.

---

## Design principles (also captured in `ontology.json`)

1. Business language only — never SAP module names or table acronyms.
2. Every entity binds to a virtual view, never a raw physical table.
3. Operational entities carry their ML signals inline.
4. `ClearingEvent` is first-class.
5. `ClearingPathOption` surfaces *all four* candidate paths per shortage.
6. `ClearingPathCatalog` replaces the raw `SupplierActionCode` lookup with business-path classification.

---

## Limitations / open items

* View DDL references columns that exist in the **v2 lakehouse schema** (e.g. `mbew.bklas`, `mbew.stprs`, `mbew.waers`, `ml.pred_*`). The v1 lakehouse (`lh_part_shortages`) does not have these columns — that is expected and is part of why this work is bound to `lh_part_shortages_v2`.
* The path-classification table inside `vw_clearing_path_catalog` is currently a hard-coded `VALUES` CTE with eight illustrative codes. A future iteration should move this to a curated `mdm.clearing_path_classification` table so SBM/SCSP/MFG/PMO ownership can be governed by the data team without a code change.
* No data has yet been written through the views in this lakehouse — once `lh_part_shortages_v2` is populated, a separate validation pass should run row-count and null-rate checks against each `bv.vw_*` view before publishing the ontology.
