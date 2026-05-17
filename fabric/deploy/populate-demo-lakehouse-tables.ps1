param(
    [string]$TargetConfigPath = "fabric/config/deployment.target.json",
    [string]$RuntimeConfigPath = "fabric/config/runtime.config.json",
    [string]$LoaderNotebookName = "demo_load_mock_data_to_lakehouse_tables",
    [int]$NotebookTimeoutMinutes = 45,
    [bool]$UpdateLoaderNotebookIfExists = $true,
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

function Resolve-FabricOperationUrl {
    param([Parameter(Mandatory = $true)]$Response)

    $headers = $Response.Headers
    if ($headers) {
        $location = [string]$headers["Location"]
        if (-not [string]::IsNullOrWhiteSpace($location)) {
            return $location
        }

        $operationId = [string]$headers["x-ms-operation-id"]
        if (-not [string]::IsNullOrWhiteSpace($operationId)) {
            return "https://api.fabric.microsoft.com/v1/operations/$operationId"
        }
    }

    return $null
}

function Wait-FabricOperation {
    param(
        [Parameter(Mandatory = $true)][string]$OperationUrl,
        [Parameter(Mandatory = $true)][string]$Token,
        [int]$TimeoutMinutes = 30
    )

    $deadline = (Get-Date).AddMinutes($TimeoutMinutes)
    do {
        $result = Invoke-FabricApi -Method "GET" -Url $OperationUrl -Token $Token
        $status = [string]$result.status
        if (-not [string]::IsNullOrWhiteSpace($status)) {
            switch ($status.ToLowerInvariant()) {
                "succeeded" { return $result }
                "failed" {
                    $detail = if ($result.error) { ($result.error | ConvertTo-Json -Depth 10 -Compress) } else { "No error details returned." }
                    throw "Fabric operation failed. Details: $detail"
                }
                "cancelled" { throw "Fabric operation cancelled." }
            }
        }

        Start-Sleep -Seconds 10
    } while ((Get-Date) -lt $deadline)

    throw "Timed out waiting for Fabric operation: $OperationUrl"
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

$target = Get-JsonFile -Path $TargetConfigPath
$runtime = Get-JsonFile -Path $RuntimeConfigPath

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw "Azure CLI not found. Install Azure CLI and sign in first."
}

Write-Host "[NON-CUSTOMER/DEMO] Starting mock-data Lakehouse table population workflow..." -ForegroundColor Cyan

az account set --subscription $target.subscriptionId | Out-Null
$token = az account get-access-token --resource "https://analysis.windows.net/powerbi/api" --query accessToken -o tsv
if ([string]::IsNullOrWhiteSpace($token)) {
    throw "Failed to acquire Fabric access token."
}

if ($WhatIf) {
    Write-Host "[WhatIf] Would run deploy-fabric-components.ps1 with mock data generation enabled." -ForegroundColor Yellow
} else {
    Write-Host "Step 1/3: Generate and publish mock data artifacts to OneLake deployment paths..." -ForegroundColor Cyan
    $env:FABRICIQ_ENABLE_MOCK_DATA = "true"
    try {
        $shellCommand = if (Get-Command pwsh -ErrorAction SilentlyContinue) {
            "pwsh"
        } elseif (Get-Command powershell -ErrorAction SilentlyContinue) {
            "powershell"
        } else {
            throw "PowerShell host not found. Expected 'pwsh' or 'powershell' in PATH."
        }

        & $shellCommand -NoProfile -ExecutionPolicy Bypass -File "./fabric/deploy/deploy-fabric-components.ps1" -TargetConfigPath $TargetConfigPath -RuntimeConfigPath $RuntimeConfigPath
        if ($LASTEXITCODE -ne 0) {
            throw "deploy-fabric-components.ps1 failed with exit code $LASTEXITCODE"
        }
    } finally {
        Remove-Item Env:FABRICIQ_ENABLE_MOCK_DATA -ErrorAction SilentlyContinue
    }
}

$workspaceId = [string]$target.workspaceId
$lakehouseName = [string]$runtime.workspace.lakehouse
if ([string]::IsNullOrWhiteSpace($workspaceId) -or [string]::IsNullOrWhiteSpace($lakehouseName)) {
    throw "Missing workspaceId or runtime.workspace.lakehouse configuration."
}

$workspace = Invoke-FabricApi -Method "GET" -Url "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId" -Token $token
$workspaceName = [string]$workspace.displayName
if ([string]::IsNullOrWhiteSpace($workspaceName)) {
    throw "Unable to resolve Fabric workspace display name."
}

$lakehouseItem = Get-FabricItemByName -WorkspaceId $workspaceId -DisplayName $lakehouseName -Type "Lakehouse" -Token $token
if ($null -eq $lakehouseItem) {
    throw "Lakehouse '$lakehouseName' was not found in workspace '$workspaceId'."
}
$lakehouseId = [string]$lakehouseItem.id

$manifestPath = Join-Path "fabric/output/objects" "object_generation_manifest.json"
if (-not (Test-Path -Path $manifestPath)) {
    throw "Mock data manifest not found: $manifestPath"
}

$manifest = Get-Content -Path $manifestPath -Raw | ConvertFrom-Json
$objects = @()
if ($manifest.objects) {
    $objects = @($manifest.objects)
}

if ($objects.Count -eq 0) {
    throw "Manifest does not contain any objects to load: $manifestPath"
}

if ($WhatIf) {
    Write-Host "[WhatIf] Would call Lakehouse Load Table API for $($objects.Count) table(s) in '$lakehouseName'." -ForegroundColor Yellow
    return
}

Write-Host "Step 2/3: Loading generated CSV objects into Lakehouse tables via Fabric Lakehouse API..." -ForegroundColor Cyan
$loadedTables = New-Object System.Collections.Generic.List[string]
foreach ($object in $objects) {
    $fullTableName = [string]$object.table
    if ([string]::IsNullOrWhiteSpace($fullTableName) -or ($fullTableName -notmatch "\.")) {
        Write-Warning "Skipping manifest entry with invalid table name: '$fullTableName'"
        continue
    }

    $parts = $fullTableName.Split('.', 2)
    $schemaName = [string]$parts[0]
    $tableName = [string]$parts[1]
    $relativePath = "Files/deployment/output/objects/$fullTableName.csv"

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

    $loadResponse = Invoke-FabricApiRaw -Method "POST" -Url $loadUrl -Token $token -Body $loadBody
    $operationUrl = Resolve-FabricOperationUrl -Response $loadResponse
    if ([string]::IsNullOrWhiteSpace([string]$operationUrl)) {
        throw "Load table call did not return an operation URL for $fullTableName"
    }

    Wait-FabricOperation -OperationUrl $operationUrl -Token $token -TimeoutMinutes 20 | Out-Null
    $loadedTables.Add($fullTableName) | Out-Null
    Write-Host "Loaded table: $fullTableName" -ForegroundColor Green
}

if ($loadedTables.Count -eq 0) {
    throw "No tables were loaded from manifest entries."
}

Write-Host "Step 3/3: Validating Lakehouse table registration..." -ForegroundColor Cyan
$tablesResponse = Invoke-FabricApi -Method "GET" -Url "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId/lakehouses/$lakehouseId/tables?maxResults=100" -Token $token
$tableRows = @()
if ($tablesResponse.data) {
    $tableRows = @($tablesResponse.data)
}

if ($tableRows.Count -eq 0) {
    throw "Load API operations completed but Lakehouse table list is still empty."
}

$tableNames = @($tableRows | ForEach-Object { [string]$_.name } | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | ForEach-Object { $_.ToLowerInvariant() })
if (($tableNames -notcontains "zspm_shortages") -and ($tableNames -notcontains "ecc_zspm_shortages")) {
    throw "Lakehouse table validation failed: shortage table was not discovered in loaded tables."
}

Write-Host "Demo mock-data load completed via Lakehouse Load Table API. Registered tables discovered: $($tableRows.Count)" -ForegroundColor Green
