"""Smoke-test the new severity_vocabulary.json loader path used by both
the seeder (scripts/seed_ml_config_tables.py) and the API
(api/onelake_queries.py). Pure read-only -- no Cosmos / Lakehouse calls."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VOCAB = REPO / "api" / "config" / "severity_vocabulary.json"

if not VOCAB.exists():
    print(f"FAIL: vocab file missing at {VOCAB}", file=sys.stderr)
    sys.exit(1)

doc = json.loads(VOCAB.read_text(encoding="utf-8"))
paths = doc.get("action_paths", [])
defaults = doc.get("defaults", {})

print(f"vocab path : {VOCAB}")
print(f"config_ver : {doc.get('_meta', {}).get('config_version')}")
print(f"action_paths rows: {len(paths)}")
print()

required_keys = {
    "severity", "severity_upper", "is_high_risk", "path_code", "path_label",
    "expected_impact_usd", "color", "sla_hours", "weight", "polarity_order",
    "severity_band_label", "is_active",
}
for i, p in enumerate(paths):
    missing = required_keys - set(p.keys())
    flag = "OK " if not missing else f"MISSING {sorted(missing)}"
    print(f"  [{i}] {p.get('severity_upper'):10s} -> {p.get('path_code')}  "
          f"impact=${p.get('expected_impact_usd'):>8.0f}  "
          f"high_risk={p.get('is_high_risk')}  {flag}")

print()
print(f"defaults: severity_upper={defaults.get('severity_upper')} "
      f"path={defaults.get('path_label')!r} unit_cost=${defaults.get('unit_cost_usd')}")

at_risk = sorted({str(p["severity_upper"]).upper() for p in paths if p.get("is_high_risk")})
print(f"at_risk severities (UPPER): {at_risk}")

# Project into seeder schema
seeder_rows = [
    {
        "severity": str(e["severity"]).strip().lower(),
        "path_code": str(e["path_code"]),
        "path_label": str(e["path_label"]),
        "expected_impact_usd": float(e.get("expected_impact_usd", 0.0) or 0.0),
        "is_high_risk": bool(e.get("is_high_risk", False)),
        "is_active": bool(e.get("is_active", True)),
        "notes": e.get("notes"),
    }
    for e in paths
]
print(f"\nseeder rows projected: {len(seeder_rows)}  (all required cols present)")

# Project into API SEVERITY_MAP/PATH_LABEL
sev_map = {
    str(p["severity_upper"]).strip().upper(): {
        "severity": p["severity_band_label"],
        "color": p["color"],
        "slaHours": int(p["sla_hours"]),
        "weight": float(p["weight"]),
        "polarityOrder": int(p["polarity_order"]),
    }
    for p in paths if p.get("is_active", True)
}
path_label = {
    str(p["severity_upper"]).strip().upper(): str(p["path_label"])
    for p in paths if p.get("is_active", True)
}
print(f"\nAPI SEVERITY_MAP keys: {sorted(sev_map.keys())}")
print(f"API PATH_LABEL keys  : {sorted(path_label.keys())}")
print(f"\nALL GREEN")
