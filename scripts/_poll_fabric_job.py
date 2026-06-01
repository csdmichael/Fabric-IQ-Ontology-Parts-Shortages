"""One-shot Fabric job poller — used after run_fabric_notebook.py loses its
connection to Windows ephemeral-port exhaustion. Pass the job-instance URL
(or compose it from --workspace-id, --notebook-id, --job-id).

Uses a connection-pooled Session with a single keep-alive socket so
repeated polls do not consume new ephemeral ports.
"""
from __future__ import annotations
import argparse, sys, time
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from azure.identity import DefaultAzureCredential

SCOPE = "https://api.fabric.microsoft.com/.default"


def _token() -> str:
    return DefaultAzureCredential().get_token(SCOPE).token


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace-id")
    ap.add_argument("--notebook-id")
    ap.add_argument("--job-id")
    ap.add_argument("--url")
    ap.add_argument("--wait-minutes", type=int, default=45)
    ap.add_argument("--interval-seconds", type=int, default=45)
    args = ap.parse_args()

    url = args.url
    if not url:
        if not (args.workspace_id and args.notebook_id and args.job_id):
            print("ERROR: --url or (--workspace-id --notebook-id --job-id) required", file=sys.stderr)
            return 2
        url = (f"https://api.fabric.microsoft.com/v1/workspaces/{args.workspace_id}"
               f"/items/{args.notebook_id}/jobs/instances/{args.job_id}")

    sess = requests.Session()
    sess.mount("https://", HTTPAdapter(
        pool_connections=1, pool_maxsize=2,
        max_retries=Retry(total=8, backoff_factor=3.0,
                          status_forcelist=(429, 500, 502, 503, 504),
                          allowed_methods=frozenset(["GET"]))))
    tok = _token()
    print(f"[poll] {url}", flush=True)

    deadline = time.time() + args.wait_minutes * 60
    last: dict = {}
    while time.time() < deadline:
        try:
            r = sess.get(url, headers={"Authorization": f"Bearer {tok}"}, timeout=30)
            if r.status_code in (401, 403):
                tok = _token()
                time.sleep(args.interval_seconds); continue
            if r.status_code == 200:
                last = r.json() or {}
                status = (last.get("status") or "").lower()
                started = last.get("startTimeUtc") or ""
                ended = last.get("endTimeUtc") or ""
                print(f"[{time.strftime('%H:%M:%S')}] status={status!r} start={started} end={ended}", flush=True)
                if status in ("completed", "failed", "cancelled", "deduped"):
                    print("FINAL:", last, flush=True)
                    return 0 if status in ("completed", "deduped") else 1
            else:
                print(f"[{time.strftime('%H:%M:%S')}] http={r.status_code} body={r.text[:200]}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[{time.strftime('%H:%M:%S')}] poll-err: {type(e).__name__}: {e}", flush=True)
        time.sleep(args.interval_seconds)
    print(f"TIMEOUT last={last}", flush=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
