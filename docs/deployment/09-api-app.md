# 09 — API App (FastAPI)

Builds and deploys the FastAPI service that fronts the Lakehouse, the
Foundry agents, Cosmos DB, OTP auth, and the admin/MLOps endpoints.
Targets the Linux App Service named in `azure.config.json → apps.api.name`
(default `fabriciq-shortages-api-b3`).

## Prerequisites

- `scripts/deploy/01_provision_infra.ps1` already created the API
  Web App, its plan, the runtime UAMI, and Cosmos DB.
- `scripts/deploy/02_bootstrap_identity.ps1` already created the
  Entra app registrations, granted RBAC, and published all needed
  GitHub repo secrets.
- Python 3.12 + `pip` available on the build machine (or use the
  GitHub Actions workflow path).
- `az login` already done; caller can deploy to the target App Service.

## Source folder

| Artifact | Path |
|---|---|
| API source (FastAPI) | [`api/`](../../api/) |
| Pinned requirements (vendored at build time) | [`api/requirements.txt`](../../api/requirements.txt) |
| Build/stage area (created by deploy) | `api-stage/`, output zip in `api-dist/` |
| Combined deploy launcher (API + UI via workflow 09) | [`scripts/deploy/03_deploy_application.ps1`](../../scripts/deploy/03_deploy_application.ps1) |
| Underlying GitHub workflow (CI path) | [`.github/workflows/04-dataflow-deploy-api.yml`](../../.github/workflows/04-dataflow-deploy-api.yml) |
| API smoke test | [`scripts/api_smoke_test.py`](../../scripts/api_smoke_test.py) |

## Script + parameters

### Preferred (CI path via GitHub Actions)

```powershell
powershell -NoProfile -File scripts\deploy\03_deploy_application.ps1
```

The script triggers workflow `09-dataflow-orchestrator.yml`, which
chains workflows: 03 (Fabric items) → 08 (data load) → 04 (API) →
02 (model train) → 05 (UI) → 06 (smoke) → 07 (Foundry agents).

Parameters:

| Parameter | Default | Notes |
|---|---|---|
| `-Local` | (off) | Skip GitHub Actions; build + Kudu-zipdeploy the API directly from your workstation. Required when GitHub Actions is unavailable. |
| `-ApiOnly` | (off, when supported) | Trigger only workflow 04. Use when patching the API without re-running the full chain. |
| `-RuntimeConfigPath` | `fabric/config/runtime.config.json` | Runtime overrides. |
| `-TargetConfigPath` | `deployments/config/deployment.target.json` | Target overrides. |

### Direct Kudu fallback (workstation; no GitHub)

If you must deploy from a workstation, follow the appendix in
[legacy-monolithic-guide.md](legacy-monolithic-guide.md) §Appendix A.1
(vendored CP312 manylinux_2_28 wheels + raw Kudu zipdeploy + clean=true).
The summary:

```powershell
$APIAPP = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).apps.api.name
# 1) Stage api/* into api-stage and vendor deps targeting Linux/CP312.
# 2) Build a POSIX-path zip (use System.IO.Compression.ZipArchive with -replace '\\','/').
# 3) Raw Kudu async zipdeploy with clean=true:
$TOKEN = az account get-access-token --resource https://management.azure.com --query accessToken -o tsv
curl.exe -X POST `
  -H "Authorization: Bearer $TOKEN" `
  -H "Content-Type: application/zip" `
  --data-binary "@api-dist\api-package.zip" `
  --max-time 300 `
  "https://$APIAPP.scm.azurewebsites.net/api/zipdeploy?isAsync=true&clean=true"
```

## Verification

```powershell
# Direct call (works only when API is publicly reachable — i.e. before component 04 ApplyDeny).
curl -sI https://<api>.azurewebsites.net/health

# Via UI proxy (works even after API is private-only).
curl -sI https://<ui>.azurewebsites.net/api/health

# Full smoke suite.
python scripts\api_smoke_test.py --base-url https://<ui>.azurewebsites.net
```

All checks should return `200`.

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `ImportError` / `GLIBC` failure on App Service start | Wheel built against newer GLIBC than App Service Linux supports | Re-vendor with `--platform manylinux_2_28_x86_64 --platform manylinux2014_x86_64 --platform any --python-version 3.12 --implementation cp --abi cp312 --only-binary=:all:`. |
| Stale files at wwwroot root after a new deploy | Zip extracted **on top of** prior layout | Always include `&clean=true` on the Kudu URL (or use the `-Local` script which does). |
| `400.0 BadRequest` from `/api/zipdeploy` with 16-byte body | Zip > 100 MB; IIS/ARR rejects | Use OneDeploy instead: `POST /api/publish?type=zip&async=true&clean=true&restart=true` (Kestrel, ~1 GB cap). |
| `az webapp deploy --async true` hangs ~11 min | Async flag still triggers sync warmup loop | Use the raw Kudu `curl` path above — returns HTTP 202 in seconds. |
| `502 Bad Gateway` immediately after deploy | Container failed to start | `az webapp log tail -n <api> -g <rg>`; common cause is `SCM_DO_BUILD_DURING_DEPLOYMENT=true` left enabled — set both `SCM_DO_BUILD_DURING_DEPLOYMENT=false` and `ENABLE_ORYX_BUILD=false`. |
