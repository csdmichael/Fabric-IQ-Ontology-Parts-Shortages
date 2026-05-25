#!/usr/bin/env pwsh
<#
.SYNOPSIS
    Packages a self-contained handoff bundle for the Microsoft Entra ID admin team.

.DESCRIPTION
    The Fabric IQ repository is private, so the Entra / identity team typically does
    NOT have GitHub access. This script produces a single zip file that contains
    everything they need to create the two Entra app registrations (API + UI SPA)
    on the customer tenant, without ever cloning the repo.

    The zip contains:
      1. scripts/bootstrap_entra_auth.ps1            - the actual provisioning script
      2. azure.config.handoff.json                   - sanitized config (tenantId, app
                                                        names, redirect URIs, scopes;
                                                        NO subscription/Cosmos/Fabric/
                                                        Foundry IDs)
      3. HANDOFF_README.md                           - step-by-step instructions, the
                                                        exact az/pwsh commands to run,
                                                        and the two GUIDs they must
                                                        return to the Azure team
      4. SECURITY.md                                 - what the script does, what
                                                        permissions it needs, and what
                                                        it does NOT touch

    Re-running is safe: the output zip is overwritten.

.PARAMETER OutputZip
    Path to the output zip file (default: out/entra-handoff-<yyyyMMdd-HHmm>.zip).

.PARAMETER AzureConfigPath
    Path to the live azure.config.json (default: deployments/config/azure.config.json).

.PARAMETER BootstrapScript
    Path to bootstrap_entra_auth.ps1 (default: scripts/bootstrap_entra_auth.ps1).

.EXAMPLE
    pwsh -File scripts/package_entra_handoff.ps1
        Produces out/entra-handoff-<timestamp>.zip ready to email/upload for the
        Entra team.

.EXAMPLE
    pwsh -File scripts/package_entra_handoff.ps1 -OutputZip C:\handoff\entra.zip
#>
[CmdletBinding()]
param(
    [string]$OutputZip,
    [string]$AzureConfigPath = 'deployments/config/azure.config.json',
    [string]$BootstrapScript = 'scripts/bootstrap_entra_auth.ps1'
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path $AzureConfigPath)) { throw "Config file not found: $AzureConfigPath" }
if (-not (Test-Path $BootstrapScript)) { throw "Script not found: $BootstrapScript" }

$cfg = Get-Content $AzureConfigPath -Raw | ConvertFrom-Json

foreach ($p in @('tenantId','apps','entra')) {
    if (-not $cfg.$p) { throw "$AzureConfigPath is missing required block '$p'. Refresh from azure.config.template.json." }
}
foreach ($p in @('apps.ui.name','apps.ui.publicUrl','apps.api.name','entra.apiAppName','entra.uiAppName')) {
    $parts = $p.Split('.')
    $cur = $cfg
    foreach ($seg in $parts) { $cur = $cur.$seg }
    if ([string]::IsNullOrWhiteSpace("$cur")) {
        throw "$AzureConfigPath.$p is empty. Populate it before packaging."
    }
}

if (-not $OutputZip) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmm'
    $OutputZip = "out/entra-handoff-$stamp.zip"
}
$outDir = Split-Path $OutputZip -Parent
if ($outDir -and -not (Test-Path $outDir)) {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
}

# Stage in a temp directory we control end-to-end.
$staging = Join-Path ([System.IO.Path]::GetTempPath()) ("entra-handoff-" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $staging -Force | Out-Null

try {
    # 1. Bootstrap script ----------------------------------------------------
    Copy-Item -Path $BootstrapScript -Destination (Join-Path $staging 'bootstrap_entra_auth.ps1') -Force

    # 2. Sanitized config ----------------------------------------------------
    $uiPublic = $cfg.apps.ui.publicUrl
    $handoffCfg = [ordered]@{
        '$schema'      = 'https://aka.ms/json-schema'
        'description'  = 'Sanitized Entra-team handoff. Subscription, Cosmos, Fabric, and Foundry IDs have been intentionally redacted. Only fields required by bootstrap_entra_auth.ps1 are present. Place this file next to bootstrap_entra_auth.ps1 and the script will pick it up via -AzureConfigPath.'
        'tenantId'     = $cfg.tenantId
        'namePrefix'   = $cfg.namePrefix
        'apps'         = [ordered]@{
            'ui' = [ordered]@{
                'name'      = $cfg.apps.ui.name
                'publicUrl' = $uiPublic
            }
            'api' = [ordered]@{
                'name'      = $cfg.apps.api.name
                'publicUrl' = $cfg.apps.api.publicUrl
            }
        }
        'entra'        = [ordered]@{
            'apiAppName'                    = $cfg.entra.apiAppName
            'uiAppName'                     = $cfg.entra.uiAppName
            'apiAppIdUriPrefix'             = if ($cfg.entra.apiAppIdUriPrefix) { $cfg.entra.apiAppIdUriPrefix } else { 'api://' }
            'apiScopeName'                  = if ($cfg.entra.apiScopeName)      { $cfg.entra.apiScopeName }      else { 'access_as_user' }
            'smtpFrom'                      = if ($cfg.entra.smtpFrom)          { $cfg.entra.smtpFrom }          else { '' }
            'clientSecretDisplayNamePrefix' = if ($cfg.entra.clientSecretDisplayNamePrefix) { $cfg.entra.clientSecretDisplayNamePrefix } else { 'fabriciq' }
        }
        'expectedRedirectUris' = @(
            "$uiPublic/auth/callback",
            'http://localhost:4200/auth/callback',
            'http://localhost:8100/auth/callback'
        )
        'expectedPostLogoutRedirectUris' = @(
            "$uiPublic/login",
            'http://localhost:4200/login',
            'http://localhost:8100/login'
        )
    }
    $handoffCfg | ConvertTo-Json -Depth 8 |
        Set-Content -Path (Join-Path $staging 'azure.config.handoff.json') -Encoding UTF8

    # 3. README --------------------------------------------------------------
    $readme = @"
# Microsoft Entra ID Handoff -- Fabric IQ

You have received this bundle because the Fabric IQ deployment for tenant
``$($cfg.tenantId)`` needs **two Entra app registrations** created. The Fabric IQ
GitHub repository is private; the bundle below is everything you need -- no
repo access required.

## What you will create

| App registration | Display name (default) | Purpose |
|---|---|---|
| API | ``$($cfg.entra.apiAppName)`` | Exposes the delegated scope ``$(if ($cfg.entra.apiScopeName) { $cfg.entra.apiScopeName } else { 'access_as_user' })`` that the UI calls. |
| UI (SPA)  | ``$($cfg.entra.uiAppName)`` | Authorization Code Flow + PKCE single-page app, requests the API scope on behalf of the signed-in user. |

> Display names are pulled from ``azure.config.handoff.json``. Override on the
> command line with ``-ApiAppName`` / ``-UiAppName`` if your tenant has a naming
> policy.

## Prerequisites

| Item | Notes |
|---|---|
| **Role on the target tenant** | ``Application Administrator`` or ``Cloud Application Administrator``. Subscription Owner is **not** sufficient -- app registration is a tenant-level operation. |
| **Azure CLI** | 2.60+; ``az login --tenant $($cfg.tenantId)`` before running. |
| **PowerShell** | 7+ (``pwsh``). Windows PowerShell 5.1 works only with TLS 1.2 enabled. |
| **GitHub CLI** (optional) | Only needed if you also push the resulting GUIDs to GitHub repo secrets. The Azure team usually does this -- pass ``-SkipSecretUpload`` to skip. |

## What this bundle contains

| File | Description |
|---|---|
| ``bootstrap_entra_auth.ps1`` | Idempotent provisioning script (same file the Azure team runs in dev). |
| ``azure.config.handoff.json`` | Sanitized config: tenant ID, app display names, redirect URIs, scope name. **No subscription, Cosmos, Fabric, or Foundry IDs.** |
| ``HANDOFF_README.md`` | This file. |
| ``SECURITY.md`` | What the script does, what permissions it requires, what it deliberately does NOT touch. |

## Steps (~10 minutes)

1. **Unzip** this bundle to a local directory, e.g. ``C:\fabriciq-entra-handoff``.
2. **Sign in** to the target tenant:
   ``````powershell
   az login --tenant $($cfg.tenantId) --allow-no-subscriptions
   ``````
3. **Run the script** from that directory:
   ``````powershell
   pwsh -File .\bootstrap_entra_auth.ps1 ``
       -AzureConfigPath .\azure.config.handoff.json ``
       -SkipSecretUpload
   ``````
   - Idempotent: existing app registrations with the same display name are reused.
   - Add ``-RotateClientSecret`` only if you want to mint a fresh API client secret.
4. **Capture the output**. The script prints a summary block similar to:
   ``````
   Summary:
     Tenant       : $($cfg.tenantId)
     API app id   : <NEW_API_CLIENT_ID_GUID>
     API app uri  : api://<NEW_API_CLIENT_ID_GUID>
     API scope    : api://<NEW_API_CLIENT_ID_GUID>/$(if ($cfg.entra.apiScopeName) { $cfg.entra.apiScopeName } else { 'access_as_user' })
     UI app id    : <NEW_UI_CLIENT_ID_GUID>
   ``````
5. **Grant tenant admin consent on the UI app**:
   - Entra portal -> Enterprise applications -> ``$($cfg.entra.uiAppName)`` -> Security -> Permissions -> ``Grant admin consent for <tenant>``.
   - Or via CLI: ``az ad app permission admin-consent --id <NEW_UI_CLIENT_ID_GUID>``.
6. **Send the Azure team the two GUIDs** from step 4 (typically by replying on the ticket). They will store them as repo secrets:
   - ``AUTH_ENTRA_API_CLIENT_ID`` = ``<NEW_API_CLIENT_ID_GUID>``
   - ``AUTH_ENTRA_UI_CLIENT_ID``  = ``<NEW_UI_CLIENT_ID_GUID>``
   - ``AUTH_ENTRA_TENANT_ID``     = ``$($cfg.tenantId)``

## Redirect URIs that the script will register on the UI SPA

$(($handoffCfg.expectedRedirectUris | ForEach-Object { "- ``$_``" }) -join "`n")

## Post-logout redirect URIs

$(($handoffCfg.expectedPostLogoutRedirectUris | ForEach-Object { "- ``$_``" }) -join "`n")

## Manual fallback (if you cannot run scripts)

If your tenant policy prevents running the script, the equivalent manual steps are:

1. Entra ID -> App registrations -> + New registration
   - Name: ``$($cfg.entra.apiAppName)``
   - Supported account types: Accounts in this organizational directory only.
   - Redirect URI: leave blank.
2. On the new app: Expose an API
   - Application ID URI: ``api://<app-id>``
   - Add a delegated scope ``$(if ($cfg.entra.apiScopeName) { $cfg.entra.apiScopeName } else { 'access_as_user' })`` (admins and users).
3. Manifest -> set ``requestedAccessTokenVersion: 2``.
4. + New registration
   - Name: ``$($cfg.entra.uiAppName)``
   - Platform: Single-page application.
   - Redirect URIs: paste the list above.
5. On the UI app: API permissions -> + Add a permission -> My APIs -> ``$($cfg.entra.apiAppName)`` -> Delegated -> ``$(if ($cfg.entra.apiScopeName) { $cfg.entra.apiScopeName } else { 'access_as_user' })`` -> Add.
6. Grant admin consent.
7. Send the API ``Application (client) ID`` and the UI ``Application (client) ID`` back to the Azure team.

## Support

If anything fails (HTTP 403, conflicting display name, tenant policy block) re-run
the script with ``-Verbose`` and forward the transcript to the Azure team. The
script is fully idempotent -- partial state on retry is safe.
"@
    Set-Content -Path (Join-Path $staging 'HANDOFF_README.md') -Value $readme -Encoding UTF8

    # 4. SECURITY.md ---------------------------------------------------------
    $security = @"
# Security Posture -- ``bootstrap_entra_auth.ps1``

## Roles required (and only these)

| Role | Scope | Why |
|---|---|---|
| ``Application Administrator`` or ``Cloud Application Administrator`` | Target tenant | Create + update the two app registrations. |

You do **not** need:

- Owner / Contributor on any Azure subscription.
- Access to Microsoft Fabric or Power BI tenant settings.
- Access to the customer's Cosmos DB, App Service, or Azure OpenAI / Foundry resources.

## What the script does

1. Creates (or reuses) the API app registration with display name ``$($cfg.entra.apiAppName)``.
2. Sets ``identifierUris`` to ``api://<api-app-id>``.
3. Adds one delegated OAuth scope: ``$(if ($cfg.entra.apiScopeName) { $cfg.entra.apiScopeName } else { 'access_as_user' })``.
4. Optionally mints a 1-year client secret on the API app (skip with ``-SkipSecretUpload``; rotate with ``-RotateClientSecret``).
5. Creates (or reuses) the UI SPA app registration with display name ``$($cfg.entra.uiAppName)``.
6. Registers the redirect URIs listed in ``azure.config.handoff.json``.
7. Adds an ``API permission`` on the UI app for the API scope above (delegated).
8. Optionally pushes the resulting GUIDs to GitHub repo secrets (skipped by default for the handoff bundle).

## What the script does NOT do

- It does **not** grant admin consent. That remains a manual click in the portal
  (or a separate ``az ad app permission admin-consent`` call) so an admin can
  review the scope first.
- It does **not** create or modify any non-Entra Azure resources.
- It does **not** read any Fabric / Power BI tenant settings.
- It does **not** call out to any third-party service.
- It does **not** transmit secrets anywhere (when ``-SkipSecretUpload`` is set).

## Audit

Every Graph API call goes through the standard ``az rest`` channel, so all writes
appear in the Entra ID audit log under your account, with the script display
name as the source. Filter on:

- Service: Core Directory
- Activity: ``Add application``, ``Update application``, ``Add owner to application``, ``Update application -- Certificates and secrets management``

## Reversal

To undo the changes:

``````powershell
az ad app delete --id <API_APP_OBJECT_ID>
az ad app delete --id <UI_APP_OBJECT_ID>
``````
"@
    Set-Content -Path (Join-Path $staging 'SECURITY.md') -Value $security -Encoding UTF8

    # 5. POSIX-path zip (avoid Compress-Archive Windows-path bug) ------------
    if (Test-Path $OutputZip) { Remove-Item $OutputZip -Force }
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $root = (Resolve-Path $staging).Path
    $absZip = [System.IO.Path]::GetFullPath((Join-Path (Get-Location).Path $OutputZip))
    $fs   = [System.IO.File]::Create($absZip)
    $zip  = New-Object System.IO.Compression.ZipArchive($fs, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        Get-ChildItem $root -Recurse -File | ForEach-Object {
            $rel = $_.FullName.Substring($root.Length + 1) -replace '\\','/'
            $entry = $zip.CreateEntry($rel, [System.IO.Compression.CompressionLevel]::Fastest)
            $entryStream = $entry.Open()
            $fileStream  = [System.IO.File]::OpenRead($_.FullName)
            try { $fileStream.CopyTo($entryStream) }
            finally { $fileStream.Dispose(); $entryStream.Dispose() }
        }
    } finally {
        $zip.Dispose()
        $fs.Dispose()
    }

    $sizeKb = [math]::Round((Get-Item $OutputZip).Length / 1KB, 1)
    Write-Host ''
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host (' Entra handoff bundle written to: {0} ({1} KB)' -f $OutputZip, $sizeKb) -ForegroundColor Green
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host ''
    Write-Host 'Bundle contents:'
    Get-ChildItem $staging -Recurse -File | ForEach-Object {
        $rel = $_.FullName.Substring($root.Length + 1)
        $kb  = [math]::Round($_.Length / 1KB, 1)
        Write-Host ('  {0,-40} {1,8} KB' -f $rel, $kb)
    }
    Write-Host ''
    Write-Host 'Next: send the zip to the Entra ID admin team. Ask them to reply with:'
    Write-Host '  - AUTH_ENTRA_API_CLIENT_ID = <guid>'
    Write-Host '  - AUTH_ENTRA_UI_CLIENT_ID  = <guid>'
}
finally {
    Remove-Item $staging -Recurse -Force -ErrorAction SilentlyContinue
}
