# 10 — UI App (Angular + Ionic + Express host)

Builds the Angular/Ionic SPA, packages it together with the Express
host (`server.js`), and deploys to the Linux App Service named in
`azure.config.json → apps.ui.name` (default `fabriciq-shortages-ui-b3`).

The Express host serves the static SPA **and** proxies `/api/*` to the
private API over Regional VNet Integration — keeping the UI public while
the API is locked down (component 04).

## Prerequisites

- `scripts/deploy/01_provision_infra.ps1` created the UI Web App + plan.
- `scripts/deploy/02_bootstrap_identity.ps1` published the Entra UI SPA
  app + redirects and the GitHub repo secrets.
- Component 09 (API) deployed and `/health` reachable through the UI proxy.
- Node 20 LTS available on the build machine (or use the GitHub Actions
  workflow path).

## Source folder

| Artifact | Path |
|---|---|
| SPA source (Angular + Ionic) | [`src/`](../../src/) |
| App Service runtime host (Express) | [`server.js`](../../server.js) |
| Angular workspace + targets | [`angular.json`](../../angular.json) |
| Package manifest + scripts | [`package.json`](../../package.json) |
| UI build/stage area (created by deploy) | `ui-dist/` |
| Workstation deploy helper | [`scripts/deploy_ui_kudu.ps1`](../../scripts/deploy_ui_kudu.ps1) |
| Combined deploy launcher (API + UI via workflow 09) | [`scripts/deploy/03_deploy_application.ps1`](../../scripts/deploy/03_deploy_application.ps1) |
| Underlying GitHub workflow (CI path) | [`.github/workflows/05-dataflow-deploy-ui.yml`](../../.github/workflows/05-dataflow-deploy-ui.yml) |

## Script + parameters

### Preferred (CI path via GitHub Actions)

Use the same launcher as component 09:

```powershell
powershell -NoProfile -File scripts\deploy\03_deploy_application.ps1
```

This triggers workflow `09-dataflow-orchestrator.yml`; the UI deploy is
workflow 05 in the chain.

### Workstation Kudu fallback

```powershell
powershell -NoProfile -File scripts\deploy_ui_kudu.ps1 `
  -ConfigPath deployments\config\azure.config.json
```

What the script does:

1. `npm ci` + `ng build --configuration production` → `dist/<app>/browser/`.
2. Copies `server.js`, `package.json`, `package-lock.json` and the
   built `browser/` folder into `ui-dist/staging/wwwroot/`. Static
   files **must** sit under `wwwroot/browser/` because `server.js`
   looks for `browser/index.html` (placing `index.html` flat at the
   root causes Node to exit code 1).
3. Builds a POSIX-path zip using
   `System.IO.Compression.ZipArchive` with `-replace '\\','/'`
   (Compress-Archive / `tar.exe -acf` produce Windows backslash entry
   names that Linux unzip silently flattens).
4. POSTs to Kudu `/api/zipdeploy?isAsync=true&clean=true`.

Parameters:

| Parameter | Default | Notes |
|---|---|---|
| `-ConfigPath` | `deployments/config/azure.config.json` | Reads `apps.ui.name`, `resourceGroup`, `subscriptionId`. |
| `-SkipBuild` | (off) | Use an existing `dist/` from a prior build. |
| `-NoClean` | (off) | Skip `&clean=true` on Kudu (not recommended — stale files at wwwroot root will shadow the new build). |

## Verification

```powershell
# 1) UI 200 + index.html served.
curl -sI https://<ui>.azurewebsites.net/

# 2) UI proxies /api/* successfully to the private API.
curl -sI https://<ui>.azurewebsites.net/api/health
curl -sI https://<ui>.azurewebsites.net/api/auth/config

# 3) Full deployment assertion suite (8 read-only checks).
powershell -NoProfile -File scripts\deploy\05_verify_deployment.ps1 -ExpectPrivate
```

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| App returns `exit code 1`, log shows `Cannot find browser/index.html` | Static files placed flat at wwwroot root instead of `wwwroot/browser/` | Re-run `deploy_ui_kudu.ps1` — it builds the correct layout. Don't unzip Angular's `dist/<app>/browser/` flat. |
| Linux unzip flattens the SPA into a single filename | Zip was built with Compress-Archive / `tar.exe -acf` on Windows | Use the `System.IO.Compression.ZipArchive` loop with `-replace '\\','/'` — `deploy_ui_kudu.ps1` already does this. |
| `node_modules.tar.gz` cold-start takes >2 min | App Service rebuilds + repacks `node_modules/` each cold start | Expected behaviour on Linux with `package.json` in wwwroot (~33 MB / 24K files for this app). Default `WEBSITES_CONTAINER_START_TIME_LIMIT` (230 s) is fine; do not bump unless logs show `SiteStartupCancelled`. |
| All GETs 200, all POSTs hang | Middleware container crashed mid-startup; reverse proxy fails on POST | `az webapp log tail`; usually a misconfigured env var. Fix and restart. |
| `Another deployment in progress` from Kudu | Prior deployment is stuck | `az webapp stop ... ; az webapp start ...`, or delete the stuck deployment via `DELETE /api/deployments/{id}`. |
| Login redirect fails with `AADSTS50011` | Entra UI SPA redirect URI missing | Re-run `scripts/deploy/02_bootstrap_identity.ps1` — it (re)registers the redirect URIs. |
