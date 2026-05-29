"""Verify the regenerated standalone notebooks no longer contain the
gzip+base64 blob and that the helper-module source is now plainly readable."""
from __future__ import annotations

import json
import pathlib
import re

NOTEBOOKS = [
    "fabric/notebooks/01_forecasting_pipeline.ipynb",
    "fabric/notebooks/02_risk_classification_pipeline.ipynb",
    "fabric/notebooks/03_action_recommender_pipeline.ipynb",
]

MARKERS = {
    "onelake_sql.py":      "def get_client(",
    "cosmos_writes.py":    "def upsert_table(",
    "lakehouse_writes.py": "def lakehouse_available(",
    "ml_config.py":        "def load_ml_config(",
    "ml_pipeline.py":      "INPUT_TABLE_SCHEMAS: dict[str, str]",
}

ok = True
for path in NOTEBOOKS:
    p = pathlib.Path(path)
    nb = json.loads(p.read_text(encoding="utf-8"))
    cells = nb["cells"]
    full = "\n".join("".join(c["source"]) for c in cells)

    has_blob = "_NOTEBOOK_BUNDLE_GZ_B64" in full
    has_gzip = "gzip.decompress" in full
    has_b64 = "base64.b64decode" in full
    missing = [m for m, snip in MARKERS.items() if snip not in full]
    schema_hits = len(re.findall(
        r'"[a-z_0-9]+":\s*"(?:ecc|eng|mdm|quality|scm)"', full))

    print(path)
    print(f"  cells={len(cells)}  size={p.stat().st_size // 1024} KB")
    print(f"  has blob (_NOTEBOOK_BUNDLE_GZ_B64) = {has_blob}")
    print(f"  has gzip.decompress                = {has_gzip}")
    print(f"  has base64.b64decode               = {has_b64}")
    print(f"  ontology schema entries visible    = {schema_hits}")
    if missing:
        print(f"  MISSING source markers: {missing}")
        ok = False
    else:
        print("  all 5 helper source markers present (readable)")
    if has_blob or has_gzip or has_b64:
        ok = False

print()
print("OVERALL:", "PASS" if ok else "FAIL")
raise SystemExit(0 if ok else 1)
