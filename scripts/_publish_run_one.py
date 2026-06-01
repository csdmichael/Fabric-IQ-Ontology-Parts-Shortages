"""Publish (create or update) one .fabric.py notebook + run it + fetch
the JSON exit value. Single script so we can iterate fast on a single
notebook without touching the production publisher.

Usage:
    python scripts/_publish_run_one.py \
        --src fabric/notebooks/01_ml_design_risk_classifier.fabric.py \
        --display 01_ml_design_risk_classifier \
        --wait-minutes 60
"""
from __future__ import annotations
import argparse, base64, json, sys, time
from pathlib import Path

import requests
from azure.identity import DefaultAzureCredential
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "deployments" / "config" / "deployment.target.json"
FABRIC_API = "https://api.fabric.microsoft.com/v1"

def _session() -> requests.Session:
    s = requests.Session()
    r = Retry(total=5, backoff_factor=2.0,
              status_forcelist=(429, 500, 502, 503, 504),
              allowed_methods=frozenset(["GET", "POST", "DELETE"]),
              respect_retry_after_header=True)
    a = HTTPAdapter(pool_connections=2, pool_maxsize=4, max_retries=r)
    s.mount("https://", a); s.mount("http://", a)
    return s

S = _session()

def _meta_block(payload: dict) -> str:
    raw = json.dumps(payload, indent=2)
    return "".join(f"# META {line}\n" for line in raw.splitlines())

def _platform_json(display: str) -> str:
    return json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Notebook", "displayName": display},
        "config": {"version": "2.0", "logicalId": "00000000-0000-0000-0000-000000000000"},
    }, indent=2)

def _load_src(src: Path, ws: str, lh: str, lh_name: str) -> str:
    raw = src.read_text(encoding="utf-8")
    body_start = len(raw)
    for marker in ("# CELL ********************", "# MARKDOWN ********************"):
        i = raw.find(marker)
        if i != -1 and i < body_start:
            body_start = i
    body = raw[body_start:]
    header = (
        "# Fabric notebook source\n\n"
        "# METADATA ********************\n\n"
        + _meta_block({
            "kernel_info": {"name": "synapse_pyspark"},
            "dependencies": {"lakehouse": {
                "default_lakehouse": lh,
                "default_lakehouse_name": lh_name,
                "default_lakehouse_workspace_id": ws,
            }},
        })
        + "\n"
    )
    return header + body

def _b64(t: str) -> str: return base64.b64encode(t.encode("utf-8")).decode("ascii")

def _list_nb(ws: str, tok: str) -> list[dict]:
    url = f"{FABRIC_API}/workspaces/{ws}/notebooks"
    H = {"Authorization": f"Bearer {tok}"}
    items: list[dict] = []
    while url:
        r = S.get(url, headers=H, timeout=60); r.raise_for_status()
        b = r.json(); items.extend(b.get("value", []))
        url = b.get("continuationUri")
    return items

def _poll_lro(tok: str, loc: str, deadline_s: float = 300.0):
    if not loc: return
    end = time.time() + deadline_s
    while time.time() < end:
        r = S.get(loc, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
        if r.status_code in (200, 201):
            try: body = r.json()
            except Exception: body = {}
            st = (body.get("status") or "").lower()
            if st in ("succeeded", "completed", ""): return
            if st in ("failed", "cancelled", "canceled"):
                raise RuntimeError(f"LRO failed: {body}")
        elif r.status_code == 202: pass
        else: r.raise_for_status()
        time.sleep(4)
    raise TimeoutError("LRO timeout")

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--display", required=True)
    ap.add_argument("--wait-minutes", type=int, default=10)
    args = ap.parse_args()

    tgt = json.loads(TARGET.read_text(encoding="utf-8"))
    ws = tgt["workspaceId"]
    lh = tgt["fabricItems"]["lakehouseId"]
    lh_name = tgt["fabricItems"]["lakehouse"]

    src = Path(args.src).resolve()
    if not src.exists():
        print(f"no such file: {src}"); return 2
    py = _load_src(src, ws, lh, lh_name)
    nb_b64 = _b64(py)
    plat_b64 = _b64(_platform_json(args.display))

    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    tok = cred.get_token("https://api.fabric.microsoft.com/.default").token
    H = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}

    # Find existing by display name
    existing = [it for it in _list_nb(ws, tok) if it.get("displayName") == args.display]
    if existing:
        nb_id = existing[0]["id"]
        print(f"[update] {args.display}  id={nb_id}")
        url = f"{FABRIC_API}/workspaces/{ws}/notebooks/{nb_id}/updateDefinition"
        body = {"definition": {"parts": [
            {"path": ".platform", "payload": plat_b64, "payloadType": "InlineBase64"},
            {"path": "notebook-content.py", "payload": nb_b64, "payloadType": "InlineBase64"},
        ]}}
        r = S.post(url, headers=H, json=body, timeout=120)
        if r.status_code == 202: _poll_lro(tok, r.headers.get("Location"))
        elif r.status_code != 200:
            print(f"update failed {r.status_code} {r.text[:400]}"); return 3
    else:
        print(f"[create] {args.display}")
        url = f"{FABRIC_API}/workspaces/{ws}/notebooks"
        body = {"displayName": args.display, "definition": {"parts": [
            {"path": ".platform", "payload": plat_b64, "payloadType": "InlineBase64"},
            {"path": "notebook-content.py", "payload": nb_b64, "payloadType": "InlineBase64"},
        ]}}
        r = S.post(url, headers=H, json=body, timeout=120)
        if r.status_code == 201:
            nb_id = r.json()["id"]
        elif r.status_code == 202:
            _poll_lro(tok, r.headers.get("Location"))
            existing = [it for it in _list_nb(ws, tok) if it.get("displayName") == args.display]
            if not existing:
                print("created but could not resolve id"); return 3
            nb_id = existing[0]["id"]
        else:
            print(f"create failed {r.status_code} {r.text[:400]}"); return 3
        print(f"  id={nb_id}")

    # Trigger run
    run_url = f"{FABRIC_API}/workspaces/{ws}/items/{nb_id}/jobs/instances?jobType=RunNotebook"
    r = S.post(run_url, headers=H, timeout=60)
    if r.status_code != 202:
        print(f"run failed {r.status_code} {r.text[:400]}"); return 4
    loc = r.headers.get("Location") or ""
    # The Location is .../jobs/instances/{jobId}
    job_id = loc.rsplit("/", 1)[-1]
    print(f"[run]  job_id={job_id}")
    print(f"  poll {loc}")

    # Poll
    deadline = time.time() + args.wait_minutes * 60
    final = None
    last_status = ""
    while time.time() < deadline:
        rr = S.get(loc, headers={"Authorization": f"Bearer {tok}"}, timeout=30)
        if rr.status_code in (401, 403):
            tok = cred.get_token("https://api.fabric.microsoft.com/.default").token
            time.sleep(15); continue
        if rr.status_code != 200:
            print(f"  poll {rr.status_code}"); time.sleep(20); continue
        b = rr.json() or {}
        st = (b.get("status") or "").lower()
        if st != last_status:
            print(f"  [{time.strftime('%H:%M:%S')}] status={st}")
            last_status = st
        if st in ("completed", "failed", "cancelled", "deduped"):
            final = b
            break
        time.sleep(20)

    if final is None:
        print("TIMEOUT"); return 5

    print("FINAL:", json.dumps(final, indent=2)[:2000])
    # Try the beta details endpoint for exitValue
    beta = (f"{FABRIC_API}/workspaces/{ws}/notebooks/{nb_id}/jobs/execute/instances/{job_id}?beta=true")
    rr = S.get(beta, headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    if rr.status_code == 200:
        bb = rr.json() or {}
        ev = bb.get("exitValue")
        print("EXIT_VALUE:", ev[:2000] if isinstance(ev, str) else ev)
    else:
        print(f"beta details {rr.status_code} {rr.text[:300]}")
    return 0 if (final.get("status") or "").lower() == "completed" else 1

if __name__ == "__main__":
    sys.exit(main())
