"""
Publish ML notebooks to Microsoft Fabric using the canonical Git-integration
format (`notebook-content.py` + `.platform`).

What this script does:
  1) Reads the 6 task-split `.fabric.py` notebooks under `fabric/notebooks/`
     (01_*_design_*, 02_*_design_*, 03_*_design_*, 04_*_prediction_*,
     05_*_prediction_*, 06_*_prediction_*). These files ARE the canonical
     Fabric notebook source (`# CELL ********************`,
     `# MARKDOWN ********************`, and `# METADATA ********************`
     markers) -- the same format Fabric round-trips via Git integration.
  2) Strips any pre-existing notebook-level lakehouse metadata header and
     re-injects fresh `default_lakehouse{,_name,_workspace_id}` values from
     `deployments/config/deployment.target.json` so the published notebook
     always points at the deploy target.
  3) Builds a minimal `.platform` JSON descriptor.
  4) POSTs (create) or POSTs `/updateDefinition` (update) via Fabric REST,
     wrapped in `InlineBase64` parts.
  5) Deletes legacy notebooks superseded by this 6-notebook layout (the
     two prior monoliths `ml_design_pipeline` + `ml_prediction_pipeline`
     and the original 4 per-task notebooks).

Why this format:
  The `.fabric.py` source format renders correctly in Fabric's notebook
  browser and is exactly what Fabric writes back under Git integration. The
  legacy `.ipynb` upload path was opaque to Fabric's renderer in some
  workspace+capacity configurations -- cells rendered blank even though the
  JSON was valid. We dropped `.ipynb` as a source artifact entirely; the
  canonical form is documented at
  https://learn.microsoft.com/fabric/cicd/git-integration/source-code-format

Auth:
  Uses `DefaultAzureCredential` for `https://api.fabric.microsoft.com/.default`.
  Run `az login` once before invoking this script.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from azure.identity import DefaultAzureCredential

ROOT = Path(__file__).resolve().parent.parent
TARGET_FILE = ROOT / "deployments" / "config" / "deployment.target.json"
NB_DIR = ROOT / "fabric" / "notebooks"

NOTEBOOKS_TO_PUBLISH = [
    # Numeric prefix = run order across all 6 notebooks.
    # 01-03: design (training) -- each task is independent at train time, but
    #        the conceptual narrative is risk -> action -> forecast.
    # 04-06: prediction (scoring) -- 06 MUST run last because the demand-
    #        forecast prediction notebook joins the other two pred_* tables
    #        to rebuild `ml.pred_shortage_insights`.
    ("01_ml_design_risk_classifier",       NB_DIR / "01_ml_design_risk_classifier.fabric.py"),
    ("02_ml_design_action_recommender",    NB_DIR / "02_ml_design_action_recommender.fabric.py"),
    ("03_ml_design_demand_forecast",       NB_DIR / "03_ml_design_demand_forecast.fabric.py"),
    ("04_ml_prediction_risk_classifier",   NB_DIR / "04_ml_prediction_risk_classifier.fabric.py"),
    ("05_ml_prediction_action_recommender", NB_DIR / "05_ml_prediction_action_recommender.fabric.py"),
    ("06_ml_prediction_demand_forecast",   NB_DIR / "06_ml_prediction_demand_forecast.fabric.py"),
]

# Legacy notebooks superseded by the 01-06 task-split layout.
# These are deleted by hardcoded GUID (oldest generation) or by display
# name (recent `ml_design_pipeline` + `ml_prediction_pipeline` monoliths
# whose GUIDs vary per workspace).
LEGACY_NOTEBOOK_IDS = {
    "01_forecasting_pipeline": "8597aa3b-eb9b-4d25-b2cd-7cc092a93390",
    "02_risk_classification_pipeline": "727503c1-2f53-4fb7-8e50-20fe41b1a3fb",
    "03_action_recommender_pipeline": "6cd824d3-1f12-4106-a9eb-616bafb903f9",
    "demo_load_mock_data_to_lakehouse_tables": "6c8b1580-0d1e-4166-bd78-008e85ba8543",
}

# Legacy display names to delete (resolved by name lookup at publish time).
LEGACY_NOTEBOOK_NAMES = (
    "ml_design_pipeline",
    "ml_prediction_pipeline",
    # Old smoke notebooks now archived under fabric/notebooks/archive/.
    "ml_design_smoke",
    "ml_smoke_test",
)

FABRIC_API = "https://api.fabric.microsoft.com/v1"

# Task -> (design notebook, prediction notebook). Used by --tasks for
# multi-select deployment by ML problem.
TASK_TO_NOTEBOOKS = {
    "classification": (
        "01_ml_design_risk_classifier",
        "04_ml_prediction_risk_classifier",
    ),
    "recommender": (
        "02_ml_design_action_recommender",
        "05_ml_prediction_action_recommender",
    ),
    "forecast": (
        "03_ml_design_demand_forecast",
        "06_ml_prediction_demand_forecast",
    ),
}


def _make_session() -> requests.Session:
    """Build a connection-pooled Session.

    On Windows, opening many ephemeral sockets to api.fabric.microsoft.com
    is risky when GlobalSecureAccessClient already holds most ephemeral
    ports. A single Session reuses keep-alive connections + applies retry
    with backoff on 429/5xx.
    """
    s = requests.Session()
    retry = Retry(
        total=5, backoff_factor=2.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST", "DELETE"]),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8, max_retries=retry)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


SESSION = _make_session()


# ---------------------------------------------------------------------------
# Canonical .fabric.py source loader (strip + re-inject lakehouse header)
# ---------------------------------------------------------------------------

def _platform_json(display_name: str) -> str:
    return json.dumps(
        {
            "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
            "metadata": {
                "type": "Notebook",
                "displayName": display_name,
            },
            "config": {
                "version": "2.0",
                "logicalId": "00000000-0000-0000-0000-000000000000",
            },
        },
        indent=2,
    )


def _meta_block_v2(payload: dict) -> str:
    """Render a `# META { ... }` block where each line of the JSON is
    prefixed with `# META `. This is the Fabric Git-integration source
    format -- the parser is strict about the prefix."""
    raw = json.dumps(payload, indent=2)
    return "".join(f"# META {line}\n" for line in raw.splitlines())


def _load_fabric_py(src_path: Path, lakehouse_id: str,
                    lakehouse_name: str, workspace_id: str) -> str:
    """Read a canonical `.fabric.py` source file, strip any pre-existing
    notebook-level lakehouse metadata header, and re-inject a fresh header
    pointing at the current deploy target. The cell-level
    `# METADATA ********************` blocks (one per cell) are preserved
    untouched.
    """
    raw = src_path.read_text(encoding="utf-8")

    # Find the first `# CELL ` or `# MARKDOWN ` marker -- everything before
    # it is the notebook-level header (the leading `# Fabric notebook source`
    # banner + the kernel/lakehouse `# METADATA` block). We discard it and
    # rebuild from scratch so workspace/lakehouse IDs stay current.
    body_start = len(raw)
    for marker in ("# CELL ********************", "# MARKDOWN ********************"):
        idx = raw.find(marker)
        if idx != -1 and idx < body_start:
            body_start = idx
    if body_start == len(raw):
        raise RuntimeError(
            f"{src_path} has no `# CELL` or `# MARKDOWN` markers; "
            "is this a valid Fabric notebook-content.py source?")
    body = raw[body_start:]

    # Build a fresh notebook-level header.
    nb_meta = {
        "kernel_info": {"name": "synapse_pyspark"},
        "dependencies": {
            "lakehouse": {
                "default_lakehouse":              lakehouse_id,
                "default_lakehouse_name":         lakehouse_name,
                "default_lakehouse_workspace_id": workspace_id,
            }
        },
    }
    header = (
        "# Fabric notebook source\n\n"
        "# METADATA ********************\n\n"
        + _meta_block_v2(nb_meta)
        + "\n"
    )
    return header + body


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


# ---------------------------------------------------------------------------
# Fabric REST helpers
# ---------------------------------------------------------------------------

def _get_token() -> str:
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    return cred.get_token("https://api.fabric.microsoft.com/.default").token


def _list_notebooks(workspace_id: str, token: str) -> list[dict]:
    url = f"{FABRIC_API}/workspaces/{workspace_id}/notebooks"
    H = {"Authorization": f"Bearer {token}"}
    items: list[dict] = []
    while url:
        r = SESSION.get(url, headers=H, timeout=60)
        r.raise_for_status()
        body = r.json()
        items.extend(body.get("value", []))
        url = body.get("continuationUri")
    return items


def _poll_lro(headers: dict, location: str, *, retry_after: float = 5.0,
              max_wait_s: float = 600.0) -> None:
    """Poll long-running-operation Location URL until terminal state."""
    if not location:
        return
    deadline = time.time() + max_wait_s
    while time.time() < deadline:
        r = SESSION.get(location, headers=headers, timeout=60)
        if r.status_code in (200, 201):
            try:
                body = r.json()
            except Exception:
                body = {}
            status = (body.get("status") or "").lower()
            if status in ("succeeded", "completed", ""):
                return
            if status in ("failed", "cancelled", "canceled"):
                raise RuntimeError(f"Fabric LRO failed: {body}")
        elif r.status_code == 202:
            pass
        else:
            r.raise_for_status()
        time.sleep(retry_after)
    raise TimeoutError(f"Fabric LRO did not complete within {max_wait_s}s")


def _create_notebook(workspace_id: str, display_name: str,
                    nb_py_b64: str, platform_b64: str, token: str) -> str:
    url = f"{FABRIC_API}/workspaces/{workspace_id}/notebooks"
    H = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    body = {
        "displayName": display_name,
        "definition": {
            "parts": [
                {"path": ".platform", "payload": platform_b64, "payloadType": "InlineBase64"},
                {"path": "notebook-content.py", "payload": nb_py_b64, "payloadType": "InlineBase64"},
            ],
        },
    }
    # Retry on 409 ItemDisplayNameNotAvailableYet (name in cooldown from
    # a previous failed validation - usually clears in 30-120 seconds).
    last_err: str | None = None
    for attempt in range(1, 8):
        r = SESSION.post(url, headers=H, json=body, timeout=120)
        if r.status_code in (201,):
            return r.json()["id"]
        if r.status_code == 202:
            loc = r.headers.get("Location")
            _poll_lro({"Authorization": f"Bearer {token}"}, loc)
            items = _list_notebooks(workspace_id, token)
            for it in items:
                if it.get("displayName") == display_name:
                    return it["id"]
            raise RuntimeError(f"created {display_name!r} but couldn't resolve id")
        if r.status_code == 409 and "NotAvailableYet" in r.text:
            wait = 30 * attempt
            print(f"[publish-nb]   409 name-cooldown, sleeping {wait}s (attempt {attempt})")
            time.sleep(wait)
            last_err = r.text
            continue
        raise RuntimeError(f"create failed {r.status_code} {r.text[:600]}")
    raise RuntimeError(f"create kept failing with NotAvailableYet: {last_err}")


def _update_notebook(workspace_id: str, notebook_id: str,
                    nb_py_b64: str, platform_b64: str, token: str) -> None:
    url = f"{FABRIC_API}/workspaces/{workspace_id}/notebooks/{notebook_id}/updateDefinition"
    H = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    body = {
        "definition": {
            "parts": [
                {"path": ".platform", "payload": platform_b64, "payloadType": "InlineBase64"},
                {"path": "notebook-content.py", "payload": nb_py_b64, "payloadType": "InlineBase64"},
            ],
        }
    }
    r = SESSION.post(url, headers=H, json=body, timeout=120)
    if r.status_code in (200,):
        return
    if r.status_code == 202:
        loc = r.headers.get("Location")
        _poll_lro({"Authorization": f"Bearer {token}"}, loc)
        return
    raise RuntimeError(f"update failed {r.status_code} {r.text[:600]}")


def _delete_notebook(workspace_id: str, notebook_id: str, token: str) -> bool:
    url = f"{FABRIC_API}/workspaces/{workspace_id}/notebooks/{notebook_id}"
    H = {"Authorization": f"Bearer {token}"}
    r = SESSION.delete(url, headers=H, timeout=60)
    if r.status_code in (200, 204):
        return True
    if r.status_code == 404:
        return False
    raise RuntimeError(f"delete {notebook_id} failed {r.status_code} {r.text[:300]}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace-id", default=None)
    ap.add_argument("--lakehouse-id", default=None)
    ap.add_argument("--lakehouse-name", default=None)
    ap.add_argument("--skip-delete-legacy", action="store_true",
                    help="Don't delete the 4 superseded notebooks")
    ap.add_argument("--only", default="",
                    help="Comma-separated displayName(s) to publish (skip the rest). "
                         "Implies --skip-delete-legacy. Example: "
                         "--only 02_ml_design_action_recommender,05_ml_prediction_action_recommender")
    ap.add_argument("--tasks", default="",
                    help="Comma-separated ML task(s) to publish. Multi-select from "
                         "{classification, recommender, forecast}. Each task publishes "
                         "its 2 notebooks (design + prediction). Combinable with --only "
                         "(union). Implies --skip-delete-legacy. Example: "
                         "--tasks forecast,classification")
    ap.add_argument("--dry-run", action="store_true",
                    help="Load + re-inject .fabric.py headers on disk only; no REST calls")
    args = ap.parse_args()
    only_set = {s.strip() for s in args.only.split(",") if s.strip()}
    task_set = {s.strip().lower() for s in args.tasks.split(",") if s.strip()}
    if task_set:
        unknown = task_set - set(TASK_TO_NOTEBOOKS)
        if unknown:
            raise SystemExit(
                f"[publish-nb] unknown --tasks values: {sorted(unknown)}; "
                f"choose from {sorted(TASK_TO_NOTEBOOKS)}"
            )
        for t in task_set:
            only_set.update(TASK_TO_NOTEBOOKS[t])
    if only_set:
        args.skip_delete_legacy = True
        print(f"[publish-nb] filter: {sorted(only_set)}")

    tgt = json.loads(TARGET_FILE.read_text(encoding="utf-8"))
    workspace_id = args.workspace_id or tgt["workspaceId"]
    lakehouse_id = args.lakehouse_id or tgt["fabricItems"]["lakehouseId"]
    lakehouse_name = args.lakehouse_name or tgt["fabricItems"]["lakehouse"]

    print(f"[publish-nb] workspace={workspace_id}")
    print(f"[publish-nb] lakehouse={lakehouse_name} ({lakehouse_id})")

    # Load both canonical .fabric.py files and re-inject fresh notebook-
    # level lakehouse metadata pointing at the current deploy target.
    conversions: list[tuple[str, str]] = []
    for display, path in NOTEBOOKS_TO_PUBLISH:
        if only_set and display not in only_set:
            continue
        if not path.exists():
            raise FileNotFoundError(path)
        py_src = _load_fabric_py(path, lakehouse_id, lakehouse_name, workspace_id)
        if not args.dry_run:
            # Persist the re-injected header back to disk so the on-disk
            # source matches what was published (helps Git diffs stay clean).
            path.write_text(py_src, encoding="utf-8")
        print(f"[publish-nb] loaded {path.name} ({len(py_src):,} chars)")
        conversions.append((display, py_src))

    if args.dry_run:
        print("[publish-nb] dry-run: skipping REST publish")
        return 0

    print("[publish-nb] acquiring Fabric token...")
    token = _get_token()
    existing = _list_notebooks(workspace_id, token)
    by_name = {it["displayName"]: it["id"] for it in existing}
    print(f"[publish-nb] {len(existing)} existing notebooks in workspace")

    # Publish / update.
    for display, py_src in conversions:
        nb_b64 = _b64(py_src)
        pl_b64 = _b64(_platform_json(display))
        if display in by_name:
            nb_id = by_name[display]
            print(f"[publish-nb] UPDATE {display}  (id={nb_id})")
            _update_notebook(workspace_id, nb_id, nb_b64, pl_b64, token)
        else:
            print(f"[publish-nb] CREATE {display}")
            nb_id = _create_notebook(workspace_id, display, nb_b64, pl_b64, token)
            by_name[display] = nb_id
            print(f"[publish-nb]   -> id={nb_id}")

    # Delete legacy notebooks.
    if not args.skip_delete_legacy:
        for name, legacy_id in LEGACY_NOTEBOOK_IDS.items():
            print(f"[publish-nb] DELETE legacy {name}  (id={legacy_id})")
            try:
                gone = _delete_notebook(workspace_id, legacy_id, token)
                print(f"[publish-nb]   -> {'deleted' if gone else 'already absent'}")
            except Exception as exc:  # noqa: BLE001
                print(f"[publish-nb]   -> WARN {exc}")
        # Resolve legacy display names against the live workspace (GUIDs
        # vary by environment, so look them up before deleting).
        for legacy_name in LEGACY_NOTEBOOK_NAMES:
            legacy_id = by_name.get(legacy_name)
            if not legacy_id:
                print(f"[publish-nb] DELETE legacy {legacy_name}  -> not in workspace")
                continue
            print(f"[publish-nb] DELETE legacy {legacy_name}  (id={legacy_id})")
            try:
                gone = _delete_notebook(workspace_id, legacy_id, token)
                print(f"[publish-nb]   -> {'deleted' if gone else 'already absent'}")
            except Exception as exc:  # noqa: BLE001
                print(f"[publish-nb]   -> WARN {exc}")

    print("[publish-nb] done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
