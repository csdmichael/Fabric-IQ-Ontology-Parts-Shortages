"""Quick audit: list each v2 relationship's bindings vs the actual entity property names."""
import json
import glob

print("=== ENTITIES ===")
entities = {}
for p in sorted(glob.glob("fabric/ontology/v2-business/entities/*.json")):
    d = json.load(open(p, encoding="utf-8-sig"))
    props = [pr["name"] for pr in d.get("properties", [])]
    entities[d["name"]] = props
    print(f"{d['name']:25s} id={d.get('idProperties')}  props={props}")

print()
print("=== RELATIONSHIPS ===")
errors = []
for p in sorted(glob.glob("fabric/ontology/v2-business/relationships/*.json")):
    d = json.load(open(p, encoding="utf-8-sig"))
    src = d["source"]["entity"]
    tgt = d["target"]["entity"]
    name = d["name"]
    ctx = d.get("contextualization", {})
    table = f"{ctx.get('sourceSchema','?')}.{ctx.get('sourceTableName','?')}"
    print(f"{src} --[{name}]--> {tgt}  on {table}")
    for b in ctx.get("sourceKeyBindings", []):
        tp = b["targetProperty"]
        sc = b["sourceColumn"]
        ok = tp in entities.get(src, [])
        flag = "OK" if ok else "MISSING"
        print(f"   SRC col={sc!r:30s} -> {src}.{tp}  [{flag}]")
        if not ok:
            errors.append((p, "source", src, tp))
    for b in ctx.get("targetKeyBindings", []):
        tp = b["targetProperty"]
        sc = b["sourceColumn"]
        ok = tp in entities.get(tgt, [])
        flag = "OK" if ok else "MISSING"
        print(f"   TGT col={sc!r:30s} -> {tgt}.{tp}  [{flag}]")
        if not ok:
            errors.append((p, "target", tgt, tp))

print()
print(f"=== {len(errors)} BROKEN BINDING(S) ===")
for path, side, ent, prop in errors:
    print(f"  {path}: {side} expects {ent}.{prop}")
