"""Cross-check every v2 relationship's source/target entityTypeId is present in EntityTypes/."""
import json
import glob

ent_ids = set()
ent_id_to_name = {}
for p in glob.glob("fabric/ontology/v2-business/build/parts/EntityTypes/*/definition.json"):
    d = json.load(open(p))
    ent_ids.add(d["id"])
    ent_id_to_name[d["id"]] = d["name"]

print(f"Entity IDs: {len(ent_ids)}")
print()
problems = 0
for p in glob.glob("fabric/ontology/v2-business/build/parts/RelationshipTypes/*/definition.json"):
    d = json.load(open(p))
    s = d["source"]["entityTypeId"]
    t = d["target"]["entityTypeId"]
    s_ok = s in ent_ids
    t_ok = t in ent_ids
    if not s_ok or not t_ok:
        problems += 1
        msg = f'BAD rel {d["name"]}: src={s} ({"OK" if s_ok else "MISSING"}) -> tgt={t} ({"OK" if t_ok else "MISSING"})'
        print(msg)
    else:
        print(f'OK  {d["name"]:30s}: {ent_id_to_name[s]} -> {ent_id_to_name[t]}')
print()
print(f"{problems} broken refs")

# also check Contextualization referenced columns are valid
print()
print("=== CTX ===")
for p in glob.glob("fabric/ontology/v2-business/build/parts/RelationshipTypes/*/Contextualizations/*.json"):
    d = json.load(open(p))
    tbl = d["dataBindingTable"]
    print(f'CTX {p}: table={tbl["sourceSchema"]}.{tbl["sourceTableName"]}')
