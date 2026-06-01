"""Run the 6 ML notebooks in Fabric in parallel, respecting the DAG.

DAG (phases run sequentially; notebooks WITHIN a phase run in parallel):

    Phase A (parallel) : 01_ml_design_risk_classifier
                         02_ml_design_action_recommender
                         03_ml_design_demand_forecast
    Phase B (parallel) : 04_ml_prediction_risk_classifier   (needs 01)
                         05_ml_prediction_action_recommender (needs 02)
    Phase C (alone)    : 06_ml_prediction_demand_forecast    (needs 03; ALSO
                         rebuilds ml.pred_shortage_insights by joining the
                         pred_* tables written by 04 + 05 -- MUST run last)

Each notebook is launched via the Fabric Jobs Scheduler API:
    POST /v1/workspaces/{ws}/items/{nbId}/jobs/instances?jobType=RunNotebook
        -> 202 + Location header (the job-instance URL)

We then poll all in-flight Location URLs concurrently until every notebook
in the phase reaches a terminal state. Terminal states recognised:
    completed | deduped  -> success
    failed | cancelled | canceled -> failure (aborts subsequent phases)

Auth: DefaultAzureCredential. Run `az login` once first.

Usage:
    python scripts/run_ml_notebooks_pipeline.py
    python scripts/run_ml_notebooks_pipeline.py --wait-minutes 90
    python scripts/run_ml_notebooks_pipeline.py --workspace-id <guid>
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from azure.identity import DefaultAzureCredential

ROOT = Path(__file__).resolve().parent.parent
TARGET_FILE = ROOT / "deployments" / "config" / "deployment.target.json"

FABRIC = "https://api.fabric.microsoft.com/v1"
SCOPE = "https://api.fabric.microsoft.com/.default"


# Singleton pooled Session -- on Windows, opening fresh sockets for every
# POST/GET against api.fabric.microsoft.com quickly exhausts ephemeral
# ports (WinError 10048) when GlobalSecureAccessClient is active. A
# single keep-alive Session + retry-with-backoff fixes this -- the same
# pattern used by scripts/publish_fabric_notebooks.py.
def _make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=5, backoff_factor=2.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST", "DELETE"]),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=retry)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


SESSION = _make_session()

# Run-order DAG. Each phase is a list of notebook displayName values that
# can run in parallel. Phases execute strictly in order; phase N+1 starts
# only after every notebook in phase N reports a terminal SUCCESS state.
PHASES: list[list[str]] = [
    # Phase A -- designs (training). All three are independent at train time.
    [
        "01_ml_design_risk_classifier",
        "02_ml_design_action_recommender",
        "03_ml_design_demand_forecast",
    ],
    # Phase B -- predictions for risk + action. Each reads the registry
    # entry written by its paired design notebook in phase A.
    [
        "04_ml_prediction_risk_classifier",
        "05_ml_prediction_action_recommender",
    ],
    # Phase C -- demand-forecast prediction. Runs alone last because it
    # rebuilds ml.pred_shortage_insights by joining ml.pred_shortage_risk
    # (written by 04) + ml.pred_action_recommendation (written by 05).
    [
        "06_ml_prediction_demand_forecast",
    ],
]

TERMINAL_OK = {"completed", "deduped"}
TERMINAL_FAIL = {"failed", "cancelled", "canceled"}


def _token() -> str:
    return DefaultAzureCredential(
        exclude_interactive_browser_credential=False
    ).get_token(SCOPE).token


def _list_notebooks(workspace_id: str, token: str) -> dict[str, str]:
    """Return displayName -> notebookId for every notebook in the workspace."""
    out: dict[str, str] = {}
    url = f"{FABRIC}/workspaces/{workspace_id}/notebooks"
    H = {"Authorization": f"Bearer {token}"}
    while url:
        r = SESSION.get(url, headers=H, timeout=60)
        r.raise_for_status()
        body = r.json() or {}
        for it in body.get("value", []) or []:
            out[it["displayName"]] = it["id"]
        url = body.get("continuationUri")
    return out


def _start(workspace_id: str, notebook_id: str, token: str) -> str:
    """POST /jobs/instances?jobType=RunNotebook. Return the Location URL."""
    url = (
        f"{FABRIC}/workspaces/{workspace_id}/items/{notebook_id}"
        f"/jobs/instances?jobType=RunNotebook"
    )
    r = SESSION.post(
        url, headers={"Authorization": f"Bearer {token}"}, timeout=60
    )
    if r.status_code not in (200, 201, 202):
        raise RuntimeError(
            f"start notebook {notebook_id} failed {r.status_code}: {r.text[:400]}"
        )
    loc = r.headers.get("Location") or ""
    if not loc:
        raise RuntimeError(
            f"start notebook {notebook_id}: no Location header (body={r.text[:200]})"
        )
    return loc


def _poll_once(location: str, token: str) -> tuple[str, dict]:
    """One poll. Returns (status_lower, body_dict)."""
    r = SESSION.get(
        location, headers={"Authorization": f"Bearer {token}"}, timeout=30
    )
    if r.status_code == 200:
        body = r.json() or {}
        return (body.get("status") or "").lower(), body
    if r.status_code in (401, 403):
        return "auth", {}
    if r.status_code >= 500:
        return "transient", {}
    # 404 or other unexpected -- bubble up as failure
    return "error", {"http_status": r.status_code, "body": r.text[:400]}


def _run_phase(
    workspace_id: str,
    nb_ids: list[tuple[str, str]],  # list of (displayName, notebookId)
    token: str,
    wait_minutes: int,
    poll_seconds: int = 15,
) -> dict[str, dict]:
    """Start every notebook in `nb_ids` in parallel and poll until all
    reach a terminal state. Returns displayName -> last-body dict.
    Raises RuntimeError on the first terminal failure (after all in-flight
    notebooks have been polled at least once -- we don't preemptively
    cancel siblings)."""
    # Launch every notebook concurrently via a small thread pool so the
    # POSTs hit Fabric near-simultaneously (instead of serially one after
    # another, which would otherwise give the first notebook a head start).
    pending: dict[str, str] = {}  # displayName -> Location URL
    with ThreadPoolExecutor(max_workers=len(nb_ids)) as ex:
        fut_to_name = {
            ex.submit(_start, workspace_id, nb_id, token): name
            for name, nb_id in nb_ids
        }
        for fut in as_completed(fut_to_name):
            name = fut_to_name[fut]
            loc = fut.result()
            pending[name] = loc
            print(f"[run-pl]   STARTED  {name}")
            print(f"[run-pl]            -> {loc}")

    deadline = time.time() + wait_minutes * 60
    finished: dict[str, dict] = {}
    failures: dict[str, dict] = {}
    last_status: dict[str, str] = {n: "" for n in pending}

    while pending and time.time() < deadline:
        # Poll all in-flight notebooks once per loop. Use a small thread
        # pool so the GETs happen concurrently (each GET can take 1-2s
        # against Fabric's job-instance endpoint).
        with ThreadPoolExecutor(max_workers=max(1, len(pending))) as ex:
            fut_to_name = {
                ex.submit(_poll_once, loc, token): name
                for name, loc in pending.items()
            }
            results: dict[str, tuple[str, dict]] = {}
            for fut in as_completed(fut_to_name):
                results[fut_to_name[fut]] = fut.result()

        for name, (status, body) in results.items():
            if status == "auth":
                # Token refresh on next loop
                continue
            if status == "transient":
                continue
            if status and status != last_status.get(name):
                ts = time.strftime("%H:%M:%S")
                print(f"[run-pl]   {ts}  {name:42s} status={status}")
                last_status[name] = status
            if status in TERMINAL_OK:
                finished[name] = body
                pending.pop(name, None)
            elif status in TERMINAL_FAIL or status == "error":
                failures[name] = body
                pending.pop(name, None)

        if not pending:
            break
        # Refresh token mid-flight if it's been a while -- the Fabric token
        # is good for ~60 min; this loop can run that long for big jobs.
        if int(time.time()) % 600 < poll_seconds:
            try:
                token = _token()
            except Exception:  # noqa: BLE001
                pass
        time.sleep(poll_seconds)

    if pending:
        raise TimeoutError(
            f"phase did not finish within {wait_minutes} min; "
            f"still pending: {list(pending)}"
        )
    if failures:
        for n, b in failures.items():
            print(f"[run-pl]   FAILURE  {n}: {json.dumps(b)[:600]}")
        raise RuntimeError(
            f"phase had {len(failures)} failure(s): {list(failures)}"
        )
    return finished


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace-id", default=None)
    ap.add_argument("--wait-minutes", type=int, default=60,
                    help="Per-phase timeout in minutes (default 60).")
    ap.add_argument("--poll-seconds", type=int, default=15,
                    help="Polling interval per phase (default 15s).")
    ap.add_argument("--only-phase", type=int, default=None,
                    help="Run only one phase (1-based): 1=designs, 2=risk+action preds, 3=forecast.")
    ap.add_argument("--skip", default="",
                    help="Comma-separated notebook names to skip "
                         "(useful when re-running after a partial failure). "
                         "Example: --skip 01_ml_design_risk_classifier,03_ml_design_demand_forecast")
    args = ap.parse_args()
    skip_set = {s.strip() for s in args.skip.split(",") if s.strip()}

    tgt = json.loads(TARGET_FILE.read_text(encoding="utf-8"))
    workspace_id = args.workspace_id or tgt["workspaceId"]

    print(f"[run-pl] workspace={workspace_id}")
    print("[run-pl] acquiring Fabric token...")
    token = _token()
    name_to_id = _list_notebooks(workspace_id, token)
    print(f"[run-pl] {len(name_to_id)} notebooks resolved in workspace")

    # Resolve every notebook upfront -- fail fast if anything is missing.
    resolved: list[list[tuple[str, str]]] = []
    missing: list[str] = []
    for phase in PHASES:
        ph: list[tuple[str, str]] = []
        for nb_name in phase:
            if nb_name in skip_set:
                print(f"[run-pl] SKIP {nb_name} (--skip)")
                continue
            nb_id = name_to_id.get(nb_name)
            if not nb_id:
                missing.append(nb_name)
            else:
                ph.append((nb_name, nb_id))
        resolved.append(ph)
    if missing:
        print(f"[run-pl] ERROR: missing notebooks in workspace: {missing}",
              file=sys.stderr)
        return 2

    overall_start = time.time()
    for i, ph in enumerate(resolved, start=1):
        if args.only_phase and args.only_phase != i:
            print(f"[run-pl] === Phase {i} skipped (--only-phase={args.only_phase}) ===")
            continue
        if not ph:
            print(f"[run-pl] === Phase {i} empty after --skip, nothing to run ===")
            continue
        names = [n for n, _ in ph]
        print(f"\n[run-pl] === Phase {i} (parallel x{len(ph)}): {names} ===")
        t0 = time.time()
        _run_phase(workspace_id, ph, token, args.wait_minutes, args.poll_seconds)
        dt = time.time() - t0
        print(f"[run-pl] === Phase {i} OK in {dt:,.0f}s ===")

    total = time.time() - overall_start
    print(f"\n[run-pl] PIPELINE OK in {total:,.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
