"""One-shot normaliser: convert v2-business relationship JSONs to the shape the
deploy_fabric_ontology.py builder expects.

Changes per file:
  * source.entityType  -> source.entity   (and same for target)
  * name "Entity_verb" -> name "verb"     (filename keeps composite form)
  * also fixes any garbled em-dash glyphs in description strings.

Idempotent: re-running on an already-normalised file is a no-op.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REL_DIR = Path(__file__).resolve().parent / "relationships"

GARBLED_EMDASH = "\u00e2\u20ac\u201c"  # 'â€"' UTF-8 for em-dash mis-decoded as CP1252

changed = 0
for path in sorted(REL_DIR.glob("*.json")):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    dirty = False

    # source/target shape
    for end in ("source", "target"):
        node = data.get(end, {})
        if "entityType" in node and "entity" not in node:
            node["entity"] = node.pop("entityType")
            dirty = True

    # short verb in name
    full_name = data.get("name", "")
    if "_" in full_name:
        verb = full_name.split("_", 1)[1]
        if data["name"] != verb:
            data["name"] = verb
            dirty = True

    # garbled em-dash
    desc = data.get("description", "")
    if GARBLED_EMDASH in desc:
        data["description"] = desc.replace(GARBLED_EMDASH, "\u2014")
        dirty = True

    if dirty:
        path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        changed += 1
        print(f"FIXED {path.name}: name={data['name']!r}, src={data['source']!r}, tgt={data['target']!r}")
    else:
        print(f"  ok  {path.name}")

print(f"\n{changed} file(s) updated.")
sys.exit(0)
