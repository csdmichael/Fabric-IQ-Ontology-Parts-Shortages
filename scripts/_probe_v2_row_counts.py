"""Quick row-count probe against the v2 lakehouse SQL endpoint."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pyodbc
from azure.identity import DefaultAzureCredential

cfg = json.loads(Path("deployments/config/deployment.target.json").read_text("utf-8-sig"))
srv = cfg["fabricItems"]["lakehouseSqlEndpoint"]
db = cfg["fabricItems"]["lakehouse"]
tok = DefaultAzureCredential().get_token("https://database.windows.net/.default").token.encode("utf-16-le")
ts = struct.pack(f"=I{len(tok)}s", len(tok), tok)
c = pyodbc.connect(
    f"Driver={{ODBC Driver 18 for SQL Server}};Server={srv},1433;Database={db};"
    "Encrypt=yes;TrustServerCertificate=no;",
    attrs_before={1256: ts},
)
cur = c.cursor()

queries: list[tuple[str, str]] = [
    ("ecc.zspm_shortages",         "SELECT COUNT(*) FROM ecc.zspm_shortages"),
    ("ecc.marc",                   "SELECT COUNT(*) FROM ecc.marc"),
    ("ecc.mbew",                   "SELECT COUNT(*) FROM ecc.mbew"),
    ("ecc.zmmforecast",            "SELECT COUNT(*) FROM ecc.zmmforecast"),
    ("mdm.supplier",               "SELECT COUNT(*) FROM mdm.supplier"),
    ("scm.rpt_purchase_orders",    "SELECT COUNT(*) FROM scm.rpt_purchase_orders"),
    ("quality.rpt_nci_legacy",     "SELECT COUNT(*) FROM quality.rpt_nci_legacy"),
    ("ml.pred_shortage_risk",      "SELECT COUNT(*) FROM ml.pred_shortage_risk"),
    ("ml.pred_action_recommendation", "SELECT COUNT(*) FROM ml.pred_action_recommendation"),
    ("ml.pred_demand_forecast",    "SELECT COUNT(*) FROM ml.pred_demand_forecast"),
    ("ml.pred_shortage_insights",  "SELECT COUNT(*) FROM ml.pred_shortage_insights"),
    ("ml.ml_model_registry",       "SELECT COUNT(*) FROM ml.ml_model_registry"),
    ("zspm OPEN",                  "SELECT COUNT(*) FROM ecc.zspm_shortages WHERE zdone_cd IS NULL OR zdone_cd = ''"),
    ("zspm ztype distinct",        "SELECT TOP 20 ztype, COUNT(*) AS n FROM ecc.zspm_shortages GROUP BY ztype ORDER BY n DESC"),
]

for label, q in queries:
    try:
        cur.execute(q)
        rows = cur.fetchall()
        if len(rows) == 1 and len(rows[0]) == 1:
            print(f"{label:<35}  {rows[0][0]:,}")
        else:
            print(f"{label}:")
            for r in rows:
                print(f"   {tuple(r)}")
    except Exception as exc:  # noqa: BLE001
        print(f"{label:<35}  ERR  {exc}")
