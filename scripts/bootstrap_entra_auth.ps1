<#
.SYNOPSIS
    Bootstraps Microsoft Entra ID app registrations + GitHub repo secrets for Fabric IQ authentication.

.DESCRIPTION
    Creates two Entra app registrations in the target tenant:
      1. An API app registration that exposes the access_as_user delegated scope.
      2. A UI SPA app registration that requests the API scope via PKCE.

    Mints a client secret on the API app registration so the API can validate Microsoft Graph
    callouts (optional future use), generates an HS256 signing key for the OTP-issued application
    JWTs, then publishes all non-secret IDs back to fabric/config/auth.config.json and pushes the
    secret material to the GitHub repository secrets store via the gh CLI.

    Prerequisites
        - Azure CLI (az) signed in to the target tenant with permission to create app registrations
          (Application Administrator or Cloud Application Administrator).
        - GitHub CLI (gh) signed in with the workflow + admin:repo_hook scopes.
        - PowerShell 7+ (or Windows PowerShell 5.1 with TLS 1.2 enabled).
        - Run from the repository root.

    Re-running the script is idempotent: existing app registrations are detected by display name and
    reused. Use -RotateClientSecret to mint a fresh API client secret. Use -SkipSecretUpload to leave
    the GitHub secret store untouched (useful for local-only setup).

.PARAMETER TenantId
    Microsoft Entra tenant ID. Defaults to the Fabric IQ tenant.

.PARAMETER ApiAppName
    Display name for the API app registration.

.PARAMETER UiAppName
    Display name for the UI SPA app registration.

.PARAMETER UiRedirectUris
    Authorization Code Flow redirect URIs to register on the SPA app.

.PARAMETER UiPostLogoutRedirectUris
    Post-logout redirect URIs to register on the SPA app.

.PARAMETER ApiAppIdUriPrefix
    Prefix used to construct the API app identifier URI. Defaults to "api://".

.PARAMETER ApiScopeName
    Delegated scope exposed by the API for the UI. Defaults to "access_as_user".

.PARAMETER RepoSlug
    GitHub repository in <owner>/<name> form. Auto-detected from `gh repo view` when omitted.

.PARAMETER SmtpHost / SmtpPort / SmtpUsername / SmtpFrom
    Optional SMTP transport metadata to publish as GitHub secrets so the API can email OTP codes.
    When SmtpHost is omitted, the API falls back to development mode (writes OTP codes to
    api/data/otp-log.json).

.PARAMETER SmtpPasswordEnvVar
    Name of an existing environment variable holding the SMTP password. Avoids passing the password
    on the command line.

.PARAMETER SkipSecretUpload
    When set, skips writing GitHub repo secrets. Use for offline/dry-run modes.

.PARAMETER RotateClientSecret
    When set, mints a new API client secret even when an existing secret is still valid.

.EXAMPLE
    pwsh ./scripts/bootstrap_entra_auth.ps1 -SkipSecretUpload
        Creates the two app registrations and updates api/config/auth.config.json without pushing
        secrets to GitHub.

.EXAMPLE
    pwsh ./scripts/bootstrap_entra_auth.ps1 -SmtpHost smtp.sendgrid.net -SmtpPort 587 `
        -SmtpUsername apikey -SmtpFrom "fabriciq-noreply@example.com" -SmtpPasswordEnvVar SENDGRID_KEY
#>
[CmdletBinding()]
param(
    [string] $TenantId,
    [string] $ApiAppName,
    [string] $UiAppName,
    [string[]] $UiRedirectUris,
    [string[]] $UiPostLogoutRedirectUris,
    [string] $ApiAppIdUriPrefix,
    [string] $ApiScopeName,
    [string] $RepoSlug,
    [string] $SmtpHost,
    [int]    $SmtpPort = 587,
    [string] $SmtpUsername,
    [string] $SmtpFrom,
    [string] $SmtpPasswordEnvVar = 'AUTH_SMTP_PASSWORD',
    [string] $ClientSecretDisplayNamePrefix,
    [string] $AzureConfigPath = 'deployments/config/azure.config.json',
    [switch] $SkipSecretUpload,
    [switch] $RotateClientSecret
)

# Load tenant + UI URL + Entra app metadata from deployments/config/azure.config.json so
# nothing is hardcoded in this script. Caller-supplied values always win.
if (Test-Path $AzureConfigPath) {
    try {
        $azCfg = Get-Content $AzureConfigPath -Raw | ConvertFrom-Json
        if (-not $TenantId -and $azCfg.tenantId) { $TenantId = $azCfg.tenantId }
        $entraCfg = if ($azCfg.PSObject.Properties.Name -contains 'entra') { $azCfg.entra } else { $null }
        $namePrefix = if ($azCfg.namePrefix) { $azCfg.namePrefix } else { 'fabriciq' }
        if (-not $ApiAppName) {
            $ApiAppName = if ($entraCfg -and $entraCfg.apiAppName) { $entraCfg.apiAppName } else { "$namePrefix-api" }
        }
        if (-not $UiAppName) {
            $UiAppName = if ($entraCfg -and $entraCfg.uiAppName) { $entraCfg.uiAppName } else { "$namePrefix-ui-spa" }
        }
        if (-not $ApiAppIdUriPrefix) {
            $ApiAppIdUriPrefix = if ($entraCfg -and $entraCfg.apiAppIdUriPrefix) { $entraCfg.apiAppIdUriPrefix } else { 'api://' }
        }
        if (-not $ApiScopeName) {
            $ApiScopeName = if ($entraCfg -and $entraCfg.apiScopeName) { $entraCfg.apiScopeName } else { 'access_as_user' }
        }
        if (-not $SmtpFrom) {
            $SmtpFrom = if ($entraCfg -and $entraCfg.smtpFrom) { $entraCfg.smtpFrom } else { "$namePrefix-noreply@example.com" }
        }
        if (-not $ClientSecretDisplayNamePrefix) {
            $ClientSecretDisplayNamePrefix = if ($entraCfg -and $entraCfg.clientSecretDisplayNamePrefix) { $entraCfg.clientSecretDisplayNamePrefix } else { $namePrefix }
        }
        $uiPublic = $azCfg.apps.ui.publicUrl
        if (-not $UiRedirectUris -or $UiRedirectUris.Count -eq 0) {
            $UiRedirectUris = @(
                "$uiPublic/auth/callback",
                'http://localhost:4200/auth/callback',
                'http://localhost:8100/auth/callback'
            )
        }
        if (-not $UiPostLogoutRedirectUris -or $UiPostLogoutRedirectUris.Count -eq 0) {
            $UiPostLogoutRedirectUris = @(
                "$uiPublic/login",
                'http://localhost:4200/login',
                'http://localhost:8100/login'
            )
        }
    } catch {
        throw "Failed to parse ${AzureConfigPath}: $_"
    }
}

if ([string]::IsNullOrWhiteSpace($TenantId)) {
    throw "TenantId is required. Pass -TenantId or populate $AzureConfigPath."
}

$ErrorActionPreference = 'Stop'
# Note: deliberately do NOT enable Set-StrictMode because we use idiomatic optional-property access
# (e.g. $account.tenantId, $app.identifierUris) on Microsoft Graph payloads where some properties
# may legitimately be absent.

function Write-Section([string] $message) {
    Write-Host ''
    Write-Host "==> $message" -ForegroundColor Cyan
}

function Invoke-AzJson([string[]] $argsList) {
    $raw = & az @argsList --only-show-errors 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "az $($argsList -join ' ') failed (exit $LASTEXITCODE)."
    }
    if ($null -eq $raw) {
        return $null
    }
    # Coerce array-of-lines into a single string for ConvertFrom-Json.
    if ($raw -is [System.Array]) {
        $raw = ($raw -join "`n").Trim()
    } else {
        $raw = "$raw".Trim()
    }
    if (-not $raw -or $raw -eq 'null') {
        return $null
    }
    try {
        return $raw | ConvertFrom-Json
    } catch {
        throw ("Failed to parse JSON output from 'az {0}': {1}" -f ($argsList -join ' '), $_.Exception.Message)
    }
}

function Ensure-AzCli {
    $az = Get-Command az -ErrorAction SilentlyContinue
    if (-not $az) {
        throw 'Azure CLI (az) is required. Install from https://aka.ms/installazcli.'
    }
    $account = Invoke-AzJson @('account', 'show')
    if (-not $account) {
        throw 'Azure CLI is not signed in. Run "az login --tenant <tenantId>" first.'
    }
    $currentTenant = if ($account.tenantId) { "$($account.tenantId)".Trim() } else { '' }
    if ($currentTenant -and ($currentTenant -ieq $TenantId)) {
        Write-Host "az CLI already on tenant $TenantId (user=$($account.user.name))." -ForegroundColor DarkGray
        return
    }
    Write-Host "Switching az CLI to tenant $TenantId (was '$currentTenant')..." -ForegroundColor Yellow
    & az login --tenant $TenantId --allow-no-subscriptions --only-show-errors | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to sign in to tenant $TenantId."
    }
}

function Ensure-GhCli {
    if ($SkipSecretUpload) {
        return
    }
    $gh = Get-Command gh -ErrorAction SilentlyContinue
    if (-not $gh) {
        throw 'GitHub CLI (gh) is required for secret upload. Install from https://cli.github.com or pass -SkipSecretUpload.'
    }
    & gh auth status 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'gh CLI is not signed in. Run "gh auth login" first or pass -SkipSecretUpload.'
    }
    if (-not $RepoSlug) {
        $repo = & gh repo view --json nameWithOwner -q '.nameWithOwner' 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $repo) {
            throw 'Could not auto-detect repository. Pass -RepoSlug "<owner>/<name>".'
        }
        $script:RepoSlug = $repo.Trim()
    }
    Write-Host "GitHub repository: $RepoSlug" -ForegroundColor DarkGray
}

function Get-AppRegistration([string] $displayName) {
    # Use --all + --filter for a stable lookup. The `--query '[0]'` projection is intentional so
    # we get the full app object (not a projection) for downstream property access.
    $items = Invoke-AzJson @('ad', 'app', 'list', '--all', '--filter', "displayName eq '$displayName'")
    if ($null -eq $items) {
        return $null
    }
    # ConvertFrom-Json on a JSON array can return either a list or a single object depending on
    # PowerShell version. Normalize and pick the first entry with a populated appId.
    $list = @($items)
    foreach ($candidate in $list) {
        if ($candidate -and $candidate.appId) {
            return $candidate
        }
    }
    return $null
}

function Ensure-ApiAppRegistration {
    Write-Section "Ensuring API app registration ($ApiAppName)"
    $app = Get-AppRegistration $ApiAppName
    if (-not $app -or -not $app.appId) {
        Write-Host "Creating $ApiAppName ..." -ForegroundColor Green
        $created = Invoke-AzJson @('ad', 'app', 'create', '--display-name', $ApiAppName, '--sign-in-audience', 'AzureADMyOrg')
        if (-not $created -or -not $created.appId) {
            throw "Failed to create app registration $ApiAppName."
        }
        # Re-fetch to get a stable, fully-populated object (api block, identifierUris, etc.).
        Start-Sleep -Seconds 3
        $app = Get-AppRegistration $ApiAppName
        if (-not $app -or -not $app.appId) {
            # Fall back to the create response if the directory lookup is still propagating.
            $app = $created
        }
    } else {
        Write-Host "Reusing existing app registration (appId=$($app.appId))." -ForegroundColor DarkGray
    }
    $appId = $app.appId
    $objectId = $app.id
    if (-not $appId -or -not $objectId) {
        throw "API app registration did not return a valid appId/id (appId='$appId', id='$objectId')."
    }
    $identifierUri = "$ApiAppIdUriPrefix$appId"

    if (-not ($app.identifierUris -and ($app.identifierUris -contains $identifierUri))) {
        Write-Host "Setting identifierUri=$identifierUri ..." -ForegroundColor Green
        Invoke-AzJson @('ad', 'app', 'update', '--id', $appId, '--identifier-uris', $identifierUri) | Out-Null
    }

    $existingScope = $null
    if ($app.api -and $app.api.oauth2PermissionScopes) {
        $existingScope = $app.api.oauth2PermissionScopes | Where-Object { $_.value -eq $ApiScopeName } | Select-Object -First 1
    }
    if (-not $existingScope) {
        Write-Host "Adding delegated scope '$ApiScopeName' ..." -ForegroundColor Green
        $scopeId = [guid]::NewGuid().ToString()
        $apiPayload = @{
            api = @{
                oauth2PermissionScopes = @(@{
                    id                      = $scopeId
                    adminConsentDescription = 'Allow Fabric IQ UI to access the parts shortage API on behalf of the signed-in user.'
                    adminConsentDisplayName = 'Access Fabric IQ shortage API'
                    isEnabled               = $true
                    type                    = 'User'
                    userConsentDescription  = 'Allow the Fabric IQ web application to access the shortage API on your behalf.'
                    userConsentDisplayName  = 'Access Fabric IQ shortage API'
                    value                   = $ApiScopeName
                })
                requestedAccessTokenVersion = 2
            }
        }
        $jsonPath = New-TemporaryFile
        try {
            $apiPayload | ConvertTo-Json -Depth 10 | Set-Content -Path $jsonPath -Encoding UTF8
            & az rest --method PATCH --uri "https://graph.microsoft.com/v1.0/applications/$objectId" `
                --headers 'Content-Type=application/json' `
                --body "@$jsonPath" --only-show-errors | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw 'Failed to publish API scope via Microsoft Graph.'
            }
        } finally {
            Remove-Item $jsonPath -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "Delegated scope '$ApiScopeName' already exists." -ForegroundColor DarkGray
    }

    # Ensure a service principal exists (needed for admin consent / role assignment later)
    $sp = Invoke-AzJson @('ad', 'sp', 'list', '--filter', "appId eq '$appId'", '--query', '[0]')
    if (-not $sp) {
        Write-Host 'Creating service principal for API app ...' -ForegroundColor Green
        Invoke-AzJson @('ad', 'sp', 'create', '--id', $appId) | Out-Null
    }

    return [pscustomobject]@{
        AppId        = $appId
        ObjectId     = $objectId
        IdentifierUri = $identifierUri
        ScopeName    = $ApiScopeName
        ScopeFqn     = "$identifierUri/$ApiScopeName"
    }
}

function Ensure-UiAppRegistration([pscustomobject] $apiApp) {
    Write-Section "Ensuring UI SPA app registration ($UiAppName)"
    $app = Get-AppRegistration $UiAppName
    if (-not $app -or -not $app.appId) {
        Write-Host "Creating $UiAppName ..." -ForegroundColor Green
        $created = Invoke-AzJson @('ad', 'app', 'create', '--display-name', $UiAppName, '--sign-in-audience', 'AzureADMyOrg')
        if (-not $created -or -not $created.appId) {
            throw "Failed to create app registration $UiAppName."
        }
        Start-Sleep -Seconds 3
        $app = Get-AppRegistration $UiAppName
        if (-not $app -or -not $app.appId) {
            $app = $created
        }
    } else {
        Write-Host "Reusing existing app registration (appId=$($app.appId))." -ForegroundColor DarkGray
    }
    $uiAppId = $app.appId
    $uiObjectId = $app.id
    if (-not $uiAppId -or -not $uiObjectId) {
        throw "UI app registration did not return a valid appId/id (appId='$uiAppId', id='$uiObjectId')."
    }

    # Build SPA redirectUris + delegated permission grant via Microsoft Graph PATCH (CLI does not
    # expose SPA platform directly outside of `az ad app create --platform spa` which is preview).
    $spaPayload = @{
        spa = @{
            redirectUris = @($UiRedirectUris)
        }
        web = @{
            logoutUrl                   = $UiPostLogoutRedirectUris[0]
            implicitGrantSettings       = @{
                enableAccessTokenIssuance = $false
                enableIdTokenIssuance     = $false
            }
        }
        requiredResourceAccess = @(@{
            resourceAppId  = $apiApp.AppId
            resourceAccess = @(@{
                id   = (Invoke-AzJson @('ad', 'app', 'show', '--id', $apiApp.AppId, '--query', "api.oauth2PermissionScopes[?value=='$($apiApp.ScopeName)'].id | [0]"))
                type = 'Scope'
            })
        }, @{
            # Microsoft Graph openid+profile+email+offline_access for UI sign-in.
            resourceAppId  = '00000003-0000-0000-c000-000000000000'
            resourceAccess = @(
                @{ id = '37f7f235-527c-4136-accd-4a02d197296e'; type = 'Scope' }, # openid
                @{ id = '14dad69e-099b-42c9-810b-d002981feec1'; type = 'Scope' }, # profile
                @{ id = '64a6cdd6-aab1-4aaf-94b8-3cc8405e90d0'; type = 'Scope' }, # email
                @{ id = '7427e0e9-2fba-42fe-b0c0-848c9e6a8182'; type = 'Scope' }  # offline_access
            )
        })
    }
    $jsonPath = New-TemporaryFile
    try {
        $spaPayload | ConvertTo-Json -Depth 10 | Set-Content -Path $jsonPath -Encoding UTF8
        & az rest --method PATCH --uri "https://graph.microsoft.com/v1.0/applications/$uiObjectId" `
            --headers 'Content-Type=application/json' --body "@$jsonPath" --only-show-errors | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw 'Failed to update UI app registration via Microsoft Graph.'
        }
    } finally {
        Remove-Item $jsonPath -ErrorAction SilentlyContinue
    }

    $sp = Invoke-AzJson @('ad', 'sp', 'list', '--filter', "appId eq '$uiAppId'", '--query', '[0]')
    if (-not $sp) {
        Write-Host 'Creating service principal for UI app ...' -ForegroundColor Green
        Invoke-AzJson @('ad', 'sp', 'create', '--id', $uiAppId) | Out-Null
    }

    return [pscustomobject]@{
        AppId    = $uiAppId
        ObjectId = $uiObjectId
    }
}

function Ensure-ApiClientSecret([pscustomobject] $apiApp) {
    Write-Section "Minting API app client secret"
    $existing = Invoke-AzJson @('ad', 'app', 'credential', 'list', '--id', $apiApp.AppId)
    $nonExpired = $false
    if ($existing) {
        $now = [DateTime]::UtcNow
        foreach ($cred in $existing) {
            try {
                $end = [DateTime]::Parse($cred.endDateTime)
                if ($end -gt $now.AddDays(7)) {
                    $nonExpired = $true
                    break
                }
            } catch { }
        }
    }
    if ($nonExpired -and -not $RotateClientSecret) {
        Write-Host 'Existing client secret detected (>7d remaining). Skipping rotation.' -ForegroundColor DarkGray
        Write-Host 'Re-run with -RotateClientSecret to mint a new secret.' -ForegroundColor DarkGray
        return $null
    }

    $newSecret = Invoke-AzJson @('ad', 'app', 'credential', 'reset', '--id', $apiApp.AppId, '--append', '--years', '1', '--display-name', "$ClientSecretDisplayNamePrefix-$(Get-Date -Format yyyyMMdd-HHmm)")
    if (-not $newSecret -or -not $newSecret.password) {
        throw 'Failed to mint API client secret.'
    }
    return $newSecret.password
}

function New-JwtSigningKey {
    $bytes = New-Object byte[] 64
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return [Convert]::ToBase64String($bytes)
}

function Update-AuthConfigFile([pscustomobject] $apiApp, [pscustomobject] $uiApp) {
    Write-Section "Updating api/config/auth.config.json"
    $configPath = Join-Path -Path (Resolve-Path '.').Path -ChildPath 'api/config/auth.config.json'
    $domainConfigPath = Join-Path -Path (Resolve-Path '.').Path -ChildPath 'src/config/auth-domain.json'
    if (-not (Test-Path $configPath)) {
        throw "Cannot locate $configPath. Run this script from the repository root."
    }
    $config = Get-Content $configPath -Raw | ConvertFrom-Json
    $internalDomains = @()
    if (Test-Path $domainConfigPath) {
        try {
            $domainCfg = Get-Content $domainConfigPath -Raw | ConvertFrom-Json
            if ($domainCfg.PSObject.Properties.Match('internalDomains').Count -and $domainCfg.internalDomains) {
                $internalDomains = @($domainCfg.internalDomains | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
            }
        } catch {
            Write-Host "Warning: failed to parse $domainConfigPath; using existing auth domains." -ForegroundColor DarkYellow
        }
    }
    $config.internal.uiClientId = $uiApp.AppId
    $config.internal.apiClientId = $apiApp.AppId
    $config.internal.apiAppIdUri = $apiApp.IdentifierUri
    $config.internal.tenantId = $TenantId
    if ($internalDomains.Count -gt 0) {
        $config.internalDomains = $internalDomains
    }
    $config | ConvertTo-Json -Depth 10 | Set-Content -Path $configPath -Encoding UTF8

    foreach ($profile in @(
        'src/config/app-config.json',
        'src/config/profiles/prod.app-config.json',
        'src/config/profiles/dev.app-config.json',
        'src/config/profiles/local.app-config.json'
    )) {
        $profilePath = Join-Path -Path (Resolve-Path '.').Path -ChildPath $profile
        if (-not (Test-Path $profilePath)) { continue }
        $profileJson = Get-Content $profilePath -Raw | ConvertFrom-Json
        if (-not $profileJson.PSObject.Properties.Match('auth').Count) { continue }
        $profileJson.auth.uiClientId  = $uiApp.AppId
        $profileJson.auth.apiClientId = $apiApp.AppId
        $profileJson.auth.apiAppIdUri = $apiApp.IdentifierUri
        $profileJson.auth.tenantId    = $TenantId
        if ($internalDomains.Count -gt 0) {
            $profileJson.auth.internalDomains = $internalDomains
        }
        if (-not $profileJson.auth.scopes -or $profileJson.auth.scopes.Count -eq 0) {
            $profileJson.auth.scopes = @($apiApp.ScopeFqn)
        }
        $profileJson | ConvertTo-Json -Depth 12 | Set-Content -Path $profilePath -Encoding UTF8
    }
    Write-Host 'Auth config + Angular profiles updated with new IDs.' -ForegroundColor Green
}

function Push-GitHubSecrets([hashtable] $secrets) {
    if ($SkipSecretUpload) {
        Write-Section 'Skipping GitHub secret upload (-SkipSecretUpload set).'
        Write-Host 'Set the following GitHub secrets manually before deploying:'
        foreach ($k in $secrets.Keys) {
            $value = $secrets[$k]
            $masked = if ($value) { ('*' * [Math]::Min(8, $value.Length)) } else { '<empty>' }
            Write-Host ("  {0}={1}" -f $k, $masked) -ForegroundColor DarkGray
        }
        return
    }

    Write-Section 'Pushing GitHub repository secrets'
    foreach ($k in $secrets.Keys) {
        $value = $secrets[$k]
        if ([string]::IsNullOrWhiteSpace($value)) {
            Write-Host "  Skipping $k (empty value)." -ForegroundColor DarkYellow
            continue
        }
        $value | & gh secret set $k --repo $RepoSlug --body - | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to push secret $k."
        }
        Write-Host "  Pushed $k" -ForegroundColor Green
    }
}

# --- Main -----------------------------------------------------------------------------------------
Ensure-AzCli
Ensure-GhCli

$apiApp = Ensure-ApiAppRegistration
$uiApp  = Ensure-UiAppRegistration -apiApp $apiApp
$apiClientSecret = Ensure-ApiClientSecret -apiApp $apiApp
$jwtSigningKey   = New-JwtSigningKey

Update-AuthConfigFile -apiApp $apiApp -uiApp $uiApp

$smtpPasswordValue = $null
if ($SmtpPasswordEnvVar) {
    $smtpPasswordValue = [System.Environment]::GetEnvironmentVariable($SmtpPasswordEnvVar)
}

$secrets = [ordered]@{
    AUTH_JWT_SIGNING_KEY           = $jwtSigningKey
    AUTH_ENTRA_TENANT_ID           = $TenantId
    AUTH_ENTRA_UI_CLIENT_ID        = $uiApp.AppId
    AUTH_ENTRA_API_CLIENT_ID       = $apiApp.AppId
    AUTH_ENTRA_API_APP_ID_URI      = $apiApp.IdentifierUri
    AUTH_ENTRA_API_SCOPE           = $apiApp.ScopeFqn
}
if ($apiClientSecret) {
    $secrets['AUTH_ENTRA_API_CLIENT_SECRET'] = $apiClientSecret
}
if ($SmtpHost)     { $secrets['AUTH_SMTP_HOST']     = $SmtpHost }
if ($SmtpPort)     { $secrets['AUTH_SMTP_PORT']     = "$SmtpPort" }
if ($SmtpUsername) { $secrets['AUTH_SMTP_USERNAME'] = $SmtpUsername }
if ($SmtpFrom)     { $secrets['AUTH_SMTP_FROM']     = $SmtpFrom }
if ($smtpPasswordValue) { $secrets['AUTH_SMTP_PASSWORD'] = $smtpPasswordValue }

Push-GitHubSecrets -secrets $secrets

Write-Section 'Bootstrap complete'
Write-Host ''
Write-Host 'Summary:'
Write-Host ("  Tenant       : {0}" -f $TenantId)
Write-Host ("  API app id   : {0}" -f $apiApp.AppId)
Write-Host ("  API app uri  : {0}" -f $apiApp.IdentifierUri)
Write-Host ("  API scope    : {0}" -f $apiApp.ScopeFqn)
Write-Host ("  UI app id    : {0}" -f $uiApp.AppId)
Write-Host ''
Write-Host 'Next steps:'
Write-Host '  1. (If using SMTP) Set AUTH_SMTP_PASSWORD as a GitHub repository secret manually.'
Write-Host '  2. Re-run the API deploy workflow (.github/workflows/04-dataflow-deploy-api.yml) so the new app settings flow through.'
Write-Host '  3. Re-run the UI deploy workflow (.github/workflows/05-dataflow-deploy-ui.yml) so sync_fabric_ui_config.py picks up the new client IDs.'
Write-Host ('  4. Grant tenant admin consent on the UI app (Entra portal -> Enterprise applications -> {0} -> Permissions -> Grant admin consent).' -f $UiAppName)
