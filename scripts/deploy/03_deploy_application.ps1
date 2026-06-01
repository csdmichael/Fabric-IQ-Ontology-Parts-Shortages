<#
.SYNOPSIS
    Triggers the full application deployment chain (Fabric items, data, models, API, UI, smoke, Foundry agents).

.DESCRIPTION
    Single command to deploy everything in the right order. Two paths:

      PATH A (default, recommended): Triggers GitHub workflow 09-dataflow-orchestrator.yml via gh CLI.
        - Dispatches workflow on the current branch (default: main)
        - Polls until completion, streams the run URL
        - Returns non-zero if the orchestrator workflow fails

      PATH B (-Local): Bypasses GitHub Actions entirely. Useful when GitHub billing is offline.
        Runs three Kudu zipdeploys + Foundry agent provisioning directly from this machine:
          1. UI (Angular + Express, POSIX-path zip)
          2. API (Python 3.12 vendored cp312 manylinux_2_28 wheels)
          3. scripts/provision_foundry_agents.ps1

    The local path requires this machine (preferably the deployment VM) to be inside the VNet
    if the API has already been locked down (script 04).

    Prerequisites:
      - 02_bootstrap_identity.ps1 has completed (GitHub secrets pushed, federated credential live)
      - gh CLI signed in with admin:repo
      - For -Local: Node 20, Python 3.12, and az CLI installed locally

.PARAMETER ConfigPath
    Path to azure.config.json.

.PARAMETER Branch
    Git branch to dispatch the workflow on (default: main).

.PARAMETER Local
    Skip GitHub Actions; run Kudu zipdeploy + foundry agent provisioning from this machine.

.PARAMETER SkipFoundryAgents
    Skip the Foundry agent provisioning step (useful if Foundry isn't reachable yet).

.PARAMETER WaitTimeoutMinutes
    Maximum wait time for the GitHub workflow run to complete (default: 60).

.EXAMPLE
    pwsh -File scripts/deploy/03_deploy_application.ps1

.EXAMPLE
    pwsh -File scripts/deploy/03_deploy_application.ps1 -Local   # bypass GitHub Actions
#>
[CmdletBinding()]
param(
    [string]$ConfigPath = 'deployments/config/azure.config.json',
    [string]$Branch = 'main',
    [switch]$Local,
    [switch]$SkipFoundryAgents,
    [int]$WaitTimeoutMinutes = 60
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path $ConfigPath)) { throw "Config file not found: $ConfigPath." }
$cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Push-Location $repoRoot

function Write-Section([string]$Title) {
    Write-Host ''
    Write-Host ('=' * 70) -ForegroundColor Cyan
    Write-Host (' ' + $Title) -ForegroundColor Cyan
    Write-Host ('=' * 70) -ForegroundColor Cyan
}

try {
    if (-not $Local) {
        # ---- PATH A: GitHub Actions orchestrator ----
        Write-Section '03_deploy_application -- GitHub Actions (workflow 09)'

        if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
            throw 'GitHub CLI (gh) is required for PATH A. Install from https://cli.github.com or re-run with -Local.'
        }
        & gh auth status 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'gh CLI is not signed in. Run: gh auth login' }

        Write-Host "Dispatching .github/workflows/09-dataflow-orchestrator.yml on branch '$Branch' ..."
        & gh workflow run '09-dataflow-orchestrator.yml' --ref $Branch
        if ($LASTEXITCODE -ne 0) { throw 'gh workflow run failed.' }

        # Wait for the new run to appear, then poll until completion.
        Start-Sleep -Seconds 8
        $runId = & gh run list --workflow '09-dataflow-orchestrator.yml' --branch $Branch --limit 1 --json databaseId --jq '.[0].databaseId'
        if (-not $runId) { throw 'Failed to locate the dispatched workflow run.' }
        $runUrl = & gh run view $runId --json url --jq '.url'
        Write-Host "Dispatched run: $runUrl" -ForegroundColor Green
        Write-Host "Streaming until completion (timeout: $WaitTimeoutMinutes min)..."
        & gh run watch $runId --interval 20 --exit-status
        if ($LASTEXITCODE -ne 0) {
            throw "Workflow 09 failed. View at: $runUrl"
        }
        Write-Host 'Workflow 09 completed successfully.' -ForegroundColor Green
    } else {
        # ---- PATH B: Local Kudu zipdeploy ----
        Write-Section '03_deploy_application -- Local Kudu zipdeploy (-Local)'

        Write-Host 'Local path runs:' -ForegroundColor Yellow
        Write-Host '  - UI build + POSIX zip + Kudu zipdeploy'
        Write-Host '  - API vendor cp312 wheels + zip + Kudu zipdeploy'
        Write-Host '  - Foundry agent provisioning'
        Write-Host 'See docs/DEPLOYMENT_GUIDE.md Appendix A for the full Kudu fallback recipe.'
        Write-Host ''

        # Verify prerequisites.
        foreach ($t in @('az','node','python','npm')) {
            if (-not (Get-Command $t -ErrorAction SilentlyContinue)) {
                throw "Local path requires '$t' on PATH."
            }
        }

        # ---- API ----
        Write-Section 'Local: API zipdeploy'
        & pwsh -NoProfile -Command "Remove-Item -Recurse -Force api-stage,api-dist -ErrorAction SilentlyContinue; New-Item -ItemType Directory api-stage,api-dist | Out-Null"
        Copy-Item -Recurse -Force api\* api-stage\
        Copy-Item -Force api\startup.sh api-stage\startup.sh -ErrorAction SilentlyContinue
        New-Item -ItemType Directory -Force api-stage\deployments\config | Out-Null
        Copy-Item -Force $ConfigPath api-stage\deployments\config\azure.config.json
        # Ontology spec must ship with the API so /ontology/browse works
        # (api/main.py reads ROOT/fabric/ontology/entities/ at request time).
        if (Test-Path 'fabric\ontology\entities') {
            New-Item -ItemType Directory -Force api-stage\fabric\ontology | Out-Null
            Copy-Item -Recurse -Force fabric\ontology\entities api-stage\fabric\ontology\entities
        }
        Write-Host 'Vendoring Python deps (cp312 manylinux_2_28)...'
        & python -m pip install --target api-stage\.python_packages\lib\site-packages `
            --platform manylinux_2_28_x86_64 --platform manylinux2014_x86_64 --platform any `
            --python-version 3.12 --implementation cp --abi cp312 --only-binary=:all: `
            -r api-stage\requirements.txt
        if ($LASTEXITCODE -ne 0) { throw 'pip install failed.' }

        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $stage = (Resolve-Path .\api-stage).Path
        $fs = [System.IO.File]::Create('api-dist\api-package.zip')
        $zip = New-Object System.IO.Compression.ZipArchive($fs, [System.IO.Compression.ZipArchiveMode]::Create)
        Get-ChildItem $stage -Recurse -File | ForEach-Object {
            $rel = $_.FullName.Substring($stage.Length + 1) -replace '\\', '/'
            $e = $zip.CreateEntry($rel, [System.IO.Compression.CompressionLevel]::Fastest)
            $es = $e.Open(); $fr = [System.IO.File]::OpenRead($_.FullName); $fr.CopyTo($es); $fr.Dispose(); $es.Dispose()
        }
        $zip.Dispose(); $fs.Dispose()
        Write-Host "API package: api-dist\api-package.zip ($([math]::Round((Get-Item api-dist\api-package.zip).Length / 1MB,1)) MB)"

        $token = & az account get-access-token --resource https://management.azure.com --query accessToken -o tsv
        $apiHost = $cfg.apps.api.scmHost
        Write-Host "Posting to $apiHost ..."
        & curl.exe -sS -X POST -H "Authorization: Bearer $token" -H "Content-Type: application/zip" `
            --data-binary "@api-dist/api-package.zip" --max-time 300 `
            "https://$apiHost/api/zipdeploy?isAsync=true&clean=true" -w "HTTP %{http_code}`n"

        # ---- UI ----
        Write-Section 'Local: UI build + zipdeploy'
        Push-Location $repoRoot
        & npm ci
        if ($LASTEXITCODE -ne 0) { throw 'npm ci failed.' }
        & npm run build
        if ($LASTEXITCODE -ne 0) { throw 'npm run build failed.' }

        if (Test-Path 'ui-dist\staging') { Remove-Item -Recurse -Force 'ui-dist\staging' }
        New-Item -ItemType Directory -Force 'ui-dist\staging' | Out-Null
        Copy-Item -Recurse -Force dist\fabriciq\* ui-dist\staging\
        Copy-Item -Force server.js ui-dist\staging\
        Copy-Item -Force package.json ui-dist\staging\
        Copy-Item -Recurse -Force node_modules ui-dist\staging\

        $uiStage = (Resolve-Path .\ui-dist\staging).Path
        $fs2 = [System.IO.File]::Create('ui-dist\ui-package.zip')
        $zip2 = New-Object System.IO.Compression.ZipArchive($fs2, [System.IO.Compression.ZipArchiveMode]::Create)
        Get-ChildItem $uiStage -Recurse -File | ForEach-Object {
            $rel = $_.FullName.Substring($uiStage.Length + 1) -replace '\\', '/'
            $e = $zip2.CreateEntry($rel, [System.IO.Compression.CompressionLevel]::Fastest)
            $es = $e.Open(); $fr = [System.IO.File]::OpenRead($_.FullName); $fr.CopyTo($es); $fr.Dispose(); $es.Dispose()
        }
        $zip2.Dispose(); $fs2.Dispose()
        Write-Host "UI package: ui-dist\ui-package.zip ($([math]::Round((Get-Item ui-dist\ui-package.zip).Length / 1MB,1)) MB)"

        $uiHost = $cfg.apps.ui.scmHost
        Write-Host "Posting to $uiHost ..."
        & curl.exe -sS -X POST -H "Authorization: Bearer $token" -H "Content-Type: application/zip" `
            --data-binary "@ui-dist/ui-package.zip" --max-time 600 `
            "https://$uiHost/api/zipdeploy?isAsync=true&clean=true" -w "HTTP %{http_code}`n"
        Pop-Location
    }

    # ---- Foundry agents (both paths) ----
    if (-not $SkipFoundryAgents) {
        Write-Section 'Foundry agent provisioning'
        $env:FOUNDRY_PROJECT_ENDPOINT = $cfg.foundry.projectEndpoint
        $env:FOUNDRY_MODEL_DEPLOYMENT = $cfg.foundry.modelDeployment
        & pwsh -NoProfile -File scripts/provision_foundry_agents.ps1
        if ($LASTEXITCODE -ne 0) {
            Write-Warning 'Foundry agent provisioning returned non-zero. Re-run after API + Foundry RBAC are settled.'
        }
    }
} finally {
    Pop-Location
}

Write-Section 'DONE -- Application deployed'
Write-Host 'Smoke tests:' -ForegroundColor Green
Write-Host "  curl -sI $($cfg.apps.ui.publicUrl)/                         # expect HTTP 200"
Write-Host "  curl -sI $($cfg.apps.api.publicUrl)/health                  # expect HTTP 200 (until lockdown)"
Write-Host "  curl -sI $($cfg.apps.ui.publicUrl)/api/health               # expect HTTP 200 (via UI proxy)"
Write-Host ''
Write-Host 'Next: scripts/deploy/04_lockdown_network.ps1' -ForegroundColor Cyan
