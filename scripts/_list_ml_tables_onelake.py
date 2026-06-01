"""List the ml schema directory on OneLake to see what tables exist."""
import os, sys, requests, json
from azure.identity import DefaultAzureCredential

WS = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
LH = "d487748c-006e-4945-a2ac-9ddb26c999f1"

cred = DefaultAzureCredential()
tok = cred.get_token("https://storage.azure.com/.default").token
hdrs = {"Authorization": f"Bearer {tok}"}

# list /Tables/ml
url = f"https://onelake.dfs.fabric.microsoft.com/{WS}?resource=filesystem&recursive=false&directory={LH}/Tables/ml"
r = requests.get(url, headers=hdrs, timeout=30)
print("STATUS:", r.status_code)
if r.ok:
    paths = r.json().get("paths", [])
    for p in paths:
        print(f"  {p.get('name')}  {'(dir)' if p.get('isDirectory') == 'true' else ''}")
else:
    print(r.text[:500])
