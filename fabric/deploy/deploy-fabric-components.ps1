param(
    [string]$TargetConfigPath = "fabric/config/deployment.target.json",
    [string]$RuntimeConfigPath = "fabric/config/runtime.config.json",
    [switch]$WhatIf
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-JsonFile {
    param([string]$Path)
    if (-not (Test-Path -Path $Path)) {
        throw "Configuration file not found: $Path"
    }

    return Get-Content -Path $Path -Raw | ConvertFrom-Json
}

function Invoke-PowerBiApi {
    param(
        [Parameter(Mandatory = $true)][string]$Method,
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Token,
        [object]$Body = $null
    )

    $headers = @{ Authorization = "Bearer $Token" }
    if ($null -eq $Body) {
        return Invoke-RestMethod -Method $Method -Uri $Url -Headers $headers
    }

    return Invoke-RestMethod -Method $Method -Uri $Url -Headers $headers -Body ($Body | ConvertTo-Json -Depth 10) -ContentType "application/json"
}

function Get-FabricItemByName {
    param(
        [string]$WorkspaceId,
        [string]$DisplayName,
        [string]$Type,
        [string]$Token
    )

    $url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items"
    $response = Invoke-PowerBiApi -Method "GET" -Url $url -Token $Token
    if ([string]::IsNullOrWhiteSpace($Type)) {
        return $response.value | Where-Object { $_.displayName -eq $DisplayName } | Select-Object -First 1
    }

    return $response.value | Where-Object { $_.displayName -eq $DisplayName -and $_.type -eq $Type } | Select-Object -First 1
}

function Assert-FabricItemExists {
    param(
        [string]$WorkspaceId,
        [string]$DisplayName,
        [string]$Type,
        [string]$Token
    )

    $item = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token
    if ($null -eq $item) {
        throw "Missing required Fabric item: $Type '$DisplayName'."
    }

    Write-Host "Verified: $Type '$DisplayName' (id: $($item.id))" -ForegroundColor Green
}

function Ensure-FabricItem {
    param(
        [string]$WorkspaceId,
        [string]$DisplayName,
        [string]$Type,
        [string]$Token,
        [bool]$DryRun
    )

    $existing = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token
    if ($null -ne $existing) {
        Write-Host "Exists: $Type '$DisplayName' (id: $($existing.id))" -ForegroundColor Green
        return $existing
    }

    if ($DryRun) {
        Write-Host "[WhatIf] Would create $Type '$DisplayName'" -ForegroundColor Yellow
        return $null
    }

    $url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items"
    $body = @{
        displayName = $DisplayName
        type = $Type
    }

    $created = Invoke-PowerBiApi -Method "POST" -Url $url -Token $Token -Body $body
    Write-Host "Created: $Type '$DisplayName'" -ForegroundColor Cyan
    return $created
}

$target = Get-JsonFile -Path $TargetConfigPath
$runtime = Get-JsonFile -Path $RuntimeConfigPath

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw "Azure CLI not found. Install Azure CLI and sign in before deployment."
}

Write-Host "Setting Azure subscription context..." -ForegroundColor Cyan
az account set --subscription $target.subscriptionId | Out-Null

Write-Host "Requesting Power BI/Fabric access token..." -ForegroundColor Cyan
$token = az account get-access-token --resource "https://analysis.windows.net/powerbi/api" --query accessToken -o tsv
if (-not $token) {
    throw "Unable to acquire access token. Run 'az login --tenant $($target.tenantId)' and retry."
}

Write-Host "Validating workspace access..." -ForegroundColor Cyan
$workspace = Invoke-PowerBiApi -Method "GET" -Url "https://api.fabric.microsoft.com/v1/workspaces/$($target.workspaceId)" -Token $token
$workspaceId = if ($workspace.id) { $workspace.id } elseif ($workspace.workspaceId) { $workspace.workspaceId } else { $null }
if ($workspaceId -ne $target.workspaceId) {
    throw "Workspace validation failed for $($target.workspaceId). Ensure the GitHub OIDC service principal is granted Fabric workspace access."
}

Write-Host "Workspace resolved: $($workspace.displayName)" -ForegroundColor Green
Write-Host "Power BI URL: $($target.powerBiUrl)" -ForegroundColor DarkGray

$dryRun = [bool]$WhatIf

$artifactRoot = Resolve-Path "fabric"
$semanticModelPath = Join-Path $artifactRoot "semantic-model/fabric_iq_semantic_model.json"

$semanticModelName = $null
if ($runtime.workspace -and ($runtime.workspace.PSObject.Properties.Name -contains "semanticModel") -and -not [string]::IsNullOrWhiteSpace([string]$runtime.workspace.semanticModel)) {
    $semanticModelName = [string]$runtime.workspace.semanticModel
} elseif ($target.fabricItems -and ($target.fabricItems.PSObject.Properties.Name -contains "semanticModel") -and -not [string]::IsNullOrWhiteSpace([string]$target.fabricItems.semanticModel)) {
    $semanticModelName = [string]$target.fabricItems.semanticModel
}

$reportName = $null
if ($runtime.workspace -and ($runtime.workspace.PSObject.Properties.Name -contains "report") -and -not [string]::IsNullOrWhiteSpace([string]$runtime.workspace.report)) {
    $reportName = [string]$runtime.workspace.report
} elseif ($target.fabricItems -and ($target.fabricItems.PSObject.Properties.Name -contains "report") -and -not [string]::IsNullOrWhiteSpace([string]$target.fabricItems.report)) {
    $reportName = [string]$target.fabricItems.report
}

Write-Host "Ensuring Fabric core items..." -ForegroundColor Cyan
Ensure-FabricItem -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.lakehouse -Type "Lakehouse" -Token $token -DryRun $dryRun | Out-Null
Ensure-FabricItem -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.warehouse -Type "Warehouse" -Token $token -DryRun $dryRun | Out-Null

if (-not [string]::IsNullOrWhiteSpace($semanticModelName) -or -not [string]::IsNullOrWhiteSpace($reportName)) {
    Write-Host "Verifying optional semantic/report items from config..." -ForegroundColor Cyan
    if (-not [string]::IsNullOrWhiteSpace($semanticModelName)) {
        Write-Host "Configured semantic model item: $semanticModelName" -ForegroundColor DarkGray
    }
    if (-not [string]::IsNullOrWhiteSpace($reportName)) {
        Write-Host "Configured report item: $reportName" -ForegroundColor DarkGray
    }
} else {
    Write-Host "No semantic model/report item names configured under runtime.workspace or deployment.target.fabricItems. Skipping item verification for these types." -ForegroundColor Yellow
}

$packagePath = Join-Path $artifactRoot "deploy/fabric-components-package.zip"

if ($dryRun) {
    Write-Host "[WhatIf] Would package deployment artifacts to $packagePath" -ForegroundColor Yellow
} else {
    if (Test-Path $packagePath) {
        Remove-Item -Path $packagePath -Force
    }

    Push-Location $artifactRoot
    try {
        $artifactPaths = @("sql", "ontology", "notebooks", "config", "semantic-model")
        if (Test-Path -Path "reports") {
            $artifactPaths += "reports"
        }

        $tarCommand = $null
        if (Get-Command tar -ErrorAction SilentlyContinue) {
            $tarCommand = "tar"
        } elseif (Get-Command tar.exe -ErrorAction SilentlyContinue) {
            $tarCommand = "tar.exe"
        }

        if ($null -eq $tarCommand) {
            throw "No tar command found in PATH. Install tar/bsdtar or ensure it is available on the runner."
        }

        & $tarCommand -acf "$packagePath" @artifactPaths
    } finally {
        Pop-Location
    }

    Write-Host "Packaged artifacts: $packagePath" -ForegroundColor Green

    Write-Host "Verifying required Fabric items..." -ForegroundColor Cyan
    Assert-FabricItemExists -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.lakehouse -Type "Lakehouse" -Token $token
    Assert-FabricItemExists -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.warehouse -Type "Warehouse" -Token $token
    if (-not [string]::IsNullOrWhiteSpace($semanticModelName)) {
        Assert-FabricItemExists -WorkspaceId $target.workspaceId -DisplayName $semanticModelName -Type "SemanticModel" -Token $token
    }
    if (-not [string]::IsNullOrWhiteSpace($reportName)) {
        Assert-FabricItemExists -WorkspaceId $target.workspaceId -DisplayName $reportName -Type "Report" -Token $token
    }
}

Write-Host "Deployment bootstrap complete." -ForegroundColor Green
Write-Host "Next: Execute SQL in warehouse using fabric/sql/create_lakehouse_tables.sql and run notebooks under fabric/notebooks." -ForegroundColor White
