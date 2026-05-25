<#
.SYNOPSIS
    Bootstraps Microsoft Entra ID app registrations + GitHub Actions OIDC federated identity.

.DESCRIPTION
    Thin orchestrator that runs the two existing identity bootstrap scripts in order:

      1. scripts/bootstrap_entra_auth.ps1
         - Creates API + UI SPA app registrations in the tenant
         - Mints API client secret + HS256 JWT signing key
         - Updates api/config/auth.config.json + Angular profiles
         - Pushes AUTH_* GitHub repo secrets

      2. scripts/bootstrap_github_secrets_and_rbac.ps1
         - Creates the github-actions-main federated credential on the OIDC UAMI
         - Assigns Contributor + User Access Administrator on the RG to the OIDC UAMI
         - Assigns "Cognitive Services OpenAI User" on the Foundry project to the runtime UAMI
         - Grants the OIDC UAMI workspace admin on the Fabric workspace (Power BI REST API)
         - Pushes AZURE_*, AZURE_FOUNDRY_*, AZURE_WEBAPP_* GitHub repo secrets

    Prerequisites:
      - 01_provision_infra.ps1 has completed (UAMIs + web apps exist)
      - az CLI signed in (Application Administrator + RG Owner)
      - gh CLI signed in (admin:repo scope)
      - You are running this from the repository root

.PARAMETER ConfigPath
    Path to azure.config.json (default: deployments/config/azure.config.json).

.PARAMETER SkipEntra
    Skip the Entra app registration step (useful for re-running just the GitHub OIDC half).

.PARAMETER SkipGitHub
    Skip the GitHub OIDC / repo secrets step.

.PARAMETER SmtpHost / SmtpUsername / SmtpFrom / SmtpPasswordEnvVar
    Optional SMTP settings forwarded to bootstrap_entra_auth.ps1 for OTP email delivery.

.EXAMPLE
    pwsh -File scripts/deploy/02_bootstrap_identity.ps1

.EXAMPLE
    pwsh -File scripts/deploy/02_bootstrap_identity.ps1 -SkipEntra   # re-run only the GitHub half
#>
[CmdletBinding()]
param(
    [string]$ConfigPath = 'deployments/config/azure.config.json',
    [switch]$SkipEntra,
    [switch]$SkipGitHub,
    [string]$SmtpHost,
    [string]$SmtpUsername,
    [string]$SmtpFrom = 'fabriciq-noreply@example.com',
    [Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingPlainTextForPassword', '',
        Justification = 'This is the NAME of an environment variable, not the password itself.')]
    [string]$SmtpPasswordEnvVar = 'AUTH_SMTP_PASSWORD'
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path $ConfigPath)) {
    throw "Config file not found: $ConfigPath. Run scripts/deploy/01_provision_infra.ps1 first."
}

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Push-Location $repoRoot
try {
    Write-Host ''
    Write-Host ('=' * 70) -ForegroundColor Cyan
    Write-Host ' 02_bootstrap_identity -- Entra + GitHub OIDC' -ForegroundColor Cyan
    Write-Host ('=' * 70) -ForegroundColor Cyan

    # ---- 1. Entra app registrations + auth config ----
    if (-not $SkipEntra) {
        Write-Host ''
        Write-Host '--- bootstrap_entra_auth.ps1 ---' -ForegroundColor Green
        $entraArgs = @('-AzureConfigPath', $ConfigPath)
        if ($SmtpHost)     { $entraArgs += @('-SmtpHost', $SmtpHost) }
        if ($SmtpUsername) { $entraArgs += @('-SmtpUsername', $SmtpUsername) }
        if ($SmtpFrom)     { $entraArgs += @('-SmtpFrom', $SmtpFrom) }
        if ($SmtpPasswordEnvVar) { $entraArgs += @('-SmtpPasswordEnvVar', $SmtpPasswordEnvVar) }
        & pwsh -NoProfile -File scripts/bootstrap_entra_auth.ps1 @entraArgs
        if ($LASTEXITCODE -ne 0) {
            throw "bootstrap_entra_auth.ps1 failed (exit $LASTEXITCODE)."
        }
    } else {
        Write-Host 'Skipping Entra bootstrap (-SkipEntra).' -ForegroundColor DarkYellow
    }

    # ---- 2. GitHub OIDC federated credential + RBAC + repo secrets ----
    if (-not $SkipGitHub) {
        Write-Host ''
        Write-Host '--- bootstrap_github_secrets_and_rbac.ps1 ---' -ForegroundColor Green
        & pwsh -NoProfile -File scripts/bootstrap_github_secrets_and_rbac.ps1 -AzureConfigPath $ConfigPath
        if ($LASTEXITCODE -ne 0) {
            throw "bootstrap_github_secrets_and_rbac.ps1 failed (exit $LASTEXITCODE)."
        }
    } else {
        Write-Host 'Skipping GitHub OIDC bootstrap (-SkipGitHub).' -ForegroundColor DarkYellow
    }
} finally {
    Pop-Location
}

Write-Host ''
Write-Host ('=' * 70) -ForegroundColor Cyan
Write-Host ' DONE -- Identity provisioned' -ForegroundColor Cyan
Write-Host ('=' * 70) -ForegroundColor Cyan
Write-Host ''
Write-Host 'Smoke tests:' -ForegroundColor Green
Write-Host '  gh secret list | grep -E "AZURE_CLIENT_ID|AZURE_TENANT_ID|AUTH_ENTRA_UI_CLIENT_ID|AZURE_FOUNDRY_PROJECT_RESOURCE_ID"'
Write-Host '  az identity federated-credential list --resource-group <rg> --identity-name <oidc-uami> --query "[].subject"'
Write-Host '  az role assignment list --assignee <oidc-uami-principal> --query "[].roleDefinitionName"'
Write-Host '  Expect to see: github-actions-main, Contributor, User Access Administrator'
Write-Host ''
Write-Host 'Next: scripts/deploy/03_deploy_application.ps1' -ForegroundColor Cyan
