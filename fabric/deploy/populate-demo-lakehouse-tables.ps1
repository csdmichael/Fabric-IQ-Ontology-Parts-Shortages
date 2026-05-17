param(
    [string]$TargetConfigPath = "fabric/config/deployment.target.json",
    [string]$RuntimeConfigPath = "fabric/config/runtime.config.json",
    [string]$LoaderNotebookName = "demo_load_mock_data_to_lakehouse_tables",
    [int]$NotebookTimeoutMinutes = 45,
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

function Wait-FabricOperation {
    param(
        [Parameter(Mandatory = $true)][string]$OperationUrl,
        [Parameter(Mandatory = $true)][string]$Token,
        [int]$TimeoutMinutes = 15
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

        Start-Sleep -Seconds 15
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

function New-LoaderNotebookSource {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceName,
        [Parameter(Mandatory = $true)][string]$LakehouseName
    )

    return @"
# Fabric notebook source
# METADATA ********************
# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   },
# META   "dependencies": {}
# META }

# CELL ********************
workspace_name = "$WorkspaceName"
lakehouse_name = "$LakehouseName"
base_uri = f"abfss://{workspace_name}@onelake.dfs.fabric.microsoft.com/{lakehouse_name}.Lakehouse"
source_dir = f"{base_uri}/Files/deployment/output/objects"

print(f"Loading mock data from: {source_dir}")

manifest_path = f"{source_dir}/object_generation_manifest.json"
manifest_df = spark.read.option("multiLine", "true").json(manifest_path)
objects = [r[0] for r in manifest_df.selectExpr("explode(objects).table as table_name").collect()]

loaded = []
for full_name in objects:
    if not full_name or "." not in full_name:
        continue

    schema_name, table_name = full_name.split(".", 1)
    csv_path = f"{source_dir}/{full_name}.csv"
    target_path = f"{base_uri}/Tables/{schema_name}/{table_name}"

    df = (
        spark.read
            .option("header", "true")
            .option("inferSchema", "true")
            .csv(csv_path)
    )

    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {schema_name}")
    (
        df.write
          .format("delta")
          .mode("overwrite")
          .option("overwriteSchema", "true")
          .save(target_path)
    )

    spark.sql(f"DROP TABLE IF EXISTS {schema_name}.{table_name}")
    spark.sql(f"CREATE TABLE {schema_name}.{table_name} USING DELTA LOCATION '{target_path}'")

    row_count = df.count()
    loaded.append((full_name, row_count))
    print(f"Loaded {full_name} rows={row_count}")

print(f"Completed load for {len(loaded)} tables.")
"@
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
        & powershell -NoProfile -ExecutionPolicy Bypass -File "./fabric/deploy/deploy-fabric-components.ps1" -TargetConfigPath $TargetConfigPath -RuntimeConfigPath $RuntimeConfigPath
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

$notebookSource = New-LoaderNotebookSource -WorkspaceName $workspaceName -LakehouseName $lakehouseName
$notebookPayload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($notebookSource))

$existingNotebook = Get-FabricItemByName -WorkspaceId $workspaceId -DisplayName $LoaderNotebookName -Type "Notebook" -Token $token
if ($WhatIf) {
    if ($null -eq $existingNotebook) {
        Write-Host "[WhatIf] Would create loader notebook '$LoaderNotebookName'." -ForegroundColor Yellow
    } else {
        Write-Host "[WhatIf] Would reuse loader notebook '$LoaderNotebookName' (id: $($existingNotebook.id))." -ForegroundColor Yellow
    }
    Write-Host "[WhatIf] Would run notebook job to load CSVs into Delta tables under Lakehouse '$lakehouseName'." -ForegroundColor Yellow
    return
}

if ($null -eq $existingNotebook) {
    Write-Host "Step 2/3: Creating loader notebook '$LoaderNotebookName'..." -ForegroundColor Cyan
    $createBody = @{
        displayName = $LoaderNotebookName
        type = "Notebook"
        definition = @{
            parts = @(
                @{
                    path = "notebook-content.py"
                    payload = $notebookPayload
                    payloadType = "InlineBase64"
                }
            )
        }
    }

    $createResponse = Invoke-FabricApiRaw -Method "POST" -Url "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId/items" -Token $token -Body $createBody
    $location = [string]$createResponse.Headers["Location"]
    if ([string]::IsNullOrWhiteSpace($location)) {
        throw "Notebook create returned no operation location header."
    }

    Wait-FabricOperation -OperationUrl $location -Token $token -TimeoutMinutes 20 | Out-Null
    $existingNotebook = Get-FabricItemByName -WorkspaceId $workspaceId -DisplayName $LoaderNotebookName -Type "Notebook" -Token $token
    if ($null -eq $existingNotebook) {
        throw "Notebook create operation succeeded but notebook '$LoaderNotebookName' was not found."
    }
    Write-Host "Created loader notebook '$LoaderNotebookName' (id: $($existingNotebook.id))" -ForegroundColor Green
} else {
    Write-Host "Step 2/3: Reusing existing loader notebook '$LoaderNotebookName' (id: $($existingNotebook.id))" -ForegroundColor Green
}

Write-Host "Step 3/3: Running loader notebook job to populate Lakehouse tables..." -ForegroundColor Cyan
$jobResponse = Invoke-FabricApiRaw -Method "POST" -Url "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId/items/$($existingNotebook.id)/jobs/instances?jobType=RunNotebook" -Token $token -Body @{}
$jobLocation = [string]$jobResponse.Headers["Location"]
if ([string]::IsNullOrWhiteSpace($jobLocation)) {
    throw "RunNotebook call returned no job location header."
}

$deadline = (Get-Date).AddMinutes($NotebookTimeoutMinutes)
while ((Get-Date) -lt $deadline) {
    $job = Invoke-FabricApi -Method "GET" -Url $jobLocation -Token $token
    $status = [string]$job.status
    Write-Host "Notebook job status: $status" -ForegroundColor DarkGray

    switch ($status) {
        "Completed" {
            Write-Host "Demo mock-data load completed. Lakehouse tables are populated from generated CSVs." -ForegroundColor Green
            return
        }
        "Failed" {
            $reason = if ($job.failureReason) { [string]$job.failureReason } else { "Unknown failure reason." }
            throw "Notebook job failed: $reason"
        }
        "Cancelled" {
            throw "Notebook job was cancelled."
        }
    }

    Start-Sleep -Seconds 30
}

throw "Timed out waiting for notebook job completion."
