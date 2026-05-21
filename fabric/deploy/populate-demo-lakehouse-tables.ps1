<#
.SYNOPSIS
    Create and populate OneLake Lakehouse tables from the 20 contracted
    customer CSV files shipped under docs/customer-requirements/stellaris_synthetic/.

.DESCRIPTION
    This script is the single source of truth for getting customer source data
    into the Fabric Lakehouse. It performs ONLY two things:
      1. Uploads each customer CSV to OneLake at
         Files/deployment/output/objects/{schema}.{table}.csv
      2. Calls the Fabric Lakehouse Load Table API for each CSV so the table
         is materialised under {schema}.{table} in the Lakehouse.

    No synthetic / mock data is generated. The only inputs are the 20 CSVs
    shipped in the repo (or an alternative directory passed via -CustomerCsvDirectory).

.NOTES
    File naming convention for inputs: NN_{schema}_{table_name_with_underscores}.csv
      e.g. 01_ecc_zspm_shortages.csv -> schema=ecc, table=zspm_shortages

    Workflow 03 (Deploy Fabric) owns Fabric items (Lakehouse, Notebooks,
    Semantic Model, Reports, Dashboards). Workflow 08 (this script) owns
    OneLake table data.
#>

param(
    [string]$TargetConfigPath = "deployments/config/deployment.target.json",
    [string]$RuntimeConfigPath = "fabric/config/runtime.config.json",
    [string]$CustomerCsvDirectory = "docs/customer-requirements/stellaris_synthetic",
    [int]$ExpectedCsvCount = 20,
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

function Invoke-OneLakeRequest {
    param(
        [Parameter(Mandatory = $true)][string]$Method,
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Token,
        [byte[]]$Body
    )

    $headers = @{
        Authorization = "Bearer $Token"
        "x-ms-version" = "2023-11-03"
    }

    if ($null -eq $Body) {
        return Invoke-WebRequest -Method $Method -Uri $Url -Headers $headers -UseBasicParsing
    }

    return Invoke-WebRequest -Method $Method -Uri $Url -Headers $headers -Body $Body -UseBasicParsing
}

function ConvertTo-OneLakePath {
    param([Parameter(Mandatory = $true)][string]$RelativePath)

    $segments = $RelativePath.Replace("\\", "/").Split("/", [System.StringSplitOptions]::RemoveEmptyEntries)
    $encoded = $segments | ForEach-Object { [Uri]::EscapeDataString($_) }
    return ($encoded -join "/")
}

function Ensure-OneLakeDirectory {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$LakehouseId,
        [Parameter(Mandatory = $true)][string]$DirectoryPath,
        [Parameter(Mandatory = $true)][string]$Token
    )

    $segments = $DirectoryPath.Replace("\\", "/").Split("/", [System.StringSplitOptions]::RemoveEmptyEntries)
    $current = ""
    foreach ($segment in $segments) {
        if ([string]::IsNullOrWhiteSpace($current)) {
            $current = $segment
        } else {
            $current = "$current/$segment"
        }

        $path = ConvertTo-OneLakePath -RelativePath $current
        $uri = "https://onelake.dfs.fabric.microsoft.com/$([Uri]::EscapeDataString($WorkspaceId))/$([Uri]::EscapeDataString($LakehouseId))/Files/${path}?resource=directory"
        try {
            Invoke-OneLakeRequest -Method "PUT" -Url $uri -Token $Token | Out-Null
        } catch {
            if (-not $_.Exception.Response -or ([int]$_.Exception.Response.StatusCode -ne 409)) {
                throw
            }
        }
    }
}

function Publish-OneLakeFile {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$LakehouseId,
        [Parameter(Mandatory = $true)][string]$RelativeDestinationPath,
        [Parameter(Mandatory = $true)][string]$SourcePath,
        [string]$Token,
        [bool]$DryRun
    )

    if (-not (Test-Path -Path $SourcePath)) {
        throw "OneLake publish source file not found: $SourcePath"
    }

    if ($DryRun) {
        Write-Host "[WhatIf] Would upload to OneLake Files/$RelativeDestinationPath from $SourcePath" -ForegroundColor Yellow
        return
    }

    if ([string]::IsNullOrWhiteSpace($Token)) {
        throw "OneLake upload token is required when not running in WhatIf mode."
    }

    $dir = Split-Path -Path $RelativeDestinationPath -Parent
    if (-not [string]::IsNullOrWhiteSpace($dir)) {
        Ensure-OneLakeDirectory -WorkspaceId $WorkspaceId -LakehouseId $LakehouseId -DirectoryPath $dir -Token $Token
    }

    $path = ConvertTo-OneLakePath -RelativePath $RelativeDestinationPath
    $fileUriBase = "https://onelake.dfs.fabric.microsoft.com/$([Uri]::EscapeDataString($WorkspaceId))/$([Uri]::EscapeDataString($LakehouseId))/Files/$path"

    Invoke-OneLakeRequest -Method "PUT" -Url "${fileUriBase}?resource=file" -Token $Token | Out-Null

    $bytes = [System.IO.File]::ReadAllBytes($SourcePath)
    if ($bytes.Length -gt 0) {
        Invoke-OneLakeRequest -Method "PATCH" -Url "${fileUriBase}?action=append&position=0" -Token $Token -Body $bytes | Out-Null
    }
    Invoke-OneLakeRequest -Method "PATCH" -Url "${fileUriBase}?action=flush&position=$($bytes.Length)" -Token $Token | Out-Null

    Write-Host "  uploaded: Files/$RelativeDestinationPath" -ForegroundColor DarkGray
}

function Resolve-CustomerCsvObjects {
    param([Parameter(Mandatory = $true)][string]$Directory)

    if (-not (Test-Path -Path $Directory)) {
        throw "Customer CSV directory not found: $Directory"
    }

    $csvFiles = @(Get-ChildItem -Path $Directory -Filter "*.csv" -File | Sort-Object Name)
    if ($csvFiles.Count -eq 0) {
        throw "No CSV files were found in customer CSV directory: $Directory"
    }

    $objects = @()
    foreach ($csv in $csvFiles) {
        $name = [System.IO.Path]::GetFileNameWithoutExtension($csv.Name)
        # Expected pattern: NN_{schema}_{table_with_underscores}
        # e.g. 01_ecc_zspm_shortages -> schema=ecc, table=zspm_shortages
        if ($name -notmatch '^(?<ordinal>\d+)_(?<schema>[a-z0-9]+)_(?<table>.+)$') {
            Write-Warning "Skipping CSV with unexpected filename pattern (expected NN_schema_table.csv): $($csv.Name)"
            continue
        }

        $schema = [string]$Matches['schema']
        $table = [string]$Matches['table']
        $full = "$schema.$table"

        $objects += [pscustomobject]@{
            ordinal     = [int]$Matches['ordinal']
            schema      = $schema
            table       = $table
            fullTable   = $full
            sourcePath  = $csv.FullName
            sizeBytes   = [int64]$csv.Length
            oneLakeRel  = "deployment/output/objects/$full.csv"
        }
    }

    if ($objects.Count -eq 0) {
        throw "No CSV files in '$Directory' matched the expected NN_schema_table.csv pattern."
    }

    return ,@($objects | Sort-Object ordinal)
}

$target = Get-JsonFile -Path $TargetConfigPath
$runtime = Get-JsonFile -Path $RuntimeConfigPath

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw "Azure CLI not found. Install Azure CLI and sign in first."
}

Write-Host "Starting customer CSV -> OneLake Lakehouse table population workflow..." -ForegroundColor Cyan
Write-Host "Customer CSV source directory: $CustomerCsvDirectory" -ForegroundColor Cyan

az account set --subscription $target.subscriptionId | Out-Null
$token = az account get-access-token --resource "https://analysis.windows.net/powerbi/api" --query accessToken -o tsv
if ([string]::IsNullOrWhiteSpace($token)) {
    throw "Failed to acquire Fabric access token."
}

$storageToken = az account get-access-token --resource "https://storage.azure.com/" --query accessToken -o tsv
if ([string]::IsNullOrWhiteSpace($storageToken)) {
    throw "Failed to acquire OneLake storage access token."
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
    throw "Lakehouse '$lakehouseName' was not found in workspace '$workspaceId'. Run workflow 03 (Deploy Fabric) first."
}
$lakehouseId = [string]$lakehouseItem.id

$objects = Resolve-CustomerCsvObjects -Directory $CustomerCsvDirectory
Write-Host "Discovered $($objects.Count) customer CSV file(s) in '$CustomerCsvDirectory'." -ForegroundColor Cyan
foreach ($obj in $objects) {
    Write-Host "  $($obj.ordinal.ToString('00'))  $($obj.fullTable)  ($([math]::Round($obj.sizeBytes / 1KB, 1)) KB)"
}

if ($ExpectedCsvCount -gt 0 -and $objects.Count -ne $ExpectedCsvCount) {
    Write-Warning "Expected $ExpectedCsvCount customer CSV file(s) but discovered $($objects.Count). Continuing with discovered set."
}

if ($WhatIf) {
    Write-Host "[WhatIf] Would upload $($objects.Count) CSV(s) to OneLake under 'Files/deployment/output/objects/' and load $($objects.Count) Lakehouse table(s) in '$lakehouseName'." -ForegroundColor Yellow
    return
}

Write-Host "Step 1/3: Publishing $($objects.Count) customer CSV(s) to OneLake Files/deployment/output/objects/..." -ForegroundColor Cyan
foreach ($obj in $objects) {
    Publish-OneLakeFile -WorkspaceId $workspaceId -LakehouseId $lakehouseId -RelativeDestinationPath $obj.oneLakeRel -SourcePath $obj.sourcePath -Token $storageToken -DryRun $false
}

# Also publish a manifest so verify-fabric-state.ps1 (which checks for
# deployment/output/objects/object_generation_manifest.json) succeeds.
$manifest = [ordered]@{
    generatedAtUtc = (Get-Date).ToUniversalTime().ToString("o")
    source         = "customer-csv"
    sourceDirectory = $CustomerCsvDirectory
    workspaceId    = $workspaceId
    lakehouseId    = $lakehouseId
    lakehouseName  = $lakehouseName
    objectCount    = $objects.Count
    objects        = @($objects | ForEach-Object {
        [ordered]@{
            ordinal   = $_.ordinal
            schema    = $_.schema
            table     = $_.fullTable
            sourceCsv = (Split-Path -Path $_.sourcePath -Leaf)
            sizeBytes = $_.sizeBytes
        }
    })
}
$manifestTempPath = Join-Path ([System.IO.Path]::GetTempPath()) ([System.IO.Path]::GetRandomFileName() + ".json")
try {
    ($manifest | ConvertTo-Json -Depth 10) | Set-Content -Path $manifestTempPath -Encoding UTF8
    Publish-OneLakeFile -WorkspaceId $workspaceId -LakehouseId $lakehouseId -RelativeDestinationPath "deployment/output/objects/object_generation_manifest.json" -SourcePath $manifestTempPath -Token $storageToken -DryRun $false
} finally {
    if (Test-Path -Path $manifestTempPath) { Remove-Item -Path $manifestTempPath -Force -ErrorAction SilentlyContinue }
}

Write-Host "Step 2/3: Loading $($objects.Count) customer CSV(s) into Lakehouse tables via Fabric Lakehouse Load Table API..." -ForegroundColor Cyan
$loadedTables = New-Object System.Collections.Generic.List[string]
foreach ($obj in $objects) {
    $schemaName = $obj.schema
    $tableName = $obj.table
    $fullTableName = $obj.fullTable
    $relativePath = "Files/$($obj.oneLakeRel)"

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
    Write-Host "  loaded: $fullTableName" -ForegroundColor Green
}

if ($loadedTables.Count -eq 0) {
    throw "No tables were loaded from customer CSV inputs."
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

Write-Host "Customer CSV -> Lakehouse load completed. Loaded tables: $($loadedTables.Count). Registered tables in lakehouse listing: $($tableRows.Count)." -ForegroundColor Green
