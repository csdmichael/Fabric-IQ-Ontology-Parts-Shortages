param(
    [Parameter(Mandatory = $true)][string]$LakehouseUrl,
    [string]$ManifestPath = "fabric/output/objects/object_generation_manifest.json",
    [switch]$WhatIf
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-FabricToken {
    if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
        throw "Azure CLI not found. Install Azure CLI and sign in first."
    }

    $token = az account get-access-token --resource "https://analysis.windows.net/powerbi/api" --query accessToken -o tsv
    if ([string]::IsNullOrWhiteSpace($token)) {
        throw "Failed to acquire Fabric access token. Run 'az login' first."
    }
    return $token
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

function Invoke-FabricApiRaw {
    param(
        [Parameter(Mandatory = $true)][string]$Method,
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Token,
        [object]$Body = $null
    )

    $headers = @{ Authorization = "Bearer $Token" }
    if ($null -eq $Body) {
        return Invoke-WebRequest -Method $Method -Uri $Url -Headers $headers -UseBasicParsing
    }

    $payload = if ($Body -is [string]) { $Body } else { $Body | ConvertTo-Json -Depth 20 }
    return Invoke-WebRequest -Method $Method -Uri $Url -Headers $headers -Body $payload -ContentType "application/json" -UseBasicParsing
}

function Resolve-OperationUrl {
    param([Parameter(Mandatory = $true)]$Response)

    $location = [string]$Response.Headers["Location"]
    if (-not [string]::IsNullOrWhiteSpace($location)) {
        return $location
    }

    $operationId = [string]$Response.Headers["x-ms-operation-id"]
    if (-not [string]::IsNullOrWhiteSpace($operationId)) {
        return "https://api.fabric.microsoft.com/v1/operations/$operationId"
    }

    return $null
}

function Wait-Operation {
    param(
        [Parameter(Mandatory = $true)][string]$OperationUrl,
        [Parameter(Mandatory = $true)][string]$Token,
        [int]$TimeoutMinutes = 30
    )

    $deadline = (Get-Date).AddMinutes($TimeoutMinutes)
    do {
        $result = Invoke-FabricApi -Method "GET" -Url $OperationUrl -Token $Token
        $status = [string]$result.status
        switch ($status.ToLowerInvariant()) {
            "succeeded" { return }
            "failed" { throw "Operation failed: $OperationUrl" }
            "cancelled" { throw "Operation cancelled: $OperationUrl" }
            default { Start-Sleep -Seconds 8 }
        }
    } while ((Get-Date) -lt $deadline)

    throw "Timed out waiting for operation: $OperationUrl"
}

function Parse-LakehouseUrl {
    param([Parameter(Mandatory = $true)][string]$Url)

    $m = [regex]::Match($Url, "/groups/([^/]+)/lakehouses/([^\?]+)")
    if (-not $m.Success) {
        throw "Could not parse workspaceId/lakehouseId from URL: $Url"
    }

    return @{
        workspaceId = $m.Groups[1].Value
        lakehouseId = $m.Groups[2].Value
    }
}

$ids = Parse-LakehouseUrl -Url $LakehouseUrl
$workspaceId = [string]$ids.workspaceId
$lakehouseId = [string]$ids.lakehouseId

if (-not (Test-Path -Path $ManifestPath)) {
    throw "Manifest not found: $ManifestPath"
}

$manifest = Get-Content -Path $ManifestPath -Raw | ConvertFrom-Json
$tablesToLoad = @($manifest.objects | Where-Object { $_.source -eq "customer_csv" })
if ($tablesToLoad.Count -eq 0) {
    throw "Manifest has no customer_csv objects: $ManifestPath"
}

$nonCustomerObjects = @($manifest.objects | Where-Object { $_.source -ne "customer_csv" })
if ($nonCustomerObjects.Count -gt 0) {
    throw "Manifest contains non-customer objects. Regenerate with strict mode using scripts/sync_customer_contract.py"
}

$token = Get-FabricToken

Write-Host "Reset target lakehouse: workspace=$workspaceId lakehouse=$lakehouseId" -ForegroundColor Cyan

# 1) Delete existing tables.
$existing = Invoke-FabricApi -Method "GET" -Url "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId/lakehouses/$lakehouseId/tables?maxResults=100" -Token $token
$existingRows = @()
if ($existing.data) {
    $existingRows = @($existing.data)
}

foreach ($row in $existingRows) {
    $tableName = [string]$row.name
    $schemaName = "dbo"
    if ($row.PSObject.Properties.Name -contains "schema") {
        $schemaValue = [string]$row.schema
        if (-not [string]::IsNullOrWhiteSpace($schemaValue)) {
            $schemaName = $schemaValue
        }
    }
    if ([string]::IsNullOrWhiteSpace($tableName)) {
        continue
    }

    $delUrl = "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId/lakehouses/$lakehouseId/tables/$([Uri]::EscapeDataString($tableName))?schema=$([Uri]::EscapeDataString($schemaName))"
    if ($WhatIf) {
        Write-Host "[WhatIf] DELETE $schemaName.$tableName"
        continue
    }

    try {
        $deleteResponse = Invoke-FabricApiRaw -Method "DELETE" -Url $delUrl -Token $token
        $opUrl = Resolve-OperationUrl -Response $deleteResponse
        if (-not [string]::IsNullOrWhiteSpace([string]$opUrl)) {
            Wait-Operation -OperationUrl $opUrl -Token $token -TimeoutMinutes 10
        }
        Write-Host "Deleted: $schemaName.$tableName" -ForegroundColor Yellow
    } catch {
        Write-Warning "Delete failed for $schemaName.$tableName; continuing. $($_.Exception.Message)"
    }
}

# 2) Recreate by loading CSVs from deployment path.
foreach ($obj in $tablesToLoad) {
    $fullTable = [string]$obj.table
    if ([string]::IsNullOrWhiteSpace($fullTable) -or ($fullTable -notmatch "\.")) {
        continue
    }

    $parts = $fullTable.Split('.', 2)
    $schemaName = [string]$parts[0]
    $tableName = [string]$parts[1]
    $relativePath = "Files/deployment/output/objects/$fullTable.csv"

    $loadUrl = "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId/lakehouses/$lakehouseId/tables/$([Uri]::EscapeDataString($tableName))/load?schema=$([Uri]::EscapeDataString($schemaName))"
    $loadBody = @{
        relativePath = $relativePath
        pathType = "File"
        mode = "Overwrite"
        recursive = $false
        formatOptions = @{
            format = "Csv"
            header = $true
            delimiter = ","
        }
    }

    if ($WhatIf) {
        Write-Host "[WhatIf] LOAD $fullTable from $relativePath"
        continue
    }

    $loadResponse = Invoke-FabricApiRaw -Method "POST" -Url $loadUrl -Token $token -Body $loadBody
    $opUrl = Resolve-OperationUrl -Response $loadResponse
    if ([string]::IsNullOrWhiteSpace([string]$opUrl)) {
        throw "Load did not return operation URL for $fullTable"
    }
    Wait-Operation -OperationUrl $opUrl -Token $token -TimeoutMinutes 20
    Write-Host "Loaded: $fullTable" -ForegroundColor Green
}

Write-Host "Lakehouse reset + reload completed from manifest '$ManifestPath'." -ForegroundColor Green
