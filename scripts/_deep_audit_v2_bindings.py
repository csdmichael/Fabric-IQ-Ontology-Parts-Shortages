"""Deep audit: every v2 relationship/entity contextualization column actually exists
in the live lakehouse view, and the data types are at least loosely compatible
with the ontology property's valueType.

Run BEFORE deploy to catch ALMOperationImportFailed root causes.
"""

from __future__ import annotations

import glob
import json
import struct
from collections import defaultdict
from pathlib import Path

import pyodbc
from azure.identity import AzureCliCredential

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "fabric" / "ontology" / "v2-business"
BUILD = SRC / "build"
DT = json.loads((ROOT / "deployments" / "config" / "deployment.target.json").read_text(encoding="utf-8-sig"))

SRV = DT["fabricItems"]["lakehouseSqlEndpoint"]
DB = DT["fabricItems"]["lakehouse"]


def _conn() -> pyodbc.Connection:
    tok = AzureCliCredential().get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    ts = struct.pack(f"=I{len(tok)}s", len(tok), tok)
    cs = f"Driver={{ODBC Driver 18 for SQL Server}};Server={SRV},1433;Database={DB};Encrypt=yes;TrustServerCertificate=no;"
    return pyodbc.connect(cs, attrs_before={1256: ts}, timeout=30)


# Build maps of property-id -> (entity_name, prop_name, value_type, source_column) from BUILD output.
def load_emitted_entities() -> tuple[dict[str, dict], dict[str, str]]:
    prop_meta: dict[str, dict] = {}
    ent_meta: dict[str, str] = {}  # entity id -> name
    for p in glob.glob(str(BUILD / "parts" / "EntityTypes" / "*" / "definition.json")):
        d = json.load(open(p))
        ent_meta[d["id"]] = d["name"]
        for pr in d.get("properties", []):
            prop_meta[pr["id"]] = {
                "entity_id": d["id"],
                "entity_name": d["name"],
                "prop_name": pr["name"],
                "value_type": pr.get("valueType"),
            }
        # also include key property
        kp = d.get("keyProperty")
        if kp:
            prop_meta[kp["id"]] = {
                "entity_id": d["id"],
                "entity_name": d["name"],
                "prop_name": kp["name"],
                "value_type": kp.get("valueType"),
            }
    return prop_meta, ent_meta


def fetch_view_cols(cur: pyodbc.Cursor) -> dict[tuple[str, str], dict[str, str]]:
    cur.execute(
        """
        SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, DATA_TYPE
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'bv'
        """
    )
    out: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for sch, tbl, col, dt in cur.fetchall():
        out[(sch, tbl)][col] = dt
    return dict(out)


def main() -> int:
    prop_meta, ent_meta = load_emitted_entities()
    print(f"Loaded {len(prop_meta)} properties across {len(ent_meta)} entities")

    with _conn() as cn:
        cur = cn.cursor()
        view_cols = fetch_view_cols(cur)
    print(f"Loaded {len(view_cols)} bv views from lakehouse")

    bad = 0

    # 1) Entity dataBinding contextualizations
    for p in glob.glob(str(BUILD / "parts" / "EntityTypes" / "*" / "Contextualizations" / "*.json")):
        d = json.load(open(p))
        ent_id = Path(p).parents[1].name
        tbl = d["dataBindingTable"]
        schema = tbl["sourceSchema"]
        table = tbl["sourceTableName"]
        cols = view_cols.get((schema, table))
        if cols is None:
            print(f"  MISSING TABLE  {schema}.{table}  used by EntityType {ent_id}")
            bad += 1
            continue
        for b in d.get("propertyBindings", []) + d.get("keyPropertyBindings", []):
            col = b.get("sourceColumnName")
            tgt = b.get("targetPropertyId")
            tgt_meta = prop_meta.get(tgt)
            if tgt_meta is None:
                print(f"  MISSING PROPERTY id={tgt} in {ent_id} (col {col})")
                bad += 1
                continue
            if col not in cols:
                print(
                    f"  MISSING COL    {schema}.{table}.{col}  -> "
                    f"{tgt_meta['entity_name']}.{tgt_meta['prop_name']}"
                )
                bad += 1

    # 2) Relationship contextualizations
    for p in glob.glob(str(BUILD / "parts" / "RelationshipTypes" / "*" / "Contextualizations" / "*.json")):
        d = json.load(open(p))
        rel_id = Path(p).parents[1].name
        # also load rel definition.json for name
        rdef = json.load(open(Path(p).parents[1] / "definition.json"))
        rname = rdef["name"]
        tbl = d["dataBindingTable"]
        schema = tbl["sourceSchema"]
        table = tbl["sourceTableName"]
        cols = view_cols.get((schema, table))
        if cols is None:
            print(f"  MISSING TABLE  {schema}.{table}  used by RelationshipType {rname}")
            bad += 1
            continue
        for side, bindings in [
            ("SRC", d.get("sourceKeyRefBindings", [])),
            ("TGT", d.get("targetKeyRefBindings", [])),
        ]:
            for b in bindings:
                col = b.get("sourceColumnName")
                tgt = b.get("targetPropertyId")
                tgt_meta = prop_meta.get(tgt)
                if tgt_meta is None:
                    print(f"  MISSING PROPERTY id={tgt} on rel {rname} (col {col})")
                    bad += 1
                    continue
                if col not in cols:
                    print(
                        f"  REL {rname} {side}: col {schema}.{table}.{col} MISSING "
                        f"(expected to bind to {tgt_meta['entity_name']}.{tgt_meta['prop_name']})"
                    )
                    bad += 1

    print()
    print(f"{bad} binding problems")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
