# Semantic Model

## Purpose
The semantic model standardises shortage analytics for Power BI, Foundry agent retrieval, and governance metrics. It is bound 1:1 to the 20 customer-provided OneLake tables loaded into `lh_part_shortages_v2`; every table, relationship, and measure must trace back to a real column in those tables.

## Logical Model
The semantic model mirrors the `on_part_shortages` business ontology â€” see [docs/architecture/fabric-ontology.md](fabric-ontology.md) and [docs/architecture/erd-diagram.md](erd-diagram.md) for the full graph.

```mermaid
flowchart LR
  ZSP[zspm_shortages]
  MARC[marc]
  SUP[supplier]
  EKKO[ekko]
  VBAP[vbap]
  MCH[zpp_lpr_mch_head]
  ZSC[zsupp_code_mstr]
  MDKP[mdkp]
  MDTB[mdtb]
  RESB[resb]
  ZMM[zmmforecast]
  MBEW[mbew]
  RPO[rpt_purchase_orders]
  NCI[rpt_nci_legacy]
  PR[zt_iplm_problem_report]
  PPR[zt_iplm_part_pr]

  ZSP --> MARC
  ZSP --> SUP
  ZSP --> EKKO
  ZSP --> VBAP
  ZSP --> MCH
  ZSP --> ZSC
  MARC --> MBEW
  MARC --> ZMM
  MDTB --> MDKP
  MDKP --> MARC
  RESB --> MARC
  RPO --> EKKO
  NCI --> MARC
  PPR --> MARC
  PPR --> PR
```

## Core Facts and Dimensions
- **Primary fact:** `zspm_shortages` â€” shortage events with severity (`ztype`), supply gap (`gap`), and supply-path / disposition codes (`zsupway`, `zdone_cd`).
- **Procurement dimensions:** `ekko`, `rpt_purchase_orders`, `supplier`, `zsupp_code_mstr`.
- **Material dimensions:** `marc`, `mbew`, `zmmforecast`.
- **Planning facts:** `mdkp`, `mdtb`, `resb`.
- **Sales / configuration:** `vbap`, `zpp_lpr_mch_head`, `zpp_lpr_mch_item`, `zpp_lpr_mch_detl`, `zpp_lpr_product`, `zpp_lpr_pom`.
- **Quality:** `rpt_nci_legacy`, `zt_iplm_problem_report`, `zt_iplm_part_pr`.

## KPI Measures
- `Total Shortages` â€” `COUNTROWS(zspm_shortages)`
- `Critical Shortages` â€” shortages where `ztype IN { "BLACK", "BRICKRED" }`
- `Average Supply Gap` â€” `AVERAGE(zspm_shortages[gap])`
- `Open Quantity` â€” `SUM(rpt_purchase_orders[open_qty])`
- `Open Non-Conformances` â€” count of `rpt_nci_legacy` where `is_closed = FALSE()`
- `Forecast Consumption` â€” `SUM(zmmforecast[cons])`

## Artifact
- [fabric/semantic-model/fabric_iq_semantic_model.json](../../fabric/semantic-model/fabric_iq_semantic_model.json)
- Rebuild: `python scripts/build_ontology_artifacts.py` regenerates the JSON in lockstep with the ontology and UI catalog.
