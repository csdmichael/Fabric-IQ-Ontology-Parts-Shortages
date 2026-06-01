"""
Deploy Fabric IQ business ontology entities + relationships + data bindings.

Reads source-of-truth JSON under ``fabric/ontology/entities/``, builds the
Fabric "Ontology" item definition (InlineBase64 parts), and creates or
overwrites the ontology in the target workspace.

Required environment variables
------------------------------
FABRIC_WORKSPACE_ID  : The Fabric workspace UUID.
FABRIC_LAKEHOUSE_ID  : The Fabric lakehouse UUID hosting the bound tables.

Optional
--------
FABRIC_ONTOLOGY_ID            : Force update of a specific ontology id.
FABRIC_ONTOLOGY_DISPLAY_NAME  : Override the display name in ontology.json.
ONTOLOGY_SOURCE_DIR           : Override the source directory.

Auth: uses ``az account get-access-token --resource https://api.fabric.microsoft.com``.

Usage
-----
    python scripts/deploy_fabric_ontology.py
    python scripts/deploy_fabric_ontology.py --dry-run
    python scripts/deploy_fabric_ontology.py --emit fabric/ontology/build/

Exit codes: 0 success, 1 build error, 2 deploy error.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import http.client
import ssl
import urllib.error
import urllib.request


FABRIC_BASE = "https://api.fabric.microsoft.com/v1"

# Persistent HTTPS connection cache keyed by (host, port).
# Reusing a single TCP socket across all REST calls avoids burning Windows
# ephemeral ports — critical on hosts running Global Secure Access Client
# (or similar) that consume the entire 49152-65535 range.
_HTTPS_CONNS: dict[tuple[str, int], http.client.HTTPSConnection] = {}
_SSL_CTX = ssl.create_default_context()


def _get_conn(url: str) -> tuple[http.client.HTTPSConnection, str]:
    """Return a pooled HTTPSConnection for ``url`` plus the path+query portion."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = parts.port or 443
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    key = (host, port)
    conn = _HTTPS_CONNS.get(key)
    if conn is None:
        conn = http.client.HTTPSConnection(host, port, timeout=120, context=_SSL_CTX)
        _HTTPS_CONNS[key] = conn
    return conn, path


def _close_conns() -> None:
    for c in _HTTPS_CONNS.values():
        try:
            c.close()
        except Exception:
            pass
    _HTTPS_CONNS.clear()
LRO_TERMINAL = {"Succeeded", "Failed", "Undefined"}
PROGRESS_STATES = {"Running", "NotStarted", "Pending"}

# Property-id namespaces so that an entity property id and a relationship id
# can never collide.
_ENT_TYPE_NS = "fabriciq.entitytype"
_PROP_NS = "fabriciq.property"
_REL_NS = "fabriciq.relationshiptype"
_DB_NS = "fabriciq.databinding"
_CTX_NS = "fabriciq.contextualization"


def _stable_int(scope: str, *parts: str) -> int:
    """Return a deterministic positive 63-bit integer for the given key."""
    key = "::".join((scope, *parts))
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    # Take 8 bytes, force sign bit off (positive int64), avoid value 0.
    raw = int.from_bytes(digest[:8], "big") & 0x7FFFFFFFFFFFFFFF
    if raw == 0:
        raw = 1
    return raw


def _stable_guid(scope: str, *parts: str) -> str:
    """Deterministic GUID v5-style identifier for binding/contextualization ids."""
    key = "::".join((scope, *parts))
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return str(uuid.UUID(bytes=digest[:16], version=5))


def _b64(payload: Any) -> str:
    if isinstance(payload, (dict, list)):
        text = json.dumps(payload, indent=2, sort_keys=False)
    else:
        text = str(payload)
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _fabric_token() -> str:
    env_tok = os.environ.get("FABRIC_ACCESS_TOKEN")
    if env_tok:
        return env_tok.strip()
    try:
        out = subprocess.check_output(
            [
                "az",
                "account",
                "get-access-token",
                "--resource",
                "https://api.fabric.microsoft.com",
                "--query",
                "accessToken",
                "-o",
                "tsv",
            ],
        )
    except FileNotFoundError as exc:  # pragma: no cover - cli only
        raise SystemExit("Azure CLI 'az' was not found in PATH") from exc
    except subprocess.CalledProcessError as exc:  # pragma: no cover - cli only
        raise SystemExit(f"az cli token request failed: {exc}") from exc
    return out.decode("utf-8").strip()


def _http(
    method: str,
    url: str,
    token: str,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Issue an HTTPS request reusing a pooled connection (keep-alive).

    Falls back to a one-shot reconnect if the pooled socket has gone stale
    (server closed it, or it was idle too long). This keeps us at exactly
    1 ephemeral TCP port per (host:port) for the entire deploy session.
    """
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "Connection": "keep-alive",
        "Accept": "application/json",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"

    last_exc: Exception | None = None
    for attempt in range(2):
        conn, path = _get_conn(url)
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, {k: v for k, v in resp.getheaders()}, raw
        except (http.client.HTTPException, ConnectionError, OSError) as exc:
            last_exc = exc
            # Drop the dead connection so the retry opens a fresh one.
            try:
                conn.close()
            finally:
                parts = urlsplit(url)
                _HTTPS_CONNS.pop((parts.hostname or "", parts.port or 443), None)
            if attempt == 0:
                continue
            raise
    # Unreachable, but keeps the type checker happy.
    raise RuntimeError(f"_http exhausted retries: {last_exc!r}")


def _wait_lro(loc: str, token: str, timeout: int = 900) -> dict[str, Any]:
    """Poll a Fabric LRO until terminal.

    Polls every 20s (not 3s) to avoid burning through Windows ephemeral TCP
    ports — each urllib.urlopen opens a new socket and TIME_WAIT keeps it
    around for ~4 minutes. Tolerates transient socket-exhaustion errors with
    a longer back-off so the operation can still finish even if the host is
    running low on outbound sockets.
    """
    deadline = time.time() + timeout
    transient = 0
    while True:
        try:
            status, _, body = _http("GET", loc, token)
        except (OSError, urllib.error.URLError) as exc:
            transient += 1
            if transient > 8:
                raise RuntimeError(f"LRO poll {loc} kept failing: {exc}") from exc
            time.sleep(30)
            continue
        transient = 0
        if status not in (200, 202):
            raise RuntimeError(f"LRO poll {loc} failed status={status}: {body!r}")
        op = json.loads(body)
        st = op.get("status")
        if st in LRO_TERMINAL:
            return op
        if st not in PROGRESS_STATES:
            return op
        if time.time() > deadline:
            raise TimeoutError(f"LRO {loc} did not finish within {timeout}s")
        time.sleep(20)


def _lro_result(loc: str, token: str) -> dict[str, Any] | None:
    status, _, body = _http("GET", loc.rstrip("/") + "/result", token)
    if status == 200 and body:
        return json.loads(body)
    return None


# ---------------------------------------------------------------------------
# Source loading
# ---------------------------------------------------------------------------


def _load_source(root: Path) -> dict[str, Any]:
    # Use utf-8-sig so we tolerate UTF-8 BOMs that some editors add silently.
    ont_path = root / "ontology.json"
    if not ont_path.exists():
        raise FileNotFoundError(f"missing {ont_path}")
    config = json.loads(ont_path.read_text(encoding="utf-8-sig"))

    entities = []
    for entity_file in sorted((root / "entities").glob("*.json")):
        entities.append(json.loads(entity_file.read_text(encoding="utf-8-sig")))

    relationships = []
    rel_dir = root / "relationships"
    if rel_dir.exists():
        for rel_file in sorted(rel_dir.glob("*.json")):
            relationships.append(
                json.loads(rel_file.read_text(encoding="utf-8-sig"))
            )

    return {"config": config, "entities": entities, "relationships": relationships}


# ---------------------------------------------------------------------------
# Build definition parts
# ---------------------------------------------------------------------------


def _build_entity_part(
    entity: dict[str, Any],
    *,
    workspace_id: str,
    lakehouse_id: str,
    lakehouse_schema: str,
) -> tuple[dict[str, int], list[dict[str, str]]]:
    """Return (property_index, [parts]) for one entity type."""
    ent_name = entity["name"]
    ent_id = _stable_int(_ENT_TYPE_NS, ent_name)

    property_ids: dict[str, int] = {}
    properties_payload = []
    for prop in entity.get("properties", []):
        pname = prop["name"]
        pid = _stable_int(_PROP_NS, ent_name, pname)
        property_ids[pname] = pid
        properties_payload.append(
            {
                "id": str(pid),
                "name": pname,
                "redefines": None,
                "baseTypeNamespaceType": None,
                "valueType": prop["valueType"],
            }
        )

    id_props = entity.get("idProperties") or []
    display_prop = entity.get("displayNameProperty") or (id_props[0] if id_props else None)
    if display_prop and display_prop not in property_ids:
        raise ValueError(
            f"entity {ent_name}: displayNameProperty '{display_prop}' not in properties"
        )

    entity_payload = {
        "id": str(ent_id),
        "namespace": "usertypes",
        "baseEntityTypeId": None,
        "name": ent_name,
        "entityIdParts": [str(property_ids[p]) for p in id_props if p in property_ids],
        "displayNamePropertyId": (
            str(property_ids[display_prop]) if display_prop else None
        ),
        "namespaceType": "Custom",
        "visibility": "Visible",
        "properties": properties_payload,
        "timeseriesProperties": [],
    }
    if entity.get("description"):
        entity_payload["description"] = entity["description"]

    parts: list[dict[str, str]] = [
        {
            "path": f"EntityTypes/{ent_id}/definition.json",
            "payload": _b64(entity_payload),
            "payloadType": "InlineBase64",
        }
    ]

    binding = entity.get("dataBinding")
    if binding:
        binding_id = _stable_guid(_DB_NS, ent_name)
        property_bindings = []
        for prop in entity.get("properties", []):
            src_col = prop.get("sourceColumn")
            if not src_col:
                continue
            property_bindings.append(
                {
                    "sourceColumnName": src_col,
                    "targetPropertyId": str(property_ids[prop["name"]]),
                }
            )
        databinding_payload = {
            "id": binding_id,
            "dataBindingConfiguration": {
                "dataBindingType": binding.get("dataBindingType", "NonTimeSeries"),
                "propertyBindings": property_bindings,
                "sourceTableProperties": {
                    "sourceType": "LakehouseTable",
                    "workspaceId": workspace_id,
                    "itemId": lakehouse_id,
                    "sourceTableName": binding["sourceTableName"],
                    "sourceSchema": binding.get("sourceSchema", lakehouse_schema),
                },
            },
        }
        ts_col = binding.get("timestampColumnName")
        if ts_col:
            databinding_payload["dataBindingConfiguration"]["timestampColumnName"] = ts_col

        parts.append(
            {
                "path": f"EntityTypes/{ent_id}/DataBindings/{binding_id}.json",
                "payload": _b64(databinding_payload),
                "payloadType": "InlineBase64",
            }
        )

    return property_ids, parts


def _build_relationship_part(
    rel: dict[str, Any],
    *,
    entity_index: dict[str, dict[str, Any]],
    workspace_id: str,
    lakehouse_id: str,
    lakehouse_schema: str,
) -> list[dict[str, str]]:
    src_entity = rel["source"]["entity"]
    tgt_entity = rel["target"]["entity"]
    rel_name = rel["name"]

    if src_entity not in entity_index:
        raise ValueError(f"relationship {rel_name}: unknown source entity {src_entity}")
    if tgt_entity not in entity_index:
        raise ValueError(f"relationship {rel_name}: unknown target entity {tgt_entity}")

    rel_full = f"{src_entity}__{rel_name}__{tgt_entity}"
    rel_id = _stable_int(_REL_NS, rel_full)
    src_ent_id = _stable_int(_ENT_TYPE_NS, src_entity)
    tgt_ent_id = _stable_int(_ENT_TYPE_NS, tgt_entity)

    rel_payload = {
        "namespace": "usertypes",
        "id": str(rel_id),
        "name": rel_name,
        "namespaceType": "Custom",
        "source": {"entityTypeId": str(src_ent_id)},
        "target": {"entityTypeId": str(tgt_ent_id)},
    }
    if rel.get("description"):
        rel_payload["description"] = rel["description"]

    parts = [
        {
            "path": f"RelationshipTypes/{rel_id}/definition.json",
            "payload": _b64(rel_payload),
            "payloadType": "InlineBase64",
        }
    ]

    ctx = rel.get("contextualization")
    if ctx:
        ctx_id = _stable_guid(_CTX_NS, rel_full)
        src_props = entity_index[src_entity]["_propIds"]
        tgt_props = entity_index[tgt_entity]["_propIds"]

        source_bindings = []
        for binding in ctx.get("sourceKeyBindings", []):
            target_prop = binding["targetProperty"]
            if target_prop not in src_props:
                raise ValueError(
                    f"relationship {rel_name}: source target property "
                    f"'{target_prop}' not on {src_entity}"
                )
            source_bindings.append(
                {
                    "sourceColumnName": binding["sourceColumn"],
                    "targetPropertyId": str(src_props[target_prop]),
                }
            )
        target_bindings = []
        for binding in ctx.get("targetKeyBindings", []):
            target_prop = binding["targetProperty"]
            if target_prop not in tgt_props:
                raise ValueError(
                    f"relationship {rel_name}: target target property "
                    f"'{target_prop}' not on {tgt_entity}"
                )
            target_bindings.append(
                {
                    "sourceColumnName": binding["sourceColumn"],
                    "targetPropertyId": str(tgt_props[target_prop]),
                }
            )
        ctx_payload = {
            "id": ctx_id,
            "dataBindingTable": {
                "sourceType": "LakehouseTable",
                "workspaceId": workspace_id,
                "itemId": lakehouse_id,
                "sourceTableName": ctx["sourceTableName"],
                "sourceSchema": ctx.get("sourceSchema", lakehouse_schema),
            },
            "sourceKeyRefBindings": source_bindings,
            "targetKeyRefBindings": target_bindings,
        }
        parts.append(
            {
                "path": (
                    f"RelationshipTypes/{rel_id}/Contextualizations/{ctx_id}.json"
                ),
                "payload": _b64(ctx_payload),
                "payloadType": "InlineBase64",
            }
        )

    return parts


def build_definition(
    source: dict[str, Any],
    *,
    workspace_id: str,
    lakehouse_id: str,
    display_name: str,
) -> dict[str, Any]:
    lakehouse_schema = (source["config"].get("lakehouse") or {}).get("schema", "dbo")

    platform = {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Ontology", "displayName": display_name},
        "config": {"version": "2.0", "logicalId": "00000000-0000-0000-0000-000000000000"},
    }

    parts: list[dict[str, str]] = [
        {
            "path": ".platform",
            "payload": _b64(platform),
            "payloadType": "InlineBase64",
        },
        {
            "path": "definition.json",
            "payload": _b64({}),
            "payloadType": "InlineBase64",
        },
    ]

    entity_index: dict[str, dict[str, Any]] = {}
    for entity in source["entities"]:
        prop_ids, ent_parts = _build_entity_part(
            entity,
            workspace_id=workspace_id,
            lakehouse_id=lakehouse_id,
            lakehouse_schema=lakehouse_schema,
        )
        entity_index[entity["name"]] = {**entity, "_propIds": prop_ids}
        parts.extend(ent_parts)

    for rel in source["relationships"]:
        parts.extend(
            _build_relationship_part(
                rel,
                entity_index=entity_index,
                workspace_id=workspace_id,
                lakehouse_id=lakehouse_id,
                lakehouse_schema=lakehouse_schema,
            )
        )

    return {"definition": {"parts": parts}}


# ---------------------------------------------------------------------------
# Fabric REST orchestration
# ---------------------------------------------------------------------------


def _find_existing(workspace_id: str, display_name: str, token: str) -> str | None:
    status, _, body = _http(
        "GET", f"{FABRIC_BASE}/workspaces/{workspace_id}/ontologies", token
    )
    if status != 200:
        raise RuntimeError(f"list ontologies failed status={status}: {body!r}")
    items = json.loads(body).get("value", [])
    for item in items:
        if item.get("displayName") == display_name:
            return item.get("id")
    return None


def _post_definition(
    workspace_id: str,
    ontology_id: str,
    definition: dict[str, Any],
    token: str,
) -> dict[str, Any]:
    url = (
        f"{FABRIC_BASE}/workspaces/{workspace_id}/ontologies/{ontology_id}"
        f"/updateDefinition?updateMetadata=True"
    )
    status, headers, body = _http("POST", url, token, body=definition)
    if status == 200:
        return {"status": "Succeeded"}
    if status != 202:
        raise RuntimeError(
            f"updateDefinition failed status={status}: {body.decode('utf-8', 'replace')}"
        )
    loc = headers.get("Location") or headers.get("location")
    if not loc:
        raise RuntimeError("updateDefinition 202 missing Location header")
    op = _wait_lro(loc, token)
    if op.get("status") != "Succeeded":
        return {"status": op.get("status"), "operation": op}
    return {"status": "Succeeded"}


def _create_ontology(
    workspace_id: str,
    display_name: str,
    description: str,
    definition: dict[str, Any],
    token: str,
) -> tuple[str, dict[str, Any]]:
    url = f"{FABRIC_BASE}/workspaces/{workspace_id}/ontologies"
    body = {
        "displayName": display_name,
        "description": description,
        "definition": definition["definition"],
    }
    status, headers, raw = _http("POST", url, token, body=body)
    if status == 201:
        created = json.loads(raw)
        return created.get("id"), {"status": "Succeeded"}
    if status != 202:
        raise RuntimeError(
            f"create ontology failed status={status}: {raw.decode('utf-8', 'replace')}"
        )
    loc = headers.get("Location") or headers.get("location")
    if not loc:
        raise RuntimeError("create ontology 202 missing Location header")
    op = _wait_lro(loc, token)
    if op.get("status") != "Succeeded":
        return None, {"status": op.get("status"), "operation": op}
    result = _lro_result(loc, token) or {}
    return result.get("id"), {"status": "Succeeded"}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _emit(path: Path, definition: dict[str, Any]) -> None:
    path.mkdir(parents=True, exist_ok=True)
    bundle_path = path / "ontology_definition.json"
    bundle_path.write_text(
        json.dumps(definition, indent=2), encoding="utf-8"
    )
    parts_dir = path / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    for part in definition["definition"]["parts"]:
        decoded = base64.b64decode(part["payload"]).decode("utf-8")
        out_file = parts_dir / part["path"]
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(decoded, encoding="utf-8")
    print(f"emitted: {bundle_path}")
    print(f"emitted decoded parts to: {parts_dir}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=Path(
            os.environ.get(
                "ONTOLOGY_SOURCE_DIR", "fabric/ontology/entities"
            )
        ),
    )
    parser.add_argument(
        "--workspace",
        default=os.environ.get("FABRIC_WORKSPACE_ID"),
        help="Workspace UUID (env FABRIC_WORKSPACE_ID).",
    )
    parser.add_argument(
        "--lakehouse",
        default=os.environ.get("FABRIC_LAKEHOUSE_ID"),
        help="Lakehouse UUID for data bindings (env FABRIC_LAKEHOUSE_ID).",
    )
    parser.add_argument(
        "--ontology-id",
        default=os.environ.get("FABRIC_ONTOLOGY_ID"),
        help="Force updateDefinition against this id; bypass display-name lookup.",
    )
    parser.add_argument(
        "--display-name",
        default=os.environ.get("FABRIC_ONTOLOGY_DISPLAY_NAME"),
        help="Override displayName from ontology.json.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build definition + emit, but do not call Fabric REST.",
    )
    parser.add_argument(
        "--emit",
        type=Path,
        default=Path("fabric/ontology/build"),
        help="Directory to write the assembled definition + decoded parts.",
    )
    args = parser.parse_args()

    if not args.source.exists():
        print(f"source dir not found: {args.source}", file=sys.stderr)
        return 1

    source = _load_source(args.source)
    config = source["config"]
    display_name = args.display_name or config.get("displayName")
    if not display_name:
        print("displayName missing from ontology.json and --display-name", file=sys.stderr)
        return 1

    if not args.dry_run and (not args.workspace or not args.lakehouse):
        print(
            "FABRIC_WORKSPACE_ID and FABRIC_LAKEHOUSE_ID are required (or --workspace/--lakehouse)",
            file=sys.stderr,
        )
        return 1

    # Even for dry runs we need *some* placeholder workspace/lakehouse so the
    # builder can stamp valid GUID strings; use zero-GUIDs for that case.
    workspace_id = args.workspace or "00000000-0000-0000-0000-000000000000"
    lakehouse_id = args.lakehouse or "00000000-0000-0000-0000-000000000000"

    try:
        definition = build_definition(
            source,
            workspace_id=workspace_id,
            lakehouse_id=lakehouse_id,
            display_name=display_name,
        )
    except (ValueError, FileNotFoundError) as exc:
        print(f"build failed: {exc}", file=sys.stderr)
        return 1

    _emit(args.emit, definition)

    print(
        f"entities={len(source['entities'])} relationships={len(source['relationships'])} "
        f"parts={len(definition['definition']['parts'])}"
    )

    if args.dry_run:
        print("dry-run mode: skipping Fabric REST calls")
        return 0

    token = _fabric_token()

    target_id = args.ontology_id
    if not target_id:
        target_id = _find_existing(args.workspace, display_name, token)

    description = config.get("description", "")[:256]

    if target_id:
        print(f"updating existing ontology id={target_id} (displayName={display_name})")
        outcome = _post_definition(args.workspace, target_id, definition, token)
    else:
        print(f"creating new ontology displayName={display_name}")
        target_id, outcome = _create_ontology(
            args.workspace, display_name, description, definition, token
        )

    print(json.dumps({"id": target_id, "outcome": outcome}, indent=2))
    return 0 if outcome.get("status") == "Succeeded" else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        _close_conns()
