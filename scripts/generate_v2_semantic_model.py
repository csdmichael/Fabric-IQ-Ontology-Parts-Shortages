"""Generate a Direct Lake TMSL ``model.bim`` for the v2 business ontology.

The v2 ontology under ``fabric/ontology/v2-business`` is bound to virtual SQL
views (``bv.vw_*``) over the ``lh_part_shortages_v2`` Lakehouse. This script
reads the v2 entity + relationship JSONs and emits a Power BI/Fabric semantic
model definition that mirrors those entities as Direct Lake tables, so:

* the *new* ``OpsAgent_part_shortages_v2`` operations agent can discover entity
  types and properties via a tabular semantic model (the root cause of the
  "could not discover any entity types or properties" error surfaced by the
  Operations Agent runtime),
* Power BI report authors get a ready-to-use, business-shaped model alongside
  the v1 ``sm_part_shortages`` model,
* downstream tools (Copilot Q&A, Translytical, Real-Time Intelligence) have a
  predictable schema for the v2 views.

The companion ``scripts/generate_directlake_model.py`` is unchanged — it is the
generator for the **v1** raw-table semantic model (``sm_part_shortages``). This
script is the v2 equivalent and lives next to it for symmetry.

Usage::

    python scripts/generate_v2_semantic_model.py \
        --output fabric/semantic-model-v2/model.bim \
        --sql-endpoint-server <fabric-sql-fqdn> \
        --lakehouse-name lh_part_shortages_v2 \
        --model-name sm_part_shortages_v2

The ``--sql-endpoint-server`` and ``--lakehouse-name`` default to the values in
``deployments/config/deployment.target.json`` when that file exists, so for the
canonical workspace the script can be invoked with just ``--output``.
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
V2_DIR = REPO_ROOT / "fabric" / "ontology" / "v2-business"
ENTITIES_DIR = V2_DIR / "entities"
RELATIONSHIPS_DIR = V2_DIR / "relationships"
DEFAULT_TARGET = REPO_ROOT / "deployments" / "config" / "deployment.target.json"

# Stable namespace so regenerations produce identical lineage tags.
_LINEAGE_NS = uuid.UUID("5d6a4e2b-3c1f-4d6e-9a2b-7e6d5c4b3a21")


# ---------------------------------------------------------------------------
# Type mapping
# ---------------------------------------------------------------------------

# Map ontology valueType → (TMSL dataType, formatString, summarizeBy default)
_VALUE_TYPE_MAP: dict[str, tuple[str, str | None, str]] = {
    "String":   ("string",   None,                                "none"),
    "Boolean":  ("boolean",  None,                                "none"),
    "BigInt":   ("int64",    "0",                                 "sum"),
    "Int":      ("int64",    "0",                                 "sum"),
    "Integer":  ("int64",    "0",                                 "sum"),
    "Double":   ("double",   "#,0.00",                            "sum"),
    "Decimal":  ("decimal",  "#,0.00",                            "sum"),
    "Float":    ("double",   "#,0.00",                            "sum"),
    "DateTime": ("dateTime", "General Date",                      "none"),
    "Date":     ("dateTime", "Short Date",                        "none"),
    "Guid":     ("string",   None,                                "none"),
}

# Property name suffixes that, when present on an *integer* column, force
# summarizeBy=none because the column is an identifier rather than a measure.
_ID_LIKE_SUFFIXES = ("_id", "_code", "_no", "_number", "_letter")


def _map_valuetype(value_type: str | None) -> tuple[str, str | None, str]:
    if not value_type:
        return ("string", None, "none")
    return _VALUE_TYPE_MAP.get(value_type, ("string", None, "none"))


def _summarize_by(prop: dict[str, Any], id_columns: set[str], dtype: str, default: str) -> str:
    name = prop.get("name", "")
    src_col = prop.get("sourceColumn", name)
    if name in id_columns or src_col in id_columns:
        return "none"
    if dtype in ("int64", "double", "decimal"):
        lower = name.lower()
        if any(lower.endswith(sfx) for sfx in _ID_LIKE_SUFFIXES):
            return "none"
    return default


def _lineage_tag(*parts: str) -> str:
    return str(uuid.uuid5(_LINEAGE_NS, ".".join(parts)))


# ---------------------------------------------------------------------------
# Source loading
# ---------------------------------------------------------------------------

def _load_entities() -> list[dict[str, Any]]:
    files = sorted(ENTITIES_DIR.glob("*.json"))
    if not files:
        raise FileNotFoundError(f"No entity JSONs found under {ENTITIES_DIR}")
    return [json.loads(fp.read_text(encoding="utf-8")) for fp in files]


def _load_relationships() -> list[dict[str, Any]]:
    files = sorted(RELATIONSHIPS_DIR.glob("*.json"))
    return [json.loads(fp.read_text(encoding="utf-8")) for fp in files]


# ---------------------------------------------------------------------------
# TMSL builders
# ---------------------------------------------------------------------------

def _pick_single_key(entity: dict[str, Any], id_props: set[str]) -> str | None:
    """Pick the single column that will carry ``isKey=True`` in the TMSL model.

    Direct Lake / Tabular semantic models require AT MOST ONE column per table
    with ``IsKey=True`` — flagging two raises ``Dataset_Import_FailedToImportDataset``
    at publish time ("table 'X' has two columns with the IsKey property set to
    True"). For entities whose ontology ``idProperties`` is composite (e.g.
    ``MachineBuild`` keyed on ``sales_order + final_config_id``), we prefer the
    ``displayNameProperty`` if it's a real column (typically a pre-joined
    synthetic id such as ``build_id``). Otherwise we fall back to the first
    ``idProperties`` entry. The ontology layer is unaffected — composite keys
    remain in the entity JSON for the Fabric Ontology item to consume.
    """
    if not id_props:
        return None
    prop_names = {p.get("name") for p in entity.get("properties", []) or []}
    display = entity.get("displayNameProperty")
    if display and display in prop_names and display not in id_props and len(id_props) > 1:
        return display
    id_list = entity.get("idProperties") or []
    for candidate in id_list:
        if candidate in prop_names:
            return candidate
    return None


def _build_columns(entity: dict[str, Any]) -> list[dict[str, Any]]:
    id_props = set(entity.get("idProperties", []) or [])
    single_key = _pick_single_key(entity, id_props)
    columns: list[dict[str, Any]] = []
    for prop in entity.get("properties", []):
        prop_name = prop["name"]
        src_col = prop.get("sourceColumn", prop_name)
        dtype, fmt, default_summarize = _map_valuetype(prop.get("valueType"))
        summarize_by = _summarize_by(prop, id_props, dtype, default_summarize)
        column: dict[str, Any] = {
            "name": prop_name,
            "dataType": dtype,
            "sourceColumn": src_col,
            "summarizeBy": summarize_by,
            "sourceProviderType": _provider_type_for(dtype),
            "lineageTag": _lineage_tag(entity["name"], "column", prop_name),
        }
        if fmt:
            column["formatString"] = fmt
        if prop_name == single_key:
            column["isKey"] = True
        desc = prop.get("description")
        if desc:
            column["description"] = desc
        columns.append(column)
    return columns


def _provider_type_for(dtype: str) -> str:
    return {
        "string":   "nvarchar(max)",
        "boolean":  "bit",
        "int64":    "bigint",
        "double":   "float",
        "decimal":  "decimal(38, 10)",
        "dateTime": "datetime2",
    }.get(dtype, "nvarchar(max)")


def _build_table(entity: dict[str, Any]) -> dict[str, Any]:
    name = entity["name"]
    binding = entity.get("dataBinding", {})
    schema = binding.get("sourceSchema", "bv")
    view = binding.get("sourceTableName")
    if not view:
        raise ValueError(f"Entity '{name}' has no dataBinding.sourceTableName")

    columns = _build_columns(entity)

    table = {
        "name": name,
        "description": entity.get("description", ""),
        "lineageTag": _lineage_tag(name, "table"),
        "sourceLineageTag": f"[{schema}].[{view}]",
        "columns": columns,
        "partitions": [
            {
                "name": name,
                "mode": "directLake",
                "source": {
                    "type": "entity",
                    "entityName": view,
                    "schemaName": schema,
                    "expressionSource": "DatabaseQuery",
                },
            }
        ],
        "annotations": [
            {"name": "PBI_ResultType", "value": "Table"},
            {"name": "OntologyEntityName", "value": name},
        ],
    }
    return table


def _build_relationships(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Translate v2 ontology relationships into TMSL single-column relationships.

    The ontology relationship JSONs encode the source PK in
    ``sourceKeyBindings`` and the target PK in ``targetKeyBindings``, but the
    *actual* join column may live on either side. Two strategies are tried per
    relationship:

    1. The target PK column also exists on the source view (i.e. the source
       view exposes an FK named like the target's PK). Example: ``affectsPart``
       where ``vw_part_shortage_360`` has its own ``matnr`` column.
    2. The source PK column also exists on the target view (i.e. the relation
       is inverted — the FK lives on the target side). Example:
       ``Part_hasDemandPlan`` where ``vw_material_demand_plan`` carries
       ``matnr``; we flip the TMSL relationship so the fact-shaped side is the
       ``fromTable``.

    Composite-key relationships are skipped because TMSL relationships are
    single-column; report authors can compose them via DAX if needed.
    """
    # entity_name -> {property_name -> source_column}
    entity_props: dict[str, dict[str, str]] = {}
    # entity_name -> set(source_column) (the actual column names on the view)
    entity_view_cols: dict[str, set[str]] = {}
    # entity_name -> {column_name -> TMSL dataType} (used to decide whether a
    # relationship is a date/datetime join — Direct Lake rejects the model when
    # `joinOnDateBehavior=datePartOnly` is set on a string/int key column).
    entity_col_types: dict[str, dict[str, str]] = {}
    for ent in entities:
        prop_map: dict[str, str] = {}
        view_cols: set[str] = set()
        col_types: dict[str, str] = {}
        for prop in ent.get("properties", []):
            prop_map[prop["name"]] = prop.get("sourceColumn", prop["name"])
            view_cols.add(prop.get("sourceColumn", prop["name"]))
            view_cols.add(prop["name"])  # also allow property-name lookup
            dtype, _, _ = _map_valuetype(prop.get("valueType"))
            col_types[prop["name"]] = dtype
            col_types[prop.get("sourceColumn", prop["name"])] = dtype
        entity_props[ent["name"]] = prop_map
        entity_view_cols[ent["name"]] = view_cols
        entity_col_types[ent["name"]] = col_types

    relationships: list[dict[str, Any]] = []
    skipped: list[str] = []
    for rel in _load_relationships():
        name = rel["name"]
        src_entity = (rel.get("source") or {}).get("entity")
        tgt_entity = (rel.get("target") or {}).get("entity")
        ctx = rel.get("contextualization") or {}
        sk = ctx.get("sourceKeyBindings") or []
        tk = ctx.get("targetKeyBindings") or []

        if not src_entity or not tgt_entity:
            skipped.append(f"{name} (missing source/target entity)")
            continue
        if len(sk) != 1 or len(tk) != 1:
            skipped.append(
                f"{name} (composite key {len(sk)}->{len(tk)}; TMSL needs a single-column FK)"
            )
            continue
        if src_entity not in entity_view_cols or tgt_entity not in entity_view_cols:
            skipped.append(f"{name} (entity not in model)")
            continue

        src_pk_col = sk[0].get("sourceColumn")
        tgt_pk_prop = tk[0].get("targetProperty")
        tgt_pk_col = tk[0].get("sourceColumn") or tgt_pk_prop

        from_table = from_column = to_table = to_column = None

        # Strategy 1: target's PK column also exists on the source view -> FK on source.
        if tgt_pk_col and tgt_pk_col in entity_view_cols[src_entity] and \
                tgt_pk_prop in entity_props[tgt_entity]:
            from_table = src_entity
            from_column = tgt_pk_col
            to_table = tgt_entity
            to_column = tgt_pk_prop
        # Strategy 2: source's PK column also exists on the target view -> FK on target (flip).
        elif src_pk_col and src_pk_col in entity_view_cols[tgt_entity] and \
                src_pk_col in entity_props[src_entity]:
            from_table = tgt_entity
            from_column = src_pk_col
            to_table = src_entity
            to_column = src_pk_col

        if not from_table:
            skipped.append(
                f"{name} (could not resolve a single-column FK between {src_entity} and {tgt_entity})"
            )
            continue

        cardinality = (rel.get("cardinality") or "").lower()
        # If we flipped, the original semantic one-to-one stays one-to-one.
        is_one_to_one = cardinality in ("onetoone", "onetozeroorone")
        rel_obj: dict[str, Any] = {
            "name": _lineage_tag(src_entity, "rel", name),
            "fromTable": from_table,
            "fromColumn": from_column,
            "toTable": to_table,
            "toColumn": to_column,
            "fromCardinality": "one" if is_one_to_one else "many",
            "toCardinality": "one",
        }
        # Tabular requires CrossFilterDirection=BothDirections on one-to-one
        # relationships (otherwise: 'CrossFilterDirection for One-to-One
        # relationships should always be set to BothDirections').
        if is_one_to_one:
            rel_obj["crossFilteringBehavior"] = "bothDirections"
        # Only set joinOnDateBehavior when BOTH join columns are dateTime —
        # Direct Lake rejects the model otherwise ("datetime-to-date
        # relationship ... must have its query mode set to Import").
        from_dtype = entity_col_types.get(from_table, {}).get(from_column)
        to_dtype = entity_col_types.get(to_table, {}).get(to_column)
        if from_dtype == "dateTime" and to_dtype == "dateTime":
            rel_obj["joinOnDateBehavior"] = "datePartOnly"
        # Honor ontology-level opt-out of semantic-model auto-filtering. Set
        # ``"semanticModel": {"active": false}`` on a relationship JSON to mark
        # the corresponding TMSL relationship inactive — required when two
        # parallel relationship paths would create ambiguity (the canonical
        # case: a fact has a direct edge to a dim AND an indirect edge through
        # another fact). Tabular rejects models with ambiguous active paths.
        sm_meta = rel.get("semanticModel") or {}
        if sm_meta.get("active") is False:
            rel_obj["isActive"] = False
        relationships.append(rel_obj)

    if skipped:
        print("Skipped relationships (TMSL constraints):", file=sys.stderr)
        for s in skipped:
            print(f"  - {s}", file=sys.stderr)

    _resolve_ambiguous_paths(relationships)
    return relationships


def _resolve_ambiguous_paths(relationships: list[dict[str, Any]]) -> None:
    """Mark cycle-causing relationships as ``isActive=False``.

    Tabular / Direct Lake rejects models where two tables are connected by
    more than one active relationship path (error: 'There are ambiguous paths
    between X and Y'). This pass walks the currently-active edges as an
    undirected graph using union-find. Edges processed in a priority order are
    accepted unless they would close a cycle; those that would close a cycle
    are auto-demoted to ``isActive=False`` and logged to stderr.

    Priority (lower = processed first = more likely to remain active):
      0 = 1:1 relationships (often define entity identity and must stay active
          for bidirectional cross filtering to work end-to-end)
      1 = everything else (many-to-one)

    Edges already marked ``isActive=False`` (typically by an explicit
    ``"semanticModel": {"active": false}`` annotation on the source ontology
    relationship JSON) are skipped — they remain inactive regardless of cycle
    status. This lets domain authors lock in WHICH shortcut to demote when the
    auto-pick would otherwise demote the wrong edge.
    """
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> bool:
        ra, rb = find(a), find(b)
        if ra == rb:
            return False
        parent[ra] = rb
        return True

    def _priority(r: dict[str, Any]) -> int:
        if r.get("fromCardinality") == "one" and r.get("toCardinality") == "one":
            return 0
        return 1

    candidates = [
        (idx, r) for idx, r in enumerate(relationships) if r.get("isActive", True)
    ]
    candidates.sort(key=lambda t: (_priority(t[1]), t[0]))

    demoted: list[dict[str, Any]] = []
    for _, r in candidates:
        if not union(r["fromTable"], r["toTable"]):
            r["isActive"] = False
            demoted.append(r)

    if demoted:
        print(
            "Auto-demoted relationships to break ambiguous paths "
            "(isActive=False; activate per-measure with USERELATIONSHIP if needed):",
            file=sys.stderr,
        )
        for r in demoted:
            print(
                f"  - {r['fromTable']}.{r['fromColumn']} -> "
                f"{r['toTable']}.{r['toColumn']}",
                file=sys.stderr,
            )


def _build_model(model_name: str, sql_server: str, lakehouse_name: str) -> dict[str, Any]:
    entities = _load_entities()
    tables = [_build_table(ent) for ent in entities]
    relationships = _build_relationships(entities)

    expression = [
        "let",
        f'    database = Sql.Database("{sql_server}", "{lakehouse_name}")',
        "in",
        "    database",
    ]

    return {
        "name": model_name,
        "compatibilityLevel": 1604,
        "model": {
            "culture": "en-US",
            "dataAccessOptions": {
                "legacyRedirects": True,
                "returnErrorValuesAsNull": True,
            },
            "defaultPowerBIDataSourceVersion": "powerBI_V3",
            "sourceQueryCulture": "en-US",
            "tables": tables,
            "relationships": relationships,
            "expressions": [
                {
                    "name": "DatabaseQuery",
                    "kind": "m",
                    "expression": expression,
                    "lineageTag": _lineage_tag(model_name, "expression", "DatabaseQuery"),
                }
            ],
            "annotations": [
                {"name": "PBI_QueryOrder", "value": json.dumps(["DatabaseQuery"])},
                {"name": "PBIDesktopVersion", "value": "2.130.0.0 (25.04)"},
                {"name": "OntologyVersion", "value": "v2-business"},
                {"name": "OntologyDisplayName", "value": "on_part_shortages_business"},
            ],
        },
    }


# ---------------------------------------------------------------------------
# Defaults from deployment.target.json
# ---------------------------------------------------------------------------

def _defaults_from_target() -> dict[str, str]:
    if not DEFAULT_TARGET.exists():
        return {}
    try:
        cfg = json.loads(DEFAULT_TARGET.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    items = cfg.get("fabricItems") or {}
    return {
        "lakehouse_name": items.get("lakehouse", ""),
        "sql_endpoint_server": items.get("lakehouseSqlEndpoint", ""),
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    defaults = _defaults_from_target()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "fabric" / "semantic-model-v2" / "model.bim"),
        help="Path to write the TMSL model.bim (default: fabric/semantic-model-v2/model.bim)",
    )
    parser.add_argument(
        "--sql-endpoint-server",
        default=defaults.get("sql_endpoint_server", ""),
        help="Fabric SQL endpoint server FQDN (defaults to deployments/config/deployment.target.json)",
    )
    parser.add_argument(
        "--lakehouse-name",
        default=defaults.get("lakehouse_name", ""),
        help="Lakehouse name / database name on the SQL endpoint (defaults to deployment target)",
    )
    parser.add_argument(
        "--model-name",
        default="sm_part_shortages_v2",
        help="Semantic model display name (default: sm_part_shortages_v2)",
    )
    args = parser.parse_args()

    if not args.sql_endpoint_server:
        print(
            "--sql-endpoint-server is required (or set deployments/config/deployment.target.json)",
            file=sys.stderr,
        )
        return 2
    if not args.lakehouse_name:
        print("--lakehouse-name is required", file=sys.stderr)
        return 2

    model = _build_model(args.model_name, args.sql_endpoint_server, args.lakehouse_name)

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(model, indent=2), encoding="utf-8")

    pbism = out.parent / "definition.pbism"
    pbism.write_text(json.dumps({"version": "1.0", "settings": {}}, indent=2), encoding="utf-8")

    print(
        f"Generated v2 Direct Lake model -> {out} "
        f"(tables={len(model['model']['tables'])}, "
        f"relationships={len(model['model']['relationships'])})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
