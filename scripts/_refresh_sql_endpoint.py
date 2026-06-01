"""Trigger Fabric SQL endpoint metadata refresh for the lakehouse."""
import os, sys, requests, json, time
from azure.identity import DefaultAzureCredential

WS = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
LH = "d487748c-006e-4945-a2ac-9ddb26c999f1"

cred = DefaultAzureCredential()
tok = cred.get_token("https://api.fabric.microsoft.com/.default").token
hdrs = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}

# Find the lakehouse's SQL endpoint id
r = requests.get(
    f"https://api.fabric.microsoft.com/v1/workspaces/{WS}/lakehouses/{LH}",
    headers=hdrs, timeout=30,
)
print("lakehouse:", r.status_code)
if not r.ok:
    print(r.text); sys.exit(1)
lh = r.json()
sql_props = (lh.get("properties") or {}).get("sqlEndpointProperties") or {}
ep_id = sql_props.get("id")
print(f"  sql_endpoint_id = {ep_id}")

# Force a metadata sync on the SQL endpoint
url = f"https://api.fabric.microsoft.com/v1/workspaces/{WS}/sqlEndpoints/{ep_id}/refreshMetadata?preview=true"
r = requests.post(url, headers=hdrs, json={}, timeout=120)
print("refresh:", r.status_code, r.text[:500])
