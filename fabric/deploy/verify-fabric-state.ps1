param(
    [string]$TargetConfigPath = "fabric/config/deployment.target.json",
    [string]$RuntimeConfigPath = "fabric/config/runtime.config.json",
    [switch]$RequirePowerBiArtifacts,
    [switch]$ValidateLakehouseTables,
    [string[]]$RequiredLakehouseTables = @("zspm_shortages")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-JsonFile {
    param([Parameter(Mandatory = $true)][string]$Path)

    if (-not (Test-Path -Path $Path)) {
        throw "Configuration file not found: $Path"
    }

    return Get-Content -Path $Path -Raw | ConvertFrom-Json
}

function Invoke-FabricApi {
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

    return Invoke-RestMethod -Method $Method -Uri $Url -Headers $headers -Body ($Body | ConvertTo-Json -Depth 20) -ContentType "application/json"
}

function Get-FabricItemByName {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$DisplayName,
        [Parameter(Mandatory = $true)][string]$Type,
        [Parameter(Mandatory = $true)][string]$Token
    )

    $items = Invoke-FabricApi -Method "GET" -Url "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items" -Token $Token
    return $items.value | Where-Object { $_.displayName -eq $DisplayName -and $_.type -eq $Type } | Select-Object -First 1
}

function Assert-FabricItemExists {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$DisplayName,
        [Parameter(Mandatory = $true)][string]$Type,
        [Parameter(Mandatory = $true)][string]$Token
    )

    $item = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token
    if ($null -eq $item) {
        throw "Required Fabric item missing: $Type '$DisplayName'"
    }

    Write-Host "Verified Fabric item: $Type '$DisplayName' (id: $($item.id))" -ForegroundColor Green
    return $item
}

function Assert-OneLakeFileExists {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceName,
        [Parameter(Mandatory = $true)][string]$LakehouseName,
        [Parameter(Mandatory = $true)][string]$RelativePath,
        [Parameter(Mandatory = $true)][string]$Token
    )

    $escapedWorkspace = [Uri]::EscapeDataString($WorkspaceName)
    $escapedLakehouse = [Uri]::EscapeDataString("$LakehouseName.Lakehouse")
    $uri = "https://onelake.dfs.fabric.microsoft.com/$escapedWorkspace/$escapedLakehouse/Files/$RelativePath"

    try {
        Invoke-WebRequest -Method Head -Uri $uri -Headers @{ Authorization = "Bearer $Token" } -UseBasicParsing | Out-Null
        Write-Host "Verified OneLake file: $RelativePath" -ForegroundColor Green
    } catch {
        throw "Required OneLake file missing: $RelativePath. $($_.Exception.Message)"
    }
}

function Get-LakehouseTableNames {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$LakehouseId,
        [Parameter(Mandatory = $true)][string]$Token
    )

    $response = Invoke-FabricApi -Method "GET" -Url "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/lakehouses/$LakehouseId/tables" -Token $Token
    $tableRows = @()
    if ($response.data) {
        $tableRows = @($response.data)
    }

    $names = New-Object System.Collections.Generic.List[string]
    foreach ($row in $tableRows) {
        $name = $null
        if ($row.PSObject.Properties.Name -contains "name") {
            $name = [string]$row.name
        }
        if ([string]::IsNullOrWhiteSpace($name) -and ($row.PSObject.Properties.Name -contains "tableName")) {
            $name = [string]$row.tableName
        }
        if ([string]::IsNullOrWhiteSpace($name) -and ($row.PSObject.Properties.Name -contains "schema" -and $row.PSObject.Properties.Name -contains "table")) {
            $name = ([string]$row.schema + "." + [string]$row.table)
        }

        if (-not [string]::IsNullOrWhiteSpace($name)) {
            $names.Add($name.ToLowerInvariant()) | Out-Null
        }
    }

    return @($names)
}

$target = Get-JsonFile -Path $TargetConfigPath
$runtime = Get-JsonFile -Path $RuntimeConfigPath

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw "Azure CLI not found. Install Azure CLI and sign in first."
}

Write-Host "Verifying Fabric deployment state..." -ForegroundColor Cyan

az account set --subscription $target.subscriptionId | Out-Null
$fabricToken = az account get-access-token --resource "https://analysis.windows.net/powerbi/api" --query accessToken -o tsv
$storageToken = az account get-access-token --resource "https://storage.azure.com/" --query accessToken -o tsv
if ([string]::IsNullOrWhiteSpace($fabricToken) -or [string]::IsNullOrWhiteSpace($storageToken)) {
    throw "Unable to acquire required Azure tokens for verification."
}

$workspaceId = [string]$target.workspaceId
$workspace = Invoke-FabricApi -Method "GET" -Url "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId" -Token $fabricToken
$workspaceName = [string]$workspace.displayName
if ([string]::IsNullOrWhiteSpace($workspaceName)) {
    throw "Unable to resolve workspace display name for verification."
}

$lakehouseName = [string]$runtime.workspace.lakehouse
$warehouseName = [string]$runtime.workspace.warehouse
$semanticName = [string]$runtime.workspace.semanticModel

$lakehouseItem = Assert-FabricItemExists -WorkspaceId $workspaceId -DisplayName $lakehouseName -Type "Lakehouse" -Token $fabricToken
Assert-FabricItemExists -WorkspaceId $workspaceId -DisplayName $warehouseName -Type "Warehouse" -Token $fabricToken | Out-Null
if (-not [string]::IsNullOrWhiteSpace($semanticName)) {
    Assert-FabricItemExists -WorkspaceId $workspaceId -DisplayName $semanticName -Type "SemanticModel" -Token $fabricToken | Out-Null
}

Assert-OneLakeFileExists -WorkspaceName $workspaceName -LakehouseName $lakehouseName -RelativePath "deployment/ontology/fabric_iq_ontology.ttl" -Token $storageToken
Assert-OneLakeFileExists -WorkspaceName $workspaceName -LakehouseName $lakehouseName -RelativePath "deployment/semantic-model/fabric_iq_semantic_model.json" -Token $storageToken
Assert-OneLakeFileExists -WorkspaceName $workspaceName -LakehouseName $lakehouseName -RelativePath "deployment/output/objects/object_generation_manifest.json" -Token $storageToken
Assert-OneLakeFileExists -WorkspaceName $workspaceName -LakehouseName $lakehouseName -RelativePath "deployment/output/objects/ecc.zspm_shortages.csv" -Token $storageToken

if ($ValidateLakehouseTables) {
    Write-Host "Validating Lakehouse table registration..." -ForegroundColor Cyan
    $lakehouseId = [string]$lakehouseItem.id
    $tableNames = @(Get-LakehouseTableNames -WorkspaceId $workspaceId -LakehouseId $lakehouseId -Token $fabricToken)
    if ($tableNames.Count -eq 0) {
        throw "Lakehouse table list is empty. Data files are present but no tables are registered in Lakehouse metadata."
    }

    foreach ($required in $RequiredLakehouseTables) {
        if ([string]::IsNullOrWhiteSpace($required)) {
            continue
        }

        $normalized = $required.ToLowerInvariant()
        $alternatives = @($normalized, $normalized.Replace(".", "_"))
        if ($normalized.Contains(".")) {
            $alternatives += $normalized.Split('.', 2)[1]
        }

        $matched = $false
        foreach ($candidate in $alternatives | Select-Object -Unique) {
            if ($tableNames -contains $candidate) {
                $matched = $true
                break
            }
        }

        if (-not $matched) {
            throw "Required Lakehouse table missing: $required"
        }
    }

    Write-Host "Lakehouse table verification passed. Tables discovered: $($tableNames.Count)" -ForegroundColor Green
}

if ($RequirePowerBiArtifacts) {
    Write-Host "Validating report/dashboard artifact contracts..." -ForegroundColor Cyan

    $repoPbix = @(Get-ChildItem -Path "fabric/reports" -File -Filter "*.pbix" -Recurse -ErrorAction SilentlyContinue)
    $repoPbir = @(Get-ChildItem -Path "fabric/reports" -File -Filter "*.pbir" -Recurse -ErrorAction SilentlyContinue)
    if (($repoPbix.Count -eq 0) -and ($repoPbir.Count -eq 0)) {
        throw "No PBIX/PBIR files found in fabric/reports. Add at least one report artifact to complete end-to-end deployment."
    }

    $repoDashboards = @(Get-ChildItem -Path "fabric/dashboards" -File -Filter "*.json" -Recurse -ErrorAction SilentlyContinue)
    if ($repoDashboards.Count -eq 0) {
        throw "No dashboard JSON files found in fabric/dashboards. Add dashboard definitions to complete end-to-end deployment."
    }

    foreach ($pbix in $repoPbix) {
        $reportName = [System.IO.Path]::GetFileNameWithoutExtension($pbix.Name)
        Assert-FabricItemExists -WorkspaceId $workspaceId -DisplayName $reportName -Type "Report" -Token $fabricToken | Out-Null
    }

    foreach ($pbir in $repoPbir) {
        $reportName = [System.IO.Path]::GetFileNameWithoutExtension($pbir.Name)
        Assert-FabricItemExists -WorkspaceId $workspaceId -DisplayName $reportName -Type "Report" -Token $fabricToken | Out-Null
    }

    foreach ($dash in $repoDashboards) {
        $definition = Get-Content -Path $dash.FullName -Raw | ConvertFrom-Json
        $dashboardName = if ($definition.displayName) { [string]$definition.displayName } elseif ($definition.name) { [string]$definition.name } else { [System.IO.Path]::GetFileNameWithoutExtension($dash.Name) }
        if ([string]::IsNullOrWhiteSpace($dashboardName)) {
            throw "Unable to resolve dashboard display name from definition: $($dash.FullName)"
        }

        $dashboards = Invoke-RestMethod -Method Get -Uri "https://api.powerbi.com/v1.0/myorg/groups/$workspaceId/dashboards" -Headers @{ Authorization = "Bearer $fabricToken" }
        $existing = $dashboards.value | Where-Object { $_.displayName -eq $dashboardName } | Select-Object -First 1
        if ($null -eq $existing) {
            throw "Required dashboard missing in workspace: $dashboardName"
        }

        Write-Host "Verified dashboard: $dashboardName (id: $($existing.id))" -ForegroundColor Green
    }
}

Write-Host "Fabric deployment state verification completed successfully." -ForegroundColor Green
