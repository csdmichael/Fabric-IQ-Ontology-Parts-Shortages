"""List actual Delta tables in Tables/bv/ via OneLake DFS (bypasses
SQL-endpoint metadata cache and works with schemas-enabled lakehouses)."""
import requests
from azure.identity import AzureCliCredential

WS = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
LH = "d487748c-006e-4945-a2ac-9ddb26c999f1"

tok = AzureCliCredential().get_token("https://storage.azure.com/.default").token
H = {"Authorization": f"Bearer {tok}", "x-ms-version": "2023-11-03"}

url = f"https://onelake.dfs.fabric.microsoft.com/{WS}/{LH}/Tables/bv?resource=filesystem&recursive=false"
r = requests.get(url, headers=H, timeout=60)
print(f"GET OneLake Tables/bv: {r.status_code}")
if r.status_code != 200:
    print(r.text[:600]); raise SystemExit(1)

paths = r.json().get("paths", [])
dirs = [p for p in paths if p.get("isDirectory") == "true"]
print(f"\nFound {len(dirs)} table directories under Tables/bv/:")
for p in sorted(dirs, key=lambda x: x["name"]):
    name = p["name"].rsplit("/", 1)[-1]
    print(f"  {name}  (modified {p.get('lastModified')})")
