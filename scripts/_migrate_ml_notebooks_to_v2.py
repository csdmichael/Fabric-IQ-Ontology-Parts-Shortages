"""Migrate ml_design_pipeline + ml_prediction_pipeline notebooks from v1
column names to v2 (schema-enabled lakehouse) column names.

What this patches:
  - PO join from `s.matnr == po.matnr` -> `(s.ebeln,s.ebelp) == (po.po_number,po.po_line)`
  - PO aggregation keyed on (po_number, po_line); date col `po_final_create_date`
  - NCI join key `part_number` (renamed to matnr at agg time)
  - Supplier join on `supplier_code`, drop `land1`, use `commodity_head_text`
  - MARC: drop missing `mtart`/`beskz`, expose v2 `eisbe`/`minbe`/`mabst`
  - MBEW: drop `salk3`, keep `lbkum`
  - Categoricals: use `s.ekgrp` + `s.eknam` + `sup.commodity_head_text` + `werks`
  - NUMERIC_FEATS list: drop `stock_value`; add `safety_stock`/`reorder_point`/`max_stock`
  - Synthetic fill_rows: 14 numeric zeros instead of 12 (action_recommender notebook)

Targets:
  fabric/notebooks/ml_design_pipeline.fabric.py
  fabric/notebooks/ml_design_pipeline.ipynb
  fabric/notebooks/ml_prediction_pipeline.fabric.py
  fabric/notebooks/ml_prediction_pipeline.ipynb

The .ipynb files are what scripts/publish_fabric_notebooks.py reads; the
.fabric.py mirrors are kept in sync for git diffability.

Idempotent: patches that have already been applied are skipped (with a
clear log line) instead of erroring.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NB_DIR = ROOT / "fabric" / "notebooks"

TARGETS = [
    NB_DIR / "ml_design_pipeline.fabric.py",
    NB_DIR / "ml_design_pipeline.ipynb",
    NB_DIR / "ml_prediction_pipeline.fabric.py",
    NB_DIR / "ml_prediction_pipeline.ipynb",
]


@dataclass
class Patch:
    name: str
    old: str
    new: str
    # If True, the patch must apply at least once to be considered successful
    # (otherwise the script reports a hard failure). If False, the patch is
    # optional (e.g. fill_rows only exists in the design notebook).
    required: bool = True


# Patch 1: PO + NCI aggregation block (design + prediction both have this exact text).
PATCH_PO_AGG_DESIGN = Patch(
    name="po_agg+nci_agg (design)",
    old="""    po_agg = (_read_with_date("rpt_purchase_orders")
              .groupBy("matnr")
              .agg(F.count(F.lit(1)).alias("open_po_count"),
                   F.max("create_date").alias("po_latest_create_date"),
                   F.min("create_date").alias("po_earliest_create_date")))
    nci_agg = (_read_with_date("rpt_nci_legacy")
               .groupBy("matnr")
               .agg(F.count(F.lit(1)).alias("nci_count")))""",
    new="""    # v2 rpt_purchase_orders has no matnr column - aggregate by the PO
    # key pair (po_number, po_line) and join against the shortage's
    # (ebeln, ebelp) downstream. The date column was renamed to
    # po_final_create_date in v2 as well.
    po_agg = (_read_with_date("rpt_purchase_orders")
              .groupBy("po_number", "po_line")
              .agg(F.count(F.lit(1)).alias("open_po_count"),
                   F.max("po_final_create_date").alias("po_latest_create_date"),
                   F.min("po_final_create_date").alias("po_earliest_create_date")))
    # v2 rpt_nci_legacy renamed `matnr` -> `part_number`. Rename back at
    # aggregation time so the downstream join key matches the shortage row.
    nci_agg = (_read_with_date("rpt_nci_legacy")
               .groupBy(F.col("part_number").alias("matnr"))
               .agg(F.count(F.lit(1)).alias("nci_count")))""",
    required=True,
)

# Same pattern in prediction notebook (different indentation - 4 spaces vs 8).
PATCH_PO_AGG_PREDICT = Patch(
    name="po_agg+nci_agg (predict)",
    old="""po_agg = (_read_with_date("rpt_purchase_orders").groupBy("matnr").agg(
    F.count(F.lit(1)).alias("open_po_count"),
    F.max("create_date").alias("po_latest_create_date"),
    F.min("create_date").alias("po_earliest_create_date")))
nci_agg = (_read_with_date("rpt_nci_legacy").groupBy("matnr")
            .agg(F.count(F.lit(1)).alias("nci_count")))""",
    new="""# v2 rpt_purchase_orders has no matnr - aggregate by (po_number, po_line)
# so the join on the shortage's (ebeln, ebelp) keys works. Date column was
# renamed to po_final_create_date in v2.
po_agg = (_read_with_date("rpt_purchase_orders").groupBy("po_number", "po_line").agg(
    F.count(F.lit(1)).alias("open_po_count"),
    F.max("po_final_create_date").alias("po_latest_create_date"),
    F.min("po_final_create_date").alias("po_earliest_create_date")))
# v2 rpt_nci_legacy renamed `matnr` -> `part_number`; rename back at agg
# time so the downstream join key matches.
nci_agg = (_read_with_date("rpt_nci_legacy").groupBy(F.col("part_number").alias("matnr"))
            .agg(F.count(F.lit(1)).alias("nci_count")))""",
    required=True,
)

# Patch 2: NUMERIC_FEATS + CATEGORICAL_FEATS (both notebooks have identical block).
PATCH_FEATS = Patch(
    name="NUMERIC_FEATS+CATEGORICAL_FEATS",
    old="""NUMERIC_FEATS = [
    "shrt_qty", "gap_qty", "demand_qty", "supply_qty", "lead_time_days",
    "stock_qty", "stock_value", "forecast_cons", "open_po_count", "nci_count",
    "eindt_days", "po_avg_age_days",
]
CATEGORICAL_FEATS = ["material_type", "procurement_type", "supplier_country", "werks"]""",
    new="""# v2 lakehouse drops mbew.salk3 (stock_value) and marc.mtart/beskz
# (material/procurement type). We replace them with marc.eisbe/minbe/mabst
# (safety stock / reorder point / max stock - real v2 columns) and pull
# categoricals from the shortage row itself (ekgrp, eknam) + the supplier
# dim's commodity head text.
NUMERIC_FEATS = [
    "shrt_qty", "gap_qty", "demand_qty", "supply_qty", "lead_time_days",
    "stock_qty", "forecast_cons", "safety_stock", "reorder_point", "max_stock",
    "open_po_count", "nci_count", "eindt_days", "po_avg_age_days",
]
CATEGORICAL_FEATS = ["buyer_group", "buyer_group_name", "supplier_commodity", "werks"]""",
    required=True,
)

# Patch 3: build_feature_frame joins (both notebooks have identical text).
PATCH_JOINS = Patch(
    name="build_feature_frame joins",
    old="""    df = df.join(supplier_b.alias("sup"), F.col("s.lifnr") == F.col("sup.lifnr"), "left")
    df = df.join(marc.alias("ma"),
                 (F.col("s.matnr") == F.col("ma.matnr")) & (F.col("s.werks") == F.col("ma.werks")),
                 "left")
    df = df.join(mbew_b.alias("mb"),
                 (F.col("s.matnr") == F.col("mb.matnr")) & (F.col("s.werks") == F.col("mb.bwkey")),
                 "left")
    df = df.join(zmm_b.alias("zf"),
                 (F.col("s.matnr") == F.col("zf.matnr")) & (F.col("s.werks") == F.col("zf.werks")),
                 "left")
    df = df.join(po_b.alias("po"), F.col("s.matnr") == F.col("po.matnr"), "left")
    df = df.join(nci_b.alias("nci"), F.col("s.matnr") == F.col("nci.matnr"), "left")""",
    new="""    df = df.join(supplier_b.alias("sup"),
                 F.col("s.lifnr") == F.col("sup.supplier_code"), "left")
    df = df.join(marc.alias("ma"),
                 (F.col("s.matnr") == F.col("ma.matnr")) & (F.col("s.werks") == F.col("ma.werks")),
                 "left")
    df = df.join(mbew_b.alias("mb"),
                 (F.col("s.matnr") == F.col("mb.matnr")) & (F.col("s.werks") == F.col("mb.bwkey")),
                 "left")
    df = df.join(zmm_b.alias("zf"),
                 (F.col("s.matnr") == F.col("zf.matnr")) & (F.col("s.werks") == F.col("zf.werks")),
                 "left")
    # v2 rpt_purchase_orders has no matnr - join on the PO key pair
    # (ebeln=po_number, ebelp=po_line) the shortage carries.
    df = df.join(po_b.alias("po"),
                 (F.col("s.ebeln") == F.col("po.po_number")) &
                 (F.col("s.ebelp") == F.col("po.po_line")),
                 "left")
    # nci_agg already renamed part_number -> matnr so the join key matches.
    df = df.join(nci_b.alias("nci"), F.col("s.matnr") == F.col("nci.matnr"), "left")""",
    required=True,
)

# Patch 4: build_feature_frame select block (replace the 4 dropped columns +
# add the 4 new ones). Targeting only the contiguous block that changed so
# the rest of the select keeps its formatting.
PATCH_SELECT = Patch(
    name="build_feature_frame select",
    old="""        F.coalesce(F.col("s.plifz").cast("double"),     F.lit(0.0)).alias("lead_time_days"),
        F.coalesce(F.col("ma.mtart"), F.lit("UNK")).alias("material_type"),
        F.coalesce(F.col("ma.beskz"), F.lit("UNK")).alias("procurement_type"),
        F.coalesce(F.col("mb.lbkum").cast("double"), F.lit(0.0)).alias("stock_qty"),
        F.coalesce(F.col("mb.salk3").cast("double"), F.lit(0.0)).alias("stock_value"),
        F.coalesce(F.col("zf.cons").cast("double"),  F.lit(0.0)).alias("forecast_cons"),
        F.coalesce(F.col("sup.land1"), F.lit("UNK")).alias("supplier_country"),""",
    new="""        F.coalesce(F.col("s.plifz").cast("double"),     F.lit(0.0)).alias("lead_time_days"),
        F.coalesce(F.col("mb.lbkum").cast("double"), F.lit(0.0)).alias("stock_qty"),
        F.coalesce(F.col("zf.cons").cast("double"),  F.lit(0.0)).alias("forecast_cons"),
        # v2 marc replacements - safety stock / reorder point / max stock
        # are richer signals than the old material_type/procurement_type
        # categoricals and they're true numerics so they go in NUMERIC_FEATS.
        F.coalesce(F.col("ma.eisbe").cast("double"), F.lit(0.0)).alias("safety_stock"),
        F.coalesce(F.col("ma.minbe").cast("double"), F.lit(0.0)).alias("reorder_point"),
        F.coalesce(F.col("ma.mabst").cast("double"), F.lit(0.0)).alias("max_stock"),
        # v2 supplier dim no longer carries land1 country - use the
        # commodity head text (e.g. "Thermal Mgmt", "Sensors") as the
        # supplier-grain categorical instead.
        F.coalesce(F.col("sup.commodity_head_text"), F.lit("UNK")).alias("supplier_commodity"),
        # Buyer group + name come straight from the shortage row in v2,
        # so we no longer need marc.mtart/beskz for the categorical slot.
        F.coalesce(F.col("s.ekgrp"), F.lit("UNK")).alias("buyer_group"),
        F.coalesce(F.col("s.eknam"), F.lit("UNK")).alias("buyer_group_name"),""",
    required=True,
)

# Patch 5: synthetic fill_rows in action_recommender training (design only).
# 12 numeric zeros + 4 cat UNK -> 14 numeric zeros + 4 cat UNK.
PATCH_FILL_ROWS = Patch(
    name="action_recommender fill_rows",
    old="""    fill_rows = [(
        0.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        "UNK", "UNK", "UNK", "UNK",
        lbl,
    ) for lbl in missing]""",
    new="""    # 14 numeric zeros (matches NUMERIC_FEATS length) + 4 categorical UNKs
    # (matches CATEGORICAL_FEATS length) + the label.
    fill_rows = [(
        0.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0,
        "UNK", "UNK", "UNK", "UNK",
        lbl,
    ) for lbl in missing]""",
    required=False,
)


PATCHES_BY_FILE = {
    "ml_design_pipeline":      [PATCH_PO_AGG_DESIGN, PATCH_FEATS, PATCH_JOINS, PATCH_SELECT, PATCH_FILL_ROWS],
    "ml_prediction_pipeline":  [PATCH_PO_AGG_PREDICT, PATCH_FEATS, PATCH_JOINS, PATCH_SELECT],
}


def _apply_to_text(text: str, patches: list[Patch], *, label: str) -> tuple[str, list[str], list[str]]:
    applied: list[str] = []
    skipped: list[str] = []
    for p in patches:
        if p.old in text:
            text = text.replace(p.old, p.new)
            applied.append(p.name)
            print(f"  [{label}] applied: {p.name}")
        elif p.new in text:
            skipped.append(p.name)
            print(f"  [{label}] already applied: {p.name}")
        else:
            if p.required:
                print(f"  [{label}] MISSING: {p.name}")
                return text, applied, skipped + [f"MISSING:{p.name}"]
            print(f"  [{label}] skipped optional: {p.name}")
            skipped.append(p.name)
    return text, applied, skipped


def patch_fabric_py(path: Path, patches: list[Patch]) -> bool:
    print(f"\n[fabric_py] {path.name}")
    text = path.read_text(encoding="utf-8")
    new_text, applied, skipped = _apply_to_text(text, patches, label=path.name)
    if any(s.startswith("MISSING:") for s in skipped):
        return False
    if new_text != text:
        path.write_text(new_text, encoding="utf-8")
        print(f"  [fabric_py] wrote {len(applied)} patches -> {path}")
    else:
        print(f"  [fabric_py] no change (all patches already applied)")
    return True


def patch_ipynb(path: Path, patches: list[Patch]) -> bool:
    """Walk every code cell, apply patches to source. Handles both
    string-form and list[str]-form sources."""
    print(f"\n[ipynb] {path.name}")
    nb = json.loads(path.read_text(encoding="utf-8"))
    overall_applied: list[str] = []
    overall_missing: list[str] = []
    for cell in nb.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        src = cell.get("source", "")
        as_list = isinstance(src, list)
        joined = "".join(src) if as_list else str(src)
        # Apply patches one at a time - any patch that's present gets applied;
        # patches not relevant to this cell are silently skipped here.
        for p in patches:
            if p.old in joined:
                joined = joined.replace(p.old, p.new)
                overall_applied.append(p.name)
                print(f"  [ipynb cell] applied: {p.name}")
        if as_list:
            # Re-split on line boundaries, keeping \n on each line (Jupyter convention).
            lines = joined.splitlines(keepends=True)
            cell["source"] = lines
        else:
            cell["source"] = joined
    # Detect any required patch that never landed in any cell.
    for p in patches:
        if p.required and p.name not in overall_applied:
            # Maybe already applied - check by searching new pattern across all cells.
            found = False
            for cell in nb.get("cells", []):
                if cell.get("cell_type") != "code":
                    continue
                joined = "".join(cell["source"]) if isinstance(cell["source"], list) else cell["source"]
                if p.new in joined:
                    found = True
                    break
            if not found:
                overall_missing.append(p.name)
                print(f"  [ipynb] MISSING: {p.name}")
    if overall_missing:
        return False
    path.write_text(json.dumps(nb, indent=1) + "\n", encoding="utf-8")
    print(f"  [ipynb] wrote -> {path}")
    return True


def main() -> int:
    ok = True
    for path in TARGETS:
        stem = path.name
        for key, patches in PATCHES_BY_FILE.items():
            if stem.startswith(key):
                if path.suffix == ".py":
                    ok &= patch_fabric_py(path, patches)
                elif path.suffix == ".ipynb":
                    ok &= patch_ipynb(path, patches)
                break
    print()
    print("=" * 70)
    print("RESULT:", "ALL PATCHES APPLIED" if ok else "ONE OR MORE PATCHES FAILED")
    print("=" * 70)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
