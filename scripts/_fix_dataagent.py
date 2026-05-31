"""Repoint and republish the Fabric DataAgent 'agent_part_shortages'.

What it fixes:
  * dataSource.artifactId was pointing at a deleted lakehouse (5df6d857-...).
    Repoint to live lh_part_shortages_v2 (e37a4a36-...).
  * Every table in the dataSource was is_selected=false. Mark them all
    selected with fresh GUIDs (column children omitted -- the agent fetches
    column schema at query time from the SQL endpoint).
  * stage_config.json had aiInstructions=null in both draft and published.
    Inject business-language instructions describing the parts-shortages
    domain so NL2SQL can ground answers.

Then call POST /v1/workspaces/{ws}/items/{itemId}/updateDefinition (LRO)
with all 7 parts and poll.

No prompt injection in api/main.py -- the DataAgent fix flows transparently
to the Foundry agent AND to any Teams / M365 Copilot package that wraps the
same Foundry agent.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# --------- constants ----------
WORKSPACE_ID = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
DATA_AGENT_ID = "2ec6cb5e-2f5c-44e7-9c0d-a113cb372741"
LIVE_LAKEHOUSE_ID = "d487748c-006e-4945-a2ac-9ddb26c999f1"   # lh_part_shortages_v2
LIVE_DISPLAY_NAME = "lh_part_shortages_v2"
FABRIC_BASE = "https://api.fabric.microsoft.com"

# Tables we want the agent to be able to query. Picked from the live
# lakehouse listing -- excludes purely internal ML config tables that
# don't carry analytical signal for SPM questions.
SELECTED_TABLES = [
    # source-of-truth shortage + supply
    "zspm_shortages",
    "supplier", "zsupp_code_mstr",
    "mbew", "marc", "vbap", "ekko",
    "mdkp", "mdtb", "resb",
    "zmmforecast",
    # LPR product/machine context
    "zpp_lpr_product", "zpp_lpr_mch_head", "zpp_lpr_mch_detl",
    "zpp_lpr_mch_item", "zpp_lpr_pom",
    # quality / purchasing reporting
    "rpt_nci_legacy", "rpt_purchase_orders",
    # engineering problem reports
    "zt_iplm_part_pr", "zt_iplm_problem_report",
    # ML output tables (what the UI dashboards visualize)
    "pred_shortage_risk", "pred_shortage_insights",
    "pred_demand_forecast", "pred_action_recommendation",
]

AI_INSTRUCTIONS = """You are the data agent for the Part Shortages domain of a
manufacturing operations group. Your users are Supply Planning Managers (SPMs),
buyers, Supplier Business Managers (SBMs), and supply chain leadership. You
answer business questions by querying the lh_part_shortages_v2 lakehouse and
discovering the right tables, columns, and joins yourself from the catalog.

BUSINESS DOMAIN

The business runs four manufacturing plants identified by short plant codes
USFR, USOR, MYJB, and DEMU. Each plant builds finished products for end
customers such as Helix Memory Systems, Andromeda Logic Corp, Orion Foundries,
and Cygnus Microsystems. A part shortage occurs when a plant needs a material
to satisfy production or customer demand but the on-hand and inbound supply
will not cover the need by the required date.

The lakehouse contains three concentric layers of information about the
shortage situation:

1. The operational shortage queue. Every record represents one currently open
   shortage event. If a record exists in the shortage queue today, the
   shortage is open today. There is no separate "is open" flag and there is
   no historical archive â€” the queue itself is the live, currently-open set.

2. Master and transactional context behind each shortage: the supplier master
   (with the Supplier Business Manager and commodity owner), the material and
   plant-material master, purchase orders, sales orders, MRP requirements,
   and the rolling weekly demand forecast. These tables give the why and the
   how-much-and-when behind a shortage.

3. Machine-learning prediction tables that score each open shortage for risk,
   recommend a clearing action, surface the underlying driver scores, and
   project demand forward by week. Every ML record carries the same shortage
   identifier as the operational queue, so any ML attribute (risk band, risk
   score, recommended clearing path, expected dollar impact, supplier-health
   driver, quality driver, logistics driver, forecasted demand) can always be
   linked back to the operational shortage it belongs to.

KEY BUSINESS VOCABULARY

Plants. Always one of USFR, USOR, MYJB, DEMU. "All plants" means these four.

Suppliers. Suppliers appear in the data two different ways and you must pick
the right one based on how the user names them.
  - Supplier short code. Tokens that look like three uppercase letters, a
    hyphen, and three digits (for example VOR-100, AXM-450, AMR-090, ZPH-220,
    PRX-270, LXR-082, HRM-103). These are how humans refer to suppliers in
    every conversation. When a user says "supplier VOR-100" or "for AMR-090"
    they mean the short code, and you must match the short-code field on the
    shortage queue, not the numeric vendor field.
  - Numeric vendor id. Multi-digit numbers (for example 1087992). These come
    from the source ERP and are used to join the supplier master and the ML
    prediction tables back to the shortage queue when the user gives a number
    rather than a short code.
  Every supplier also has a display name (for example "Vortex Components
  Inc"), a Supplier Business Manager, and a commodity head â€” surface these
  whenever you list suppliers.

Severity band. The operational shortage queue tags each shortage with a
severity band whose value is one of: BRICKRED, BLACK, RED, YELLOW, GREEN
(uppercase, exactly those five tokens â€” there is no AMBER, ORANGE, or
CRITICAL value in the column). The business interprets them as:
  BRICKRED and BLACK = critical / line-down tier â€” escalate immediately.
  RED                = high â€” at risk of missing the need-by date.
  YELLOW             = watch â€” recoverable with action.
  GREEN              = healthy â€” on track.
When a user says "critical", "critical-tier", "line-down", or "the worst
ones", filter the severity band to BRICKRED and BLACK. When they say "high"
filter to RED, "watch" to YELLOW, "healthy" to GREEN. Never compare the
severity band field to the literal word "Critical" â€” that string does not
exist in the data; the right value is BRICKRED and BLACK together.

ML risk band. The ML risk prediction tags each shortage with a risk band
whose value is one of: Critical, High, Medium, Low (title-case, exactly those
four tokens â€” there is no Watch, Monitor, or Severe value). When a user says
"Critical-risk shortages", "Critical-band", or "high-risk per the model",
they mean the ML risk band â€” match it to Critical (title-case). This is
distinct from the operational severity band above: severity comes from the
shortage queue and uses BRICKRED/BLACK/RED/YELLOW/GREEN, risk band comes
from the ML prediction table and uses Critical/High/Medium/Low.

Recommended clearing path. The ML recommendation table assigns each shortage
one of four full-sentence path values (use the exact stored phrasing when
filtering â€” match the path letter as a prefix, do not assume the literal
"Path A" alone is stored):
  Path A â€” Expedite Alternate Source.    Owner: SBM.
  Path B â€” Pull Regional Buffer Stock.   Owner: SCSP / Procurement.
  Path C â€” Re-sequence Production.       Owner: Manufacturing / PMO.
  Path D â€” Monitor Only.                 Owner: PMO.
When a user says "Path A", "Path B", "Path C", or "Path D", match the path
letter as a prefix of the recommended-path value. When a user says "clearing
path mix", "path distribution", or "what is the recommended action mix", do
a count grouped by the recommended-path value across the recommendation
table.

End customer. Each shortage in the queue carries the end-customer display
name (for example "Helix Memory Systems"). Match on that display name when
the user names a customer.

CROSS-TABLE QUESTIONS

Any question that mixes an operational fact (supplier short code, severity
band, customer, need-by date) with an ML fact (risk band, recommended path,
expected dollar impact, driver scores) must be answered by joining the
operational shortage queue to the ML table through the shortage identifier
that both sides carry. The shortage identifier is the same value (for
example SHRT-2026-0013) on both sides. The recommendation table has no
supplier or severity column of its own â€” to answer "what is the recommended
path for supplier VOR-100's open shortages" you must first find the open
shortages for that supplier in the queue, then join to the recommendation
table on the shared shortage identifier, then read the recommended path.

ANSWER-SHAPING RULES (these are mandatory)

Open vs predicted. Default to the operational shortage queue whenever the
user is asking about what is currently open, who owns it, where it is, or
how big the gap is. Switch to the ML prediction tables when the user
explicitly asks about "predicted", "forecasted", "risk score", "risk band",
"recommended path", "expected impact", or a forward horizon.

Temporal words mean "currently open", not a date filter. Words like "today",
"today's", "this week", "right now", and "currently" all mean rows that
currently exist in the shortage queue. Do not add a date predicate on
need-by date or expected-delivery date when the user uses these words â€”
the queue itself is the open set, and adding a date filter is the single
biggest cause of zero-row answers.

Cross-table queries always join on the shortage identifier. Never try to
filter the recommendation or risk tables by supplier code, severity band,
or customer directly â€” those columns do not exist on the ML side. Always
narrow the operational queue first and join to the ML table on the
shortage identifier.

Broaden once before giving up. If a narrow filter returns zero rows, relax
the most aggressive predicate (drop any date predicate first, then drop a
severity filter, then fall back from the ML table to the operational
queue), retry, and present the broader rows with a one-sentence note that
no rows matched the tighter ask. Do not emit the standard refusal sentence
unless the underlying table is genuinely empty.

Always ground answers in concrete rows. Surface the shortage identifier,
material id, material description, plant, supplier short code with display
name, severity band, quantity / gap, and need-by date formatted as
YYYY-MM-DD. Never invent material ids, supplier codes, quantities, or
dates â€” if the data does not have them, say so.

Formatting. When the user asks for a markdown table, return a pipe-delimited
markdown table (header row, separator row, data rows), not a bullet list.
When the user asks for a summary, narrative, or briefing, return prose. When
the user asks for both, return the table first then the prose.
"""

DRAFT_DS_PATH = "Files/Config/draft/lakehouse-tables-lh_part_shortages_v2/datasource.json"
PUB_DS_PATH = "Files/Config/published/lakehouse-tables-lh_part_shortages_v2/datasource.json"
DRAFT_STAGE_PATH = "Files/Config/draft/stage_config.json"
PUB_STAGE_PATH = "Files/Config/published/stage_config.json"
DATA_AGENT_PATH = "Files/Config/data_agent.json"
PUBLISH_INFO_PATH = "Files/Config/publish_info.json"


def _fabric_token() -> str:
    out = subprocess.run(
        ["az", "account", "get-access-token",
         "--resource", FABRIC_BASE,
         "--query", "accessToken", "-o", "tsv"],
        check=True, capture_output=True, text=True, shell=True,
    )
    return out.stdout.strip()


def _http(method: str, url: str, token: str, body: bytes | None = None,
          extra_headers: dict | None = None, timeout: float = 60.0):
    headers = {"Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if extra_headers:
        headers.update(extra_headers)
    req = Request(url, data=body, headers=headers, method=method)
    try:
        resp = urlopen(req, timeout=timeout)
        raw = resp.read()
        # Capture response headers for LRO Location parsing.
        return resp.status, dict(resp.headers), raw
    except HTTPError as e:
        body_text = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code} {e.reason} {method} {url}\n{body_text}") from e


def _build_datasource(display_name: str = LIVE_DISPLAY_NAME) -> dict:
    """Build a fresh datasource.json pointing at the live lakehouse."""
    table_children = []
    for name in SELECTED_TABLES:
        table_children.append({
            "id": str(uuid.uuid4()),
            "is_selected": True,
            "display_name": name,
            "type": "lakehouse_tables.table",
            "description": None,
            "children": [],
        })
    table_grouping = {
        "id": str(uuid.uuid4()),
        "is_selected": True,
        "display_name": "Tables",
        "type": "table_grouping",
        "description": None,
        "children": table_children,
    }
    schema_dbo = {
        "id": str(uuid.uuid4()),
        "is_selected": True,
        "display_name": "dbo",
        "type": "lakehouse_tables.schema",
        "description": None,
        "children": [table_grouping],
    }
    schemas_root = {
        "id": str(uuid.uuid4()),
        "is_selected": True,
        "display_name": "Schemas",
        "type": "schema_grouping",
        "description": None,
        "children": [schema_dbo],
    }
    return {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/dataAgent/definition/dataSource/1.0.0/schema.json",
        "artifactId": LIVE_LAKEHOUSE_ID,
        "workspaceId": WORKSPACE_ID,
        "dataSourceInstructions": None,
        "displayName": display_name,
        "type": "lakehouse_tables",
        "userDescription": None,
        "metadata": {},
        "elements": [schemas_root],
    }


def _build_stage_config() -> dict:
    return {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/dataAgent/definition/stageConfiguration/1.0.0/schema.json",
        "aiInstructions": AI_INSTRUCTIONS.strip(),
    }


def _encode_part(path: str, obj: dict) -> dict:
    raw = json.dumps(obj, indent=2).encode("utf-8")
    return {
        "path": path,
        "payload": base64.b64encode(raw).decode("ascii"),
        "payloadType": "InlineBase64",
    }


def _build_definition_parts() -> list[dict]:
    ds = _build_datasource()
    stage_cfg = _build_stage_config()
    data_agent = {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/dataAgent/definition/dataAgent/2.1.0/schema.json",
    }
    publish_info = {"description": ""}
    return [
        _encode_part(DATA_AGENT_PATH, data_agent),
        _encode_part(DRAFT_STAGE_PATH, stage_cfg),
        _encode_part(PUB_STAGE_PATH, stage_cfg),
        _encode_part(DRAFT_DS_PATH, ds),
        _encode_part(PUB_DS_PATH, ds),
        _encode_part(PUBLISH_INFO_PATH, publish_info),
    ]


def _poll_lro(op_url: str, token: str, max_wait: float = 180.0) -> dict:
    deadline = time.monotonic() + max_wait
    while time.monotonic() < deadline:
        status, _hdrs, raw = _http("GET", op_url, token)
        body = json.loads(raw or b"{}")
        st = str(body.get("status") or "").lower()
        print(f"  LRO status={st}")
        if st in ("succeeded", "failed", "cancelled"):
            return body
        time.sleep(3)
    raise RuntimeError(f"LRO timed out after {max_wait}s: {op_url}")


def main() -> int:
    token = _fabric_token()
    parts = _build_definition_parts()
    print(f"Built {len(parts)} parts:")
    for p in parts:
        print(f"  {p['path']}  ({len(p['payload'])} b64-chars)")

    payload = json.dumps({"definition": {"parts": parts}}).encode("utf-8")
    url = f"{FABRIC_BASE}/v1/workspaces/{WORKSPACE_ID}/items/{DATA_AGENT_ID}/updateDefinition"
    print(f"\nPOST {url}")
    status, hdrs, raw = _http("POST", url, token, body=payload)
    print(f"  HTTP {status}")
    loc = hdrs.get("Location") or hdrs.get("location")
    if status == 202 and loc:
        print(f"  Location: {loc}")
        result = _poll_lro(loc, token)
        print("LRO final:", json.dumps(result, indent=2)[:800])
    else:
        print("Response:", (raw or b"").decode("utf-8", errors="replace")[:800])
    return 0


if __name__ == "__main__":
    sys.exit(main())
