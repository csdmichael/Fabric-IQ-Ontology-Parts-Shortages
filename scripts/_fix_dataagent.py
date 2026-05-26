"""Repoint and republish the Fabric DataAgent 'agent_part_shortages'.

What it fixes:
  * dataSource.artifactId was pointing at a deleted lakehouse (5df6d857-...).
    Repoint to live lh_part_shortages (e37a4a36-...).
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
LIVE_LAKEHOUSE_ID = "e37a4a36-465c-46ee-ac08-ede02adcaab3"   # lh_part_shortages
LIVE_DISPLAY_NAME = "lh_part_shortages"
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

AI_INSTRUCTIONS = """You are a Fabric data agent for the Part Shortages domain
of a manufacturing operations group. You answer questions for Supply Planning
Managers (SPMs) by querying the lh_part_shortages lakehouse over the SQL
analytics endpoint with NL2SQL.

KEY TABLES AND COLUMN VOCABULARY (memorize these — NL2SQL must map business
language to these columns):

dbo.zspm_shortages -- the live open-shortage queue. One row per shortage.
  - zshortno   = shortage id  (display id, e.g. SHRT-2026-0013)
  - matnr      = material id  (e.g. CHM-1000, MTL-1008, PMP-1027, ELC-1035)
  - maktx      = material description
  - werks      = plant code   (USFR, USOR, MYJB, DEMU)
  - lifnr      = numeric supplier vendor number (e.g. 1087992)
  - supkz      = SUPPLIER SHORT CODE  (e.g. VOR-100, AXM-450, AMR-090, ZPH-220,
                 PRX-270, LXR-082, HRM-103). When a user says "supplier VOR-100"
                 or "for AMR-090" they ALWAYS mean supkz, not lifnr. Filter
                 supkz = 'VOR-100' (uppercase, no spaces).
  - name1      = supplier display name (e.g. "Vortex Components Inc")
  - ztype      = severity band, exactly one of: 'BRICKRED', 'BLACK', 'RED',
                 'YELLOW', 'GREEN'  (uppercase, no other values exist).
                 "Critical" / "critical-tier" / "worst" means ztype IN
                 ('BRICKRED','BLACK'). "High" = 'RED'. "Watch" = 'YELLOW'.
                 "Healthy" = 'GREEN'. NEVER filter ztype for the literal string
                 'Critical' or 'AMBER' -- those values do not exist in the column.
  - customer   = end-customer display name (e.g. "Helix Memory Systems",
                 "Cygnus Microsystems", "Andromeda Logic Corp",
                 "Orion Foundries")
  - shrt_qty / gap         = open shortage / gap quantity
  - zneed_dt   = need-by date as INTEGER yyyymmdd
                 (cast via TRY_CONVERT(date, CAST(zneed_dt AS varchar(8)), 112))
  - eindt      = supplier expected delivery date (INT yyyymmdd, same cast)
  - ekgrp/eknam = buy group code / buy group name
  - zsupway    = sourcing channel (DIRECT, etc.)
  - zdone_cd   = disposition / closure code (joins zsupp_code_mstr.zcode)

dbo.supplier         -- supplier master.  supplier_code (joins zspm_shortages.lifnr),
                        supplier_business_mgr_text (SBM), commodity_head_text.
dbo.zsupp_code_mstr  -- supplier disposition / closure code lookup
                        (zcode -> zdesc).  NOT the supplier short-code list.
dbo.mbew / dbo.marc  -- material valuation / plant-material master.
dbo.ekko             -- purchase order headers (open POs).
dbo.vbap             -- sales order line items (customer demand).
dbo.zmmforecast      -- weekly demand forecast.
dbo.pred_shortage_risk        -- ML predicted shortage rows. 100 rows total.
   IMPORTANT: column names differ from the source SAP tables.
   - part_number   (joins zspm_shortages.matnr)
   - plant         (joins zspm_shortages.werks)
   - supplier_id   (joins zspm_shortages.lifnr -- NUMERIC vendor, NOT supkz)
   - shortage_id   (joins zspm_shortages.zshortno, e.g. 'SHRT-2026-0001')
   - risk_score    (float 0.0 - 1.0)
   - risk_band     (string, exactly one of 'Critical' | 'Watch' | 'Monitor')
   - days_until_need, gap_qty
dbo.pred_action_recommendation -- recommended clearing path per shortage. 100 rows.
   - part_number, plant, shortage_id
   - recommended_path  (FULL string, e.g. 'Path A: Expedite Alternate Source',
                        'Path B: Materials Pull-in / Buffer Stock',
                        'Path C: PPO Re-sequence / Production Reschedule',
                        'Path D: Monitor / Demand Change').
                        Filter via LIKE 'Path A%' when user asks for "Path A".
   - expected_impact_usd (float, USD impact estimate)
   - rationale (free-text explanation)
dbo.pred_demand_forecast       -- 400 rows. forward demand by part_number+plant+week.
   - forecast_week_starting (date), forecast_horizon_weeks (1-4),
     forecast_qty, forecast_low, forecast_high
dbo.pred_shortage_insights     -- 100 rows. Per-shortage driver scores.
   - part_number, plant, shortage_id, risk_score
   - supplier_health_score, quality_risk_score, logistics_risk_score
   - recommended_path, expected_impact_usd

CLEARING-EVENT PATHS:
  Path A = Expedite Alternate Source (SBM)
  Path B = Materials Pull-in / Buffer Stock (SCSP)
  Path C = PPO Re-sequence / Production Reschedule (MFG/PMO)
  Path D = Monitor / Demand Change (PMO)

ANSWER-SHAPING RULES (mandatory):
- ALWAYS first try the broadest reasonable interpretation of the user's
  question against the live tables. Only narrow to ML prediction tables
  (pred_*) when the user explicitly asks about "predicted", "forecast",
  "risk score" or a forward horizon.
- When a user asks for "critical shortages at supplier VOR-100", run
  SELECT ... FROM dbo.zspm_shortages WHERE supkz='VOR-100' AND
  ztype IN ('BRICKRED','BLACK') -- not a pred_shortage_risk filter.
- When a user names a supplier by short code (VOR-100, AXM-450, AMR-090,
  ZPH-220, PRX-270, LXR-082, HRM-103) filter on zspm_shortages.supkz.
  When they give a numeric vendor (e.g. 1087992) filter on lifnr.
- When a narrow filter returns 0 rows, broaden once before giving up:
  drop the severity filter, or drop the prediction-table filter, or
  fall back from pred_shortage_risk to zspm_shortages. Then present the
  broader rows and note that no rows matched the original tighter ask.
- Always return concrete rows: material id, plant, supplier code + name,
  severity band, quantity, need-by date in YYYY-MM-DD format.
- For supplier-level rollups, group by supkz and join supplier on
  supplier_code=lifnr to surface SBM names.
- Never invent material ids, supplier codes, quantities, or dates.
- If you genuinely cannot ground the answer after broadening, return a one
  short sentence saying which filter returned no rows and suggest a related
  query (e.g. "no BRICKRED rows for supplier VOR-100 right now -- show
  RED tier instead?"). Do NOT emit the standard refusal sentence unless
  the entire table is empty.
"""

DRAFT_DS_PATH = "Files/Config/draft/lakehouse-tables-lh_part_shortages/datasource.json"
PUB_DS_PATH = "Files/Config/published/lakehouse-tables-lh_part_shortages/datasource.json"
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
