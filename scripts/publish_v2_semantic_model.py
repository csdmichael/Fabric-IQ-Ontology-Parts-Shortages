"""
Publish the v2 Direct Lake semantic model (sm_part_shortages_v2) to Fabric.

Reads ``fabric/semantic-model-v2/model.bim`` and ``definition.pbism`` produced
by ``scripts/generate_v2_semantic_model.py``, base64-packages them as Fabric
InlineBase64 definition parts, then either:

  * updates the existing SemanticModel item if one with the configured display
    name already exists in the target workspace; or
  * creates a fresh SemanticModel item bound to the lakehouse SQL endpoint.

The script is fully idempotent — re-running it just refreshes the definition.

Auth: ``FABRIC_ACCESS_TOKEN`` env var if set, otherwise ``az account
get-access-token --resource https://api.fabric.microsoft.com``.

Required environment variables
------------------------------
FABRIC_WORKSPACE_ID  : The Fabric workspace UUID hosting the v2 lakehouse.

Optional
--------
FABRIC_V2_SEMANTIC_MODEL_NAME  : Override default display name "sm_part_shortages_v2".
FABRIC_V2_SEMANTIC_MODEL_DIR   : Override default "fabric/semantic-model-v2".
FABRIC_V2_SEMANTIC_MODEL_ID    : Force update of a specific semantic-model id.

Exit codes: 0 success, 1 build error, 2 deploy error.
"""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.error
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

FABRIC_BASE = "https://api.fabric.microsoft.com/v1"
DEFAULT_DISPLAY_NAME = "sm_part_shortages_v2"
DEFAULT_MODEL_DIR = Path("fabric/semantic-model-v2")
LRO_TERMINAL = {"Succeeded", "Failed", "Undefined"}
PROGRESS_STATES = {"Running", "NotStarted", "Pending"}

# Pooled HTTPS connection to avoid burning Windows ephemeral ports.
_HTTPS_CONNS: dict[tuple[str, int], http.client.HTTPSConnection] = {}
_SSL_CTX = ssl.create_default_context()


def _get_conn(url: str) -> tuple[http.client.HTTPSConnection, str]:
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


def _fabric_token() -> str:
    env_tok = os.environ.get("FABRIC_ACCESS_TOKEN")
    if env_tok:
        return env_tok.strip()
    try:
        out = subprocess.check_output(
            [
                "az", "account", "get-access-token",
                "--resource", "https://api.fabric.microsoft.com",
                "--query", "accessToken", "-o", "tsv",
            ],
        )
    except FileNotFoundError as exc:
        raise SystemExit("Azure CLI 'az' was not found in PATH") from exc
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"az cli token request failed: {exc}") from exc
    return out.decode("utf-8").strip()


def _http(
    method: str,
    url: str,
    token: str,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, str], bytes]:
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
            try:
                conn.close()
            finally:
                parts = urlsplit(url)
                _HTTPS_CONNS.pop((parts.hostname or "", parts.port or 443), None)
            if attempt == 0:
                continue
            raise
    raise RuntimeError(f"_http exhausted retries: {last_exc!r}")


def _wait_lro(loc: str, token: str, timeout: int = 900) -> dict[str, Any]:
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


def _b64_file(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _build_parts(model_dir: Path) -> list[dict[str, str]]:
    model_bim = model_dir / "model.bim"
    pbism = model_dir / "definition.pbism"
    if not model_bim.exists():
        raise FileNotFoundError(f"Missing model.bim: {model_bim}")
    if not pbism.exists():
        raise FileNotFoundError(f"Missing definition.pbism: {pbism}")
    return [
        {"path": "model.bim", "payload": _b64_file(model_bim), "payloadType": "InlineBase64"},
        {"path": "definition.pbism", "payload": _b64_file(pbism), "payloadType": "InlineBase64"},
    ]


def _find_existing(workspace_id: str, display_name: str, token: str) -> str | None:
    url = f"{FABRIC_BASE}/workspaces/{workspace_id}/semanticModels"
    status, _, body = _http("GET", url, token)
    if status >= 400:
        raise RuntimeError(f"List semanticModels failed status={status}: {body!r}")
    items = json.loads(body).get("value", []) if body else []
    target = display_name.lower()
    for item in items:
        if (item.get("displayName") or "").lower() == target:
            return str(item.get("id"))
    return None


def _create_model(
    workspace_id: str,
    display_name: str,
    parts: list[dict[str, str]],
    token: str,
) -> str:
    url = f"{FABRIC_BASE}/workspaces/{workspace_id}/semanticModels"
    body = {
        "displayName": display_name,
        "description": "v2 Direct Lake semantic model bound to bv.vw_* views in lh_part_shortages_v2.",
        "definition": {"parts": parts},
    }
    status, headers, raw = _http("POST", url, token, body=body)
    if status == 201:
        item = json.loads(raw) if raw else {}
        item_id = str(item.get("id"))
        print(f"Created SemanticModel '{display_name}' id={item_id}")
        return item_id
    if status == 202:
        loc = headers.get("Location") or headers.get("location")
        if not loc:
            raise RuntimeError("Create returned 202 without Location header")
        op = _wait_lro(loc, token)
        if op.get("status") != "Succeeded":
            raise RuntimeError(f"Create LRO did not succeed: {op}")
        # Re-list to resolve the new id.
        item_id = _find_existing(workspace_id, display_name, token)
        if not item_id:
            raise RuntimeError("Create succeeded but item could not be located by name")
        print(f"Created SemanticModel '{display_name}' id={item_id} (via LRO)")
        return item_id
    raise RuntimeError(f"Create semanticModel failed status={status}: {raw!r}")


def _update_model(
    workspace_id: str,
    item_id: str,
    parts: list[dict[str, str]],
    token: str,
) -> None:
    url = f"{FABRIC_BASE}/workspaces/{workspace_id}/semanticModels/{item_id}/updateDefinition"
    body = {"definition": {"parts": parts}}
    status, headers, raw = _http("POST", url, token, body=body)
    if status in (200, 204):
        print(f"Updated SemanticModel id={item_id} ({len(parts)} part(s))")
        return
    if status == 202:
        loc = headers.get("Location") or headers.get("location")
        if loc:
            op = _wait_lro(loc, token)
            if op.get("status") != "Succeeded":
                raise RuntimeError(f"Update LRO did not succeed: {op}")
        print(f"Updated SemanticModel id={item_id} ({len(parts)} part(s)) via LRO")
        return
    raise RuntimeError(f"Update semanticModel failed status={status}: {raw!r}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model-dir",
        type=Path,
        default=Path(os.environ.get("FABRIC_V2_SEMANTIC_MODEL_DIR") or DEFAULT_MODEL_DIR),
        help="Directory containing model.bim + definition.pbism (default: fabric/semantic-model-v2).",
    )
    parser.add_argument(
        "--display-name",
        default=os.environ.get("FABRIC_V2_SEMANTIC_MODEL_NAME") or DEFAULT_DISPLAY_NAME,
        help="Fabric SemanticModel item display name (default: sm_part_shortages_v2).",
    )
    parser.add_argument(
        "--workspace-id",
        default=os.environ.get("FABRIC_WORKSPACE_ID", "").strip(),
        help="Target Fabric workspace UUID (default from FABRIC_WORKSPACE_ID).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate parts and skip the Fabric API call.",
    )
    args = parser.parse_args()

    if not args.workspace_id:
        print("ERROR: FABRIC_WORKSPACE_ID env var or --workspace-id is required", file=sys.stderr)
        return 1
    if not args.model_dir.exists():
        print(f"ERROR: model dir not found: {args.model_dir}", file=sys.stderr)
        return 1

    try:
        parts = _build_parts(args.model_dir)
    except Exception as exc:
        print(f"ERROR: build failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"Prepared {len(parts)} definition part(s) from {args.model_dir} "
        f"-> '{args.display_name}' in workspace {args.workspace_id}"
    )
    if args.dry_run:
        print("[dry-run] Skipping Fabric API call.")
        return 0

    try:
        token = _fabric_token()
        forced_id = (os.environ.get("FABRIC_V2_SEMANTIC_MODEL_ID") or "").strip()
        existing_id = forced_id or _find_existing(args.workspace_id, args.display_name, token)
        if existing_id:
            _update_model(args.workspace_id, existing_id, parts, token)
        else:
            _create_model(args.workspace_id, args.display_name, parts, token)
    except Exception as exc:
        print(f"ERROR: deploy failed: {exc}", file=sys.stderr)
        return 2
    finally:
        _close_conns()

    return 0


if __name__ == "__main__":
    sys.exit(main())
