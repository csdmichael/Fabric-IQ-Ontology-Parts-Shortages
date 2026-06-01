"""Quick check: trigger a Fabric notebook via the documented
`/notebooks/{nbId}/jobs/execute/instances?jobType=RunNotebook` endpoint
(not the generic `/items/{id}/jobs/instances`) and fetch its exitValue
via the `?beta=true` GET form.

Update NBID below to a real notebook id from your workspace (e.g. the
id of `01_ml_design_risk_classifier` or any other published notebook).
The previous value pointed at the now-archived `ml_smoke_test` notebook
and will return 404.
"""
from __future__ import annotations
import json, sys, time
import requests
from azure.identity import DefaultAzureCredential

WS  = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
NBID = ""  # paste a real notebook id, e.g. for 01_ml_design_risk_classifier

cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
tok = cred.get_token("https://api.fabric.microsoft.com/.default").token
H = {"Authorization": f"Bearer {tok}"}

base = "https://api.fabric.microsoft.com/v1"
trig = f"{base}/workspaces/{WS}/notebooks/{NBID}/jobs/execute/instances?jobType=RunNotebook"
r = requests.post(trig, headers=H, timeout=60)
print("POST", trig, "->", r.status_code, r.text[:300])
loc = r.headers.get("Location") or ""
print("Location:", loc)
if r.status_code != 202: sys.exit(2)

# poll
deadline = time.time() + 360
last = ""
while time.time() < deadline:
    rr = requests.get(loc, headers=H, timeout=30)
    if rr.status_code != 200:
        print("poll", rr.status_code, rr.text[:200]); time.sleep(15); continue
    b = rr.json() or {}
    st = (b.get("status") or "").lower()
    if st != last:
        print(time.strftime("%H:%M:%S"), "status=", st)
        last = st
    if st in ("completed", "failed", "cancelled", "deduped"): break
    time.sleep(15)

print("FINAL:", json.dumps(b, indent=2)[:1500])

# Fetch exit value
job_id = loc.rsplit("/", 1)[-1]
beta = f"{base}/workspaces/{WS}/notebooks/{NBID}/jobs/execute/instances/{job_id}?beta=true"
rr = requests.get(beta, headers=H, timeout=30)
print("BETA", rr.status_code, rr.text[:3000])
