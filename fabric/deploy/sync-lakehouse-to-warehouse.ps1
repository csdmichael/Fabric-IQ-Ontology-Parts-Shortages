param(
    [string]$TargetConfigPath = "deployments/config/deployment.target.json",
    [string]$RuntimeConfigPath = "fabric/config/runtime.config.json",
    [string]$ManifestPath = "fabric/output/objects/object_generation_manifest.json",
    [switch]$WhatIf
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

function New-SqlConnection {
    param(
        [Parameter(Mandatory = $true)][string]$Server,
        [Parameter(Mandatory = $true)][string]$Database,
        [Parameter(Mandatory = $true)][string]$SqlAccessToken
    )

    Add-Type -AssemblyName System.Data

    $connection = New-Object System.Data.SqlClient.SqlConnection
    $connection.ConnectionString = "Server=tcp:$Server,1433;Database=$Database;Encrypt=True;TrustServerCertificate=False;Connection Timeout=120;"
    $connection.AccessToken = $SqlAccessToken
    $connection.Open()
    return $connection
}

function Invoke-SqlScalar {
    param(
        [Parameter(Mandatory = $true)]$Connection,
        [Parameter(Mandatory = $true)][string]$Sql
    )

    $cmd = $Connection.CreateCommand()
    $cmd.CommandTimeout = 0
    $cmd.CommandText = $Sql
    return $cmd.ExecuteScalar()
}

function Invoke-SqlNonQuery {
    param(
        [Parameter(Mandatory = $true)]$Connection,
        [Parameter(Mandatory = $true)][string]$Sql
    )

    $cmd = $Connection.CreateCommand()
    $cmd.CommandTimeout = 0
    $cmd.CommandText = $Sql
    [void]$cmd.ExecuteNonQuery()
}

function Test-SourceTableExists {
    param(
        [Parameter(Mandatory = $true)]$Connection,
        [Parameter(Mandatory = $true)][string]$LakehouseName,
        [Parameter(Mandatory = $true)][string]$SchemaName,
        [Parameter(Mandatory = $true)][string]$TableName
    )

    $quotedLakehouse = "[$($LakehouseName.Replace(']', ']]'))]"
    $quotedSchema = "[$($SchemaName.Replace(']', ']]'))]"
    $quotedTable = "[$($TableName.Replace(']', ']]'))]"
    $sql = "SELECT TOP 1 1 FROM $quotedLakehouse.$quotedSchema.$quotedTable"

    try {
        [void](Invoke-SqlScalar -Connection $Connection -Sql $sql)
        return $true
    } catch {
        return $false
    }
}

function Resolve-SourceTable {
    # Returns a hashtable @{ schema = '<sch>'; table = '<tbl>' } pointing at the
    # source table inside the lakehouse SQL endpoint. The schema-enabled
    # lakehouse exposes tables as [<schema>].[<table>]; older flat layouts
    # exposed them as [dbo].[<schema>_<table>].
    param(
        [Parameter(Mandatory = $true)]$Connection,
        [Parameter(Mandatory = $true)][string]$LakehouseName,
        [Parameter(Mandatory = $true)][string]$SchemaName,
        [Parameter(Mandatory = $true)][string]$TableName
    )

    $candidates = @(
        @{ schema = $SchemaName; table = $TableName },
        @{ schema = 'dbo';        table = "$SchemaName`_$TableName" },
        @{ schema = 'dbo';        table = $TableName }
    )
    foreach ($c in $candidates) {
        if (Test-SourceTableExists -Connection $Connection -LakehouseName $LakehouseName -SchemaName $c.schema -TableName $c.table) {
            return $c
        }
    }

    throw "Could not resolve source Lakehouse table for '$SchemaName.$TableName'. Tried: $($candidates | ForEach-Object { "$($_.schema).$($_.table)" } -join ', ')"
}

function Sync-TableToWarehouse {
    param(
        [Parameter(Mandatory = $true)]$Connection,
        [Parameter(Mandatory = $true)][string]$LakehouseName,
        [Parameter(Mandatory = $true)][string]$SchemaName,
        [Parameter(Mandatory = $true)][string]$TableName,
        [switch]$WhatIf
    )

    $safeSchema = $SchemaName.Replace(']', ']]')
    $safeTable = $TableName.Replace(']', ']]')
    $src = Resolve-SourceTable -Connection $Connection -LakehouseName $LakehouseName -SchemaName $SchemaName -TableName $TableName
    $sourceSchema = [string]$src.schema
    $sourceTable  = [string]$src.table

    $quotedLakehouse = "[$($LakehouseName.Replace(']', ']]'))]"
    $quotedSchema = "[$safeSchema]"
    $quotedTable = "[$safeTable]"
    $quotedSourceSchema = "[$($sourceSchema.Replace(']', ']]'))]"
    $quotedSourceTable = "[$($sourceTable.Replace(']', ']]'))]"

    if ($WhatIf) {
        Write-Host "[WhatIf] Would sync $SchemaName.$TableName from source $LakehouseName.$sourceSchema.$sourceTable" -ForegroundColor Yellow
        return
    }

    $createSchemaSql = @"
IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'$($SchemaName.Replace("'", "''"))')
BEGIN
    EXEC(N'CREATE SCHEMA $quotedSchema');
END
"@
    Invoke-SqlNonQuery -Connection $Connection -Sql $createSchemaSql

    $syncSql = @"
IF OBJECT_ID(N'$quotedSchema.$quotedTable', N'U') IS NULL
BEGIN
    EXEC(N'CREATE TABLE $quotedSchema.$quotedTable AS SELECT * FROM $quotedLakehouse.$quotedSourceSchema.$quotedSourceTable;');
END
ELSE
BEGIN
    EXEC(N'TRUNCATE TABLE $quotedSchema.$quotedTable;');
    EXEC(N'INSERT INTO $quotedSchema.$quotedTable SELECT * FROM $quotedLakehouse.$quotedSourceSchema.$quotedSourceTable;');
END
"@

    Invoke-SqlNonQuery -Connection $Connection -Sql $syncSql

    $countSql = "SELECT COUNT_BIG(1) FROM $quotedSchema.$quotedTable"
    $rowCount = Invoke-SqlScalar -Connection $Connection -Sql $countSql
    Write-Host "Synced $SchemaName.$TableName from $LakehouseName.$sourceSchema.$sourceTable (rows: $rowCount)" -ForegroundColor Green
}

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw "Azure CLI not found. Install Azure CLI and sign in first."
}

$target = Get-JsonFile -Path $TargetConfigPath
$runtime = Get-JsonFile -Path $RuntimeConfigPath
$manifest = Get-JsonFile -Path $ManifestPath

$workspaceId = [string]$target.workspaceId
$lakehouseName = [string]$runtime.workspace.lakehouse
$warehouseName = [string]$runtime.workspace.warehouse

if ([string]::IsNullOrWhiteSpace($workspaceId) -or [string]::IsNullOrWhiteSpace($lakehouseName) -or [string]::IsNullOrWhiteSpace($warehouseName)) {
    throw "Missing required workspace/lakehouse/warehouse configuration values."
}

$objects = @()
if ($manifest.objects) {
    $objects = @($manifest.objects)
}
if ($objects.Count -eq 0) {
    throw "Manifest does not contain any objects to synchronize: $ManifestPath"
}

Write-Host "Starting Lakehouse -> Warehouse sync for '$warehouseName'..." -ForegroundColor Cyan
az account set --subscription $target.subscriptionId | Out-Null

$fabricToken = az account get-access-token --resource "https://analysis.windows.net/powerbi/api" --query accessToken -o tsv
$sqlToken = az account get-access-token --resource "https://database.windows.net/" --query accessToken -o tsv
if ([string]::IsNullOrWhiteSpace($fabricToken) -or [string]::IsNullOrWhiteSpace($sqlToken)) {
    throw "Unable to acquire required access tokens for Fabric/SQL operations."
}

$warehouseItem = Get-FabricItemByName -WorkspaceId $workspaceId -DisplayName $warehouseName -Type "Warehouse" -Token $fabricToken
if ($null -eq $warehouseItem) {
    throw "Warehouse '$warehouseName' was not found in workspace '$workspaceId'."
}

$warehouseDetails = Invoke-FabricApi -Method "GET" -Url "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId/warehouses/$($warehouseItem.id)" -Token $fabricToken
$sqlServer = [string]$warehouseDetails.properties.connectionInfo
if ([string]::IsNullOrWhiteSpace($sqlServer)) {
    throw "Could not resolve Warehouse SQL endpoint from Fabric API."
}

$connection = $null
try {
    $connection = New-SqlConnection -Server $sqlServer -Database $warehouseName -SqlAccessToken $sqlToken

    $synced = 0
    foreach ($object in $objects) {
        $fullTableName = [string]$object.table
        if ([string]::IsNullOrWhiteSpace($fullTableName) -or ($fullTableName -notmatch "\.")) {
            Write-Warning "Skipping manifest entry with invalid table name: '$fullTableName'"
            continue
        }

        $parts = $fullTableName.Split('.', 2)
        $schemaName = [string]$parts[0]
        $tableName = [string]$parts[1]

        Sync-TableToWarehouse -Connection $connection -LakehouseName $lakehouseName -SchemaName $schemaName -TableName $tableName -WhatIf:$WhatIf
        $synced++
    }

    if ($synced -eq 0) {
        throw "No manifest table entries were synchronized."
    }

    if ($WhatIf) {
        Write-Host "[WhatIf] Warehouse sync plan generated for $synced table(s)." -ForegroundColor Yellow
    } else {
        Write-Host "Warehouse synchronization completed successfully for $synced table(s)." -ForegroundColor Green
    }
} finally {
    if ($null -ne $connection) {
        $connection.Dispose()
    }
}
