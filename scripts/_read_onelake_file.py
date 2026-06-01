"""Read the design smoke breadcrumb file via OneLake DFS.

The notebook writes Files/_diagnostics/design_smoke.json after every
checkpoint. Whichever step is LAST in the steps array is the last one
that completed before the session died.
"""
import json, sys
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from azure.identity import DefaultAzureCredential

WS  = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
LH  = "d487748c-006e-4945-a2ac-9ddb26c999f1"
LH_NAME = "lh_part_shortages_v2"
REL = sys.argv[1] if len(sys.argv) > 1 else "_diagnostics/design_smoke.json"

s = requests.Session()
s.mount("https://", HTTPAdapter(pool_connections=1, pool_maxsize=2,
        max_retries=Retry(total=5, backoff_factor=3.0)))

cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
tok = cred.get_token("https://storage.azure.com/.default").token
H = {"Authorization": f"Bearer {tok}"}

# DFS read uses adls Gen2 (onelake.dfs.fabric.microsoft.com)
url = f"https://onelake.dfs.fabric.microsoft.com/{WS}/{LH}/Files/{REL}"
r = s.get(url, headers=H, timeout=60)
print("STATUS:", r.status_code, "len:", len(r.content))
if r.status_code == 200:
    try:
        body = json.loads(r.content.decode("utf-8"))
        print(json.dumps(body, indent=2))
    except Exception as e:
        print("not json:", e)
        print(r.text[:3000])
else:
    print(r.text[:500])
