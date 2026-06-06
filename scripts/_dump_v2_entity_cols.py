"""Print each v2 entity's bound (schema.view) plus its required sourceColumn list."""
import glob
import json

for p in sorted(glob.glob("fabric/ontology/v2-business/entities/*.json")):
    d = json.load(open(p))
    db = d.get("dataBinding", {})
    cols = sorted({pr.get("sourceColumn") for pr in d.get("properties", []) if pr.get("sourceColumn")})
    print(f'{d["name"]} -> {db.get("sourceSchema")}.{db.get("sourceTableName")}')
    print("  cols:", ", ".join(cols))
    print()
