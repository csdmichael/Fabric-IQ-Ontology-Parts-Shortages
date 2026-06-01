"""One-shot OneLake DFS listing for the v2 lakehouse so we can verify
which schemas/tables actually exist before debugging notebook failures.

Usage:
    python scripts/_list_lakehouse_tables.py [--schema mlcfg]

Prints (schema -> table-name) tuples.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
import requests
from azure.identity import DefaultAzureCredential
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

_DEPLOY = Path(__file__).resolve().parents[1] / "deployments" / "config" / "deployment.target.json"

def _load_ws_lh() -> tuple[str, str]:
    j = json.loads(_DEPLOY.read_text(encoding="utf-8"))
    return j["workspaceId"], j["fabricItems"]["lakehouseId"]

def _session() -> requests.Session:
    s = requests.Session()
    a = HTTPAdapter(pool_connections=1, pool_maxsize=2,
                    max_retries=Retry(total=5, backoff_factor=2.0,
                                       status_forcelist=(429, 500, 502, 503, 504)))
    s.mount("https://", a)
    s.mount("http://", a)
    return s

def _list(s: requests.Session, token: str, ws: str, directory: str) -> list[dict]:
    url = f"https://onelake.dfs.fabric.microsoft.com/{ws}"
    r = s.get(url, headers={"Authorization": f"Bearer {token}"},
              params={"resource": "filesystem", "recursive": "false", "directory": directory},
              timeout=30)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return (r.json() or {}).get("paths", [])

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--schema", default=None,
                    help="Only list tables under one schema; otherwise list all schemas + tables.")
    args = ap.parse_args()

    ws, lh = _load_ws_lh()
    s = _session()
    token = DefaultAzureCredential().get_token("https://storage.azure.com/.default").token

    print(f"workspace={ws}")
    print(f"lakehouse={lh}")
    if args.schema:
        directory = f"{lh}/Tables/{args.schema}"
        paths = _list(s, token, ws, directory)
        print(f"\n{args.schema}/ ({len(paths)} entries)")
        for p in paths:
            name = p.get("name", "").rsplit("/", 1)[-1]
            is_dir = (p.get("isDirectory") == "true")
            print(f"  {'D ' if is_dir else 'F '} {name}")
        return 0

    # List all schemas, then each schema's tables.
    schemas = _list(s, token, ws, f"{lh}/Tables")
    print(f"\nTables/ ({len(schemas)} schemas)")
    for sch in schemas:
        sname = sch.get("name", "").rsplit("/", 1)[-1]
        if sch.get("isDirectory") != "true":
            print(f"  F {sname}")
            continue
        tables = _list(s, token, ws, f"{lh}/Tables/{sname}")
        print(f"  {sname}/ ({len(tables)} tables)")
        for t in tables:
            tname = t.get("name", "").rsplit("/", 1)[-1]
            mark = "D" if t.get("isDirectory") == "true" else "F"
            print(f"     {mark} {tname}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
