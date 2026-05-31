"""Trigger a Fabric notebook on-demand via the Jobs REST API and wait for completion.

The Fabric Jobs Scheduler API supports `jobType=RunNotebook`. We POST
`/v1/workspaces/{ws}/items/{itemId}/jobs/instances?jobType=RunNotebook`,
which returns 202 + a Location header containing the job-instance URL.
Poll that URL until status == Completed | Failed | Cancelled.

Usage:
    python scripts/run_fabric_notebook.py \
        --workspace-id 2b2c447d-86e1-4982-a5b6-09d2e0f3482d \
        --notebook-id  e520ad56-98ee-4b66-8cc4-5c89b4cfde13 \
        --wait-minutes 60
"""
from __future__ import annotations

import argparse
import sys
import time

import requests
from azure.identity import DefaultAzureCredential

FABRIC = "https://api.fabric.microsoft.com/v1"
SCOPE = "https://api.fabric.microsoft.com/.default"


def _token() -> str:
    return DefaultAzureCredential().get_token(SCOPE).token


def _start(workspace_id: str, notebook_id: str, token: str) -> str:
    url = (
        f"{FABRIC}/workspaces/{workspace_id}/items/{notebook_id}"
        f"/jobs/instances?jobType=RunNotebook"
    )
    r = requests.post(url, headers={"Authorization": f"Bearer {token}"}, timeout=60)
    if r.status_code not in (200, 201, 202):
        raise RuntimeError(f"start notebook run failed {r.status_code}: {r.text[:400]}")
    loc = r.headers.get("Location") or ""
    if not loc:
        raise RuntimeError(f"start notebook run: no Location header (body={r.text[:200]})")
    return loc


def _poll(location: str, token: str, wait_minutes: int) -> dict:
    deadline = time.time() + wait_minutes * 60
    last = {}
    while time.time() < deadline:
        r = requests.get(location, headers={"Authorization": f"Bearer {token}"}, timeout=30)
        if r.status_code == 200:
            last = r.json() or {}
            status = (last.get("status") or "").lower()
            if status in ("completed", "failed", "cancelled", "deduped"):
                return last
        elif r.status_code in (401, 403):
            # token expired -- refresh and retry
            token = _token()
        elif r.status_code >= 500:
            pass  # transient
        time.sleep(15)
    raise TimeoutError(
        f"notebook run did not finish within {wait_minutes} min "
        f"(last status: {last.get('status')!r})"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace-id", required=True)
    ap.add_argument("--notebook-id", required=True)
    ap.add_argument("--wait-minutes", type=int, default=60)
    args = ap.parse_args()

    print(f"[run-nb] starting notebook {args.notebook_id} in workspace {args.workspace_id}")
    tok = _token()
    loc = _start(args.workspace_id, args.notebook_id, tok)
    print(f"[run-nb] job-instance: {loc}")
    result = _poll(loc, tok, args.wait_minutes)
    status = (result.get("status") or "").lower()
    print(f"[run-nb] final status: {status}")
    if status in ("completed", "deduped"):
        return 0
    err = result.get("failureReason") or result.get("error") or result
    print(f"[run-nb] ERROR: {err}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
