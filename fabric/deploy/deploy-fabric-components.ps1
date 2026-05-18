param(
    [string]$TargetConfigPath = "fabric/config/deployment.target.json",
    [string]$RuntimeConfigPath = "fabric/config/runtime.config.json",
    [switch]$EnableMockDataGeneration,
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

function Invoke-PowerBiApiRaw {
    param(
        [Parameter(Mandatory = $true)][string]$Method,
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Token,
        [object]$Body = $null,
        [string]$ContentType = "application/json"
    )

    $headers = @{ Authorization = "Bearer $Token" }
    try {
        if ($null -eq $Body) {
            return Invoke-WebRequest -Method $Method -Uri $Url -Headers $headers -UseBasicParsing
        }

        $payload = if ($Body -is [string]) { $Body } else { $Body | ConvertTo-Json -Depth 20 }
        return Invoke-WebRequest -Method $Method -Uri $Url -Headers $headers -Body $payload -ContentType $ContentType -UseBasicParsing
    } catch {
        if ($_.Exception.Response) {
            $response = $_.Exception.Response
            $statusCode = [int]$response.StatusCode
            $bodyText = ""
            try {
                $reader = New-Object System.IO.StreamReader($response.GetResponseStream())
                $bodyText = $reader.ReadToEnd()
            } catch {
                $bodyText = "(response body not available)"
            }

            throw "Fabric API request failed. Method=$Method Url=$Url Status=$statusCode Body=$bodyText"
        }

        throw
    }
}

function Wait-FabricOperation {
    param(
        [Parameter(Mandatory = $true)][string]$OperationUrl,
        [Parameter(Mandatory = $true)][string]$Token,
        [int]$TimeoutSeconds = 900
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        $result = Invoke-PowerBiApi -Method "GET" -Url $OperationUrl -Token $Token
        $status = [string]$result.status
        if (-not [string]::IsNullOrWhiteSpace($status)) {
            switch ($status.ToLowerInvariant()) {
                "succeeded" { return $result }
                "failed" {
                    $detail = if ($result.error) { ($result.error | ConvertTo-Json -Depth 8 -Compress) } else { "No error details were returned." }
                    throw "Fabric operation failed at '$OperationUrl'. Details: $detail"
                }
                "cancelled" { throw "Fabric operation was cancelled at '$OperationUrl'." }
            }
        }

        $retryAfter = 10
        if ($result.PSObject.Properties.Name -contains "retryAfter") {
            [int]::TryParse([string]$result.retryAfter, [ref]$retryAfter) | Out-Null
        }

        Start-Sleep -Seconds $retryAfter
    } while ((Get-Date) -lt $deadline)

    throw "Timed out waiting for Fabric operation: $OperationUrl"
}

function Resolve-FabricOperationUrl {
    param(
        [Parameter(Mandatory = $true)]$Response,
        [Parameter(Mandatory = $true)][string]$WorkspaceId
    )

    $location = $Response.Headers["Location"]
    if (-not [string]::IsNullOrWhiteSpace([string]$location)) {
        return [string]$location
    }

    $operationId = $Response.Headers["x-ms-operation-id"]
    if (-not [string]::IsNullOrWhiteSpace([string]$operationId)) {
        $homeCluster = $Response.Headers["home-cluster-uri"]
        if (-not [string]::IsNullOrWhiteSpace([string]$homeCluster)) {
            $trimmed = [string]$homeCluster
            if ($trimmed.EndsWith("/")) {
                $trimmed = $trimmed.TrimEnd('/')
            }

            return "$trimmed/v1/operations/$operationId"
        }

        return "https://api.fabric.microsoft.com/v1/operations/$operationId"
    }

    return $null
}

function New-DefinitionPartPayload {
    param(
        [Parameter(Mandatory = $true)][string]$Path
    )

    $bytes = [System.IO.File]::ReadAllBytes($Path)
    return [Convert]::ToBase64String($bytes)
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

function Ensure-FabricItemWithDefinition {
    param(
        [string]$WorkspaceId,
        [string]$DisplayName,
        [string]$Type,
        [string]$Token,
        [string]$DefinitionPartPath,
        [string]$SourceFile,
        [bool]$DryRun
    )

    $existing = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token
    if ($null -ne $existing) {
        Write-Host "Exists: $Type '$DisplayName' (id: $($existing.id))" -ForegroundColor Green
        return $existing
    }

    if ($DryRun) {
        Write-Host "[WhatIf] Would create $Type '$DisplayName' from $SourceFile" -ForegroundColor Yellow
        return $null
    }

    if (-not (Test-Path -Path $SourceFile)) {
        throw "Cannot create $Type '$DisplayName'. Source file not found: $SourceFile"
    }

    $url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items"
    $body = @{
        displayName = $DisplayName
        type = $Type
        definition = @{
            parts = @(
                @{
                    path = $DefinitionPartPath
                    payload = New-DefinitionPartPayload -Path $SourceFile
                    payloadType = "InlineBase64"
                }
            )
        }
    }

    $response = Invoke-PowerBiApiRaw -Method "POST" -Url $url -Token $Token -Body $body
    if (($response.StatusCode -eq 200) -or ($response.StatusCode -eq 201)) {
        Write-Host "Created: $Type '$DisplayName'" -ForegroundColor Cyan
        return Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token
    }

    if ($response.StatusCode -eq 202) {
        $operationUrl = Resolve-FabricOperationUrl -Response $response -WorkspaceId $WorkspaceId
        if (-not [string]::IsNullOrWhiteSpace([string]$operationUrl)) {
            Write-Host "Waiting for Fabric operation for $Type '$DisplayName'..." -ForegroundColor DarkGray
            Wait-FabricOperation -OperationUrl $operationUrl -Token $Token | Out-Null
            Write-Host "Created: $Type '$DisplayName'" -ForegroundColor Cyan
            return Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token
        }
    }

    throw "Unexpected response while creating $Type '$DisplayName'. HTTP status: $($response.StatusCode)"
}

function Try-Ensure-FabricItemWithDefinition {
    param(
        [string]$WorkspaceId,
        [string]$DisplayName,
        [string]$Type,
        [string]$Token,
        [string]$DefinitionPartPath,
        [string]$SourceFile,
        [bool]$DryRun
    )

    try {
        Ensure-FabricItemWithDefinition -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token -DefinitionPartPath $DefinitionPartPath -SourceFile $SourceFile -DryRun $DryRun | Out-Null
        return $true
    } catch {
        Write-Warning "Could not deploy Fabric item '$Type/$DisplayName' from '$SourceFile'. $($_.Exception.Message)"
        return $false
    }
}

function Ensure-FabricItemWithDefinitionParts {
    param(
        [string]$WorkspaceId,
        [string]$DisplayName,
        [string]$Type,
        [string]$Token,
        [object[]]$DefinitionParts,
        [bool]$DryRun
    )

    $existing = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token
    if ($null -ne $existing) {
        Write-Host "Exists: $Type '$DisplayName' (id: $($existing.id))" -ForegroundColor Green
        return $existing
    }

    if ($DryRun) {
        Write-Host "[WhatIf] Would create $Type '$DisplayName' from definition package with $($DefinitionParts.Count) part(s)" -ForegroundColor Yellow
        return $null
    }

    $url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items"
    $body = @{
        displayName = $DisplayName
        type = $Type
        definition = @{
            parts = $DefinitionParts
        }
    }

    $response = Invoke-PowerBiApiRaw -Method "POST" -Url $url -Token $Token -Body $body
    if (($response.StatusCode -eq 200) -or ($response.StatusCode -eq 201)) {
        Write-Host "Created: $Type '$DisplayName'" -ForegroundColor Cyan
        return Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token
    }

    if ($response.StatusCode -eq 202) {
        $operationUrl = Resolve-FabricOperationUrl -Response $response -WorkspaceId $WorkspaceId
        if (-not [string]::IsNullOrWhiteSpace([string]$operationUrl)) {
            Write-Host "Waiting for Fabric operation for $Type '$DisplayName'..." -ForegroundColor DarkGray
            Wait-FabricOperation -OperationUrl $operationUrl -Token $Token | Out-Null
            Write-Host "Created: $Type '$DisplayName'" -ForegroundColor Cyan
            return Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Type $Type -Token $Token
        }
    }

    throw "Unexpected response while creating $Type '$DisplayName'. HTTP status: $($response.StatusCode)"
}

function Update-FabricItemDefinitionParts {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$ItemId,
        [Parameter(Mandatory = $true)][string]$Token,
        [Parameter(Mandatory = $true)][object[]]$DefinitionParts,
        [string]$DisplayContext = "",
        [int]$OperationTimeoutSeconds = 900
    )

    $url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items/$ItemId/updateDefinition?updateMetadata=False"
    $body = @{
        definition = @{
            parts = $DefinitionParts
        }
    }

    $response = Invoke-PowerBiApiRaw -Method "POST" -Url $url -Token $Token -Body $body
    if (($response.StatusCode -eq 200) -or ($response.StatusCode -eq 201)) {
        Write-Host "Updated definition: $DisplayContext" -ForegroundColor Cyan
        return
    }

    if ($response.StatusCode -eq 202) {
        $operationUrl = Resolve-FabricOperationUrl -Response $response -WorkspaceId $WorkspaceId
        if (-not [string]::IsNullOrWhiteSpace([string]$operationUrl)) {
            Wait-FabricOperation -OperationUrl $operationUrl -Token $Token -TimeoutSeconds $OperationTimeoutSeconds | Out-Null
            Write-Host "Updated definition: $DisplayContext" -ForegroundColor Cyan
            return
        }
    }

    throw "Unexpected response while updating definition for $DisplayContext. HTTP status: $($response.StatusCode)"
}

function New-SemanticModelDefinitionParts {
    param(
        [Parameter(Mandatory = $true)][string]$SemanticModelPath,
        [Parameter(Mandatory = $true)][string]$SemanticModelName
    )

    if (-not (Test-Path -Path $SemanticModelPath)) {
        throw "Semantic model source file not found: $SemanticModelPath"
    }

    $extension = [System.IO.Path]::GetExtension($SemanticModelPath).ToLowerInvariant()
    if ($extension -eq ".bim") {
        $definitionPbismPath = Join-Path ([System.IO.Path]::GetDirectoryName($SemanticModelPath)) "definition.pbism"
        if (-not (Test-Path -Path $definitionPbismPath)) {
            throw "Semantic model BIM package is missing required definition.pbism next to model.bim: $definitionPbismPath"
        }

        return @(
            @{
                path = "model.bim"
                payload = New-DefinitionPartPayload -Path $SemanticModelPath
                payloadType = "InlineBase64"
            },
            @{
                path = "definition.pbism"
                payload = New-DefinitionPartPayload -Path $definitionPbismPath
                payloadType = "InlineBase64"
            }
        )
    }

    # Legacy semantic JSON format in this repo is transformed into a valid Fabric model.bim package.
    $legacy = Get-Content -Path $SemanticModelPath -Raw | ConvertFrom-Json

    $tables = @()
    if ($legacy.tables) {
        foreach ($legacyTable in $legacy.tables) {
            $tableName = [string]$legacyTable.name
            if ([string]::IsNullOrWhiteSpace($tableName)) {
                continue
            }

            $colNames = @()
            if ($legacyTable.columns) {
                foreach ($col in $legacyTable.columns) {
                    $colName = [string]$col
                    if (-not [string]::IsNullOrWhiteSpace($colName)) {
                        $colNames += $colName
                    }
                }
            }

            if ($colNames.Count -eq 0) {
                $colNames = @("Value")
            }

            $quotedCols = ($colNames | ForEach-Object { '"' + $_.Replace('"', '\\"') + '"' }) -join ", "
            $mExpression = @(
                "let",
                "    Source = #table({$quotedCols}, {})",
                "in",
                "    Source"
            )

            $tableColumns = @()
            foreach ($colName in $colNames) {
                $tableColumns += @{
                    name = $colName
                    dataType = "string"
                    sourceColumn = $colName
                }
            }

            $tables += @{
                name = $tableName
                columns = $tableColumns
                partitions = @(
                    @{
                        name = $tableName
                        mode = "import"
                        source = @{
                            type = "m"
                            expression = $mExpression
                        }
                    }
                )
            }
        }
    }

    if ($tables.Count -eq 0) {
        $tables = @(
            @{
                name = "HealthCheck"
                columns = @(
                    @{
                        name = "Message"
                        dataType = "string"
                        sourceColumn = "Message"
                    }
                )
                partitions = @(
                    @{
                        name = "HealthCheck"
                        mode = "import"
                        source = @{
                            type = "m"
                            expression = @(
                                "let",
                                '    Source = #table({"Message"}, {{"FabricSemanticModel"}})',
                                "in",
                                "    Source"
                            )
                        }
                    }
                )
            }
        )
    }

    $modelBim = @{
        name = $SemanticModelName
        compatibilityLevel = 1567
        model = @{
            culture = "en-US"
            defaultPowerBIDataSourceVersion = "powerBI_V3"
            tables = $tables
        }
    } | ConvertTo-Json -Depth 40

    $pbism = '{"version":"1.0"}'

    return @(
        @{
            path = "model.bim"
            payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($modelBim))
            payloadType = "InlineBase64"
        },
        @{
            path = "definition.pbism"
            payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($pbism))
            payloadType = "InlineBase64"
        }
    )
}

function Try-Ensure-SemanticModelItem {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$SemanticModelName,
        [Parameter(Mandatory = $true)][string]$SemanticModelPath,
        [Parameter(Mandatory = $true)][string]$Token,
        [bool]$DryRun
    )

    try {
        $parts = New-SemanticModelDefinitionParts -SemanticModelPath $SemanticModelPath -SemanticModelName $SemanticModelName
        $existing = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $SemanticModelName -Type "SemanticModel" -Token $Token
        if ($null -ne $existing) {
            if ($DryRun) {
                Write-Host "[WhatIf] Would update SemanticModel '$SemanticModelName' definition ($($parts.Count) part(s))" -ForegroundColor Yellow
            } else {
                Write-Host "Updating definition: SemanticModel '$SemanticModelName' (id: $($existing.id))" -ForegroundColor Cyan
                Update-FabricItemDefinitionParts -WorkspaceId $WorkspaceId -ItemId ([string]$existing.id) -Token $Token -DefinitionParts $parts -DisplayContext "SemanticModel '$SemanticModelName'"
            }
        } else {
            Ensure-FabricItemWithDefinitionParts -WorkspaceId $WorkspaceId -DisplayName $SemanticModelName -Type "SemanticModel" -Token $Token -DefinitionParts $parts -DryRun $DryRun | Out-Null
        }
        return $true
    } catch {
        Write-Warning "Could not deploy SemanticModel '$SemanticModelName' from '$SemanticModelPath'. $($_.Exception.Message)"
        return $false
    }
}

function Convert-IpynbToFabricNotebookPy {
    param(
        [Parameter(Mandatory = $true)][string]$NotebookPath
    )

    if (-not (Test-Path -Path $NotebookPath)) {
        throw "Notebook source file not found: $NotebookPath"
    }

    $ipynb = Get-Content -Path $NotebookPath -Raw | ConvertFrom-Json
    if ($null -eq $ipynb.cells) {
        throw "Notebook does not contain cells: $NotebookPath"
    }

    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add("# Fabric notebook source")
    $lines.Add("# METADATA ********************")
    $lines.Add("# META {")
    $lines.Add('# META   "kernel_info": {')
    $lines.Add('# META     "name": "synapse_pyspark"')
    $lines.Add("# META   },")
    $lines.Add('# META   "dependencies": {}')
    $lines.Add("# META }")
    $lines.Add("")

    foreach ($cell in $ipynb.cells) {
        $lines.Add("# CELL ********************")
        $cellType = [string]$cell.cell_type
        $lines.Add("# METADATA ********************")
        $lines.Add("# META {")
        if ($cellType -eq "markdown") {
            $lines.Add('# META   "language": "markdown",')
            $lines.Add('# META   "language_group": "synapse_pyspark"')
        } else {
            $lines.Add('# META   "language": "python",')
            $lines.Add('# META   "language_group": "synapse_pyspark"')
        }
        $lines.Add("# META }")
        $sourceLines = @()
        if ($cell.source) {
            $sourceLines = @($cell.source)
        }

        if ($cellType -eq "markdown") {
            foreach ($line in $sourceLines) {
                $text = [string]$line
                $text = $text.TrimEnd("`r", "`n")
                if ([string]::IsNullOrWhiteSpace($text)) {
                    $lines.Add("#")
                } else {
                    $lines.Add("# $text")
                }
            }
        } else {
            foreach ($line in $sourceLines) {
                $text = [string]$line
                $lines.Add($text.TrimEnd("`r", "`n"))
            }
        }

        $lines.Add("")
    }

    return [string]::Join("`n", $lines)
}

function Try-Ensure-NotebookItemFromIpynb {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$NotebookName,
        [Parameter(Mandatory = $true)][string]$NotebookPath,
        [Parameter(Mandatory = $true)][string]$Token,
        [bool]$DryRun
    )

    try {
        $existing = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $NotebookName -Type "Notebook" -Token $Token
        if ($null -ne $existing) {
            Write-Host "Exists: Notebook '$NotebookName' (id: $($existing.id))" -ForegroundColor Green
            return $true
        }

        if ($DryRun) {
            Write-Host "[WhatIf] Would create Notebook '$NotebookName' from $NotebookPath" -ForegroundColor Yellow
            return $true
        }

        $notebookPy = Convert-IpynbToFabricNotebookPy -NotebookPath $NotebookPath
        $payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($notebookPy))

        $body = @{
            displayName = $NotebookName
            type = "Notebook"
            definition = @{
                parts = @(
                    @{
                        path = "notebook-content.py"
                        payload = $payload
                        payloadType = "InlineBase64"
                    }
                )
            }
        }

        $response = Invoke-PowerBiApiRaw -Method "POST" -Url "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items" -Token $Token -Body $body
        if (($response.StatusCode -eq 202) -or ($response.StatusCode -eq 200) -or ($response.StatusCode -eq 201)) {
            $operationUrl = Resolve-FabricOperationUrl -Response $response -WorkspaceId $WorkspaceId
            if (-not [string]::IsNullOrWhiteSpace([string]$operationUrl)) {
                Wait-FabricOperation -OperationUrl $operationUrl -Token $Token | Out-Null
            }

            Write-Host "Created: Notebook '$NotebookName'" -ForegroundColor Cyan
            return $true
        }

        throw "Unexpected HTTP status while creating notebook '$NotebookName': $($response.StatusCode)"
    } catch {
        Write-Warning "Could not deploy Notebook '$NotebookName' from '$NotebookPath'. $($_.Exception.Message)"
        return $false
    }
}

function Get-PowerBiReports {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$Token
    )

    $headers = @{ Authorization = "Bearer $Token" }
    return Invoke-RestMethod -Method Get -Uri "https://api.powerbi.com/v1.0/myorg/groups/$WorkspaceId/reports" -Headers $headers
}

function Import-PowerBiReportPbix {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$ReportName,
        [Parameter(Mandatory = $true)][string]$PbixPath,
        [Parameter(Mandatory = $true)][string]$Token,
        [bool]$DryRun
    )

    if ($DryRun) {
        Write-Host "[WhatIf] Would import PBIX report '$ReportName' from $PbixPath" -ForegroundColor Yellow
        return
    }

    if (-not (Test-Path -Path $PbixPath)) {
        throw "PBIX report file not found: $PbixPath"
    }

    $headers = @{ Authorization = "Bearer $Token" }
    $datasetDisplayName = [Uri]::EscapeDataString($ReportName)
    $importUrl = "https://api.powerbi.com/v1.0/myorg/groups/$WorkspaceId/imports?datasetDisplayName=$datasetDisplayName&nameConflict=CreateOrOverwrite"
    $fileInfo = Get-Item -Path $PbixPath

    $importResult = Invoke-RestMethod -Method Post -Uri $importUrl -Headers $headers -Form @{ file = $fileInfo }
    $importId = [string]$importResult.id
    if ([string]::IsNullOrWhiteSpace($importId)) {
        throw "PBIX import did not return an import id for '$ReportName'."
    }

    $deadline = (Get-Date).AddMinutes(20)
    do {
        $statusResult = Invoke-RestMethod -Method Get -Uri "https://api.powerbi.com/v1.0/myorg/groups/$WorkspaceId/imports/$importId" -Headers $headers
        $status = [string]$statusResult.importState
        if ($status -eq "Succeeded") {
            Write-Host "Imported report: '$ReportName'" -ForegroundColor Green
            return
        }
        if ($status -eq "Failed") {
            throw "PBIX import failed for '$ReportName'."
        }

        Start-Sleep -Seconds 15
    } while ((Get-Date) -lt $deadline)

    throw "Timed out waiting for PBIX import for '$ReportName'."
}

function Ensure-FabricReportFromPbir {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$ReportName,
        [Parameter(Mandatory = $true)][string]$PbirPath,
        [Parameter(Mandatory = $true)][string]$SemanticModelId,
        [Parameter(Mandatory = $true)][string]$Token,
        [bool]$DryRun
    )

    if (-not (Test-Path -Path $PbirPath)) {
        throw "PBIR report definition file not found: $PbirPath"
    }

    if ([string]::IsNullOrWhiteSpace($SemanticModelId)) {
        throw "SemanticModelId is required to materialize PBIR report '$ReportName'."
    }

    $pbirText = (Get-Content -Path $PbirPath -Raw).Replace("__SEMANTIC_MODEL_ID__", $SemanticModelId)
    $parts = @(
        @{
            path = "definition.pbir"
            payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($pbirText))
            payloadType = "InlineBase64"
        }
    )

    $reportJsonPath = [System.IO.Path]::ChangeExtension($PbirPath, ".report.json")
    if (Test-Path -Path $reportJsonPath) {
        $reportJsonText = Get-Content -Path $reportJsonPath -Raw
        if (-not [string]::IsNullOrWhiteSpace($reportJsonText)) {
            $parts += @{
                path = "definition/report.json"
                payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($reportJsonText))
                payloadType = "InlineBase64"
            }
        }
    } else {
        Write-Warning "Companion report definition file not found for '$ReportName': $reportJsonPath"
    }

    $versionJsonPath = [System.IO.Path]::ChangeExtension($PbirPath, ".version.json")
    if (Test-Path -Path $versionJsonPath) {
        $versionJsonText = Get-Content -Path $versionJsonPath -Raw
        if (-not [string]::IsNullOrWhiteSpace($versionJsonText)) {
            $parts += @{
                path = "definition/version.json"
                payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($versionJsonText))
                payloadType = "InlineBase64"
            }
        }
    }

    # Preferred layout: a sibling `<basename>.pages/` directory containing the full page/visual tree.
    # Files inside become PBIR parts under `definition/pages/<relative-path>`.
    $pagesDir = [System.IO.Path]::ChangeExtension($PbirPath, $null).TrimEnd('.') + ".pages"
    $usedPagesDir = $false
    if (Test-Path -Path $pagesDir -PathType Container) {
        $pageFiles = Get-ChildItem -Path $pagesDir -File -Recurse
        foreach ($pf in $pageFiles) {
            $rel = $pf.FullName.Substring($pagesDir.Length).TrimStart('\','/').Replace('\','/')
            $content = Get-Content -Path $pf.FullName -Raw
            if ([string]::IsNullOrWhiteSpace($content)) { continue }
            $parts += @{
                path = "definition/pages/$rel"
                payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($content))
                payloadType = "InlineBase64"
            }
            $usedPagesDir = $true
        }
    }

    # Legacy/fallback flat layout: <basename>.pages.json + <basename>.page.json
    if (-not $usedPagesDir) {
        $pagesJsonPath = [System.IO.Path]::ChangeExtension($PbirPath, ".pages.json")
        $pageJsonPath = [System.IO.Path]::ChangeExtension($PbirPath, ".page.json")
        $activePageName = "ReportSection"
        if (Test-Path -Path $pagesJsonPath) {
            $pagesJsonText = Get-Content -Path $pagesJsonPath -Raw
            if (-not [string]::IsNullOrWhiteSpace($pagesJsonText)) {
                try {
                    $pagesJson = $pagesJsonText | ConvertFrom-Json
                    if (-not [string]::IsNullOrWhiteSpace([string]$pagesJson.activePageName)) {
                        $activePageName = [string]$pagesJson.activePageName
                    }
                } catch {
                    Write-Warning "Could not parse pages metadata for '$ReportName': $pagesJsonPath"
                }

                $parts += @{
                    path = "definition/pages/pages.json"
                    payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($pagesJsonText))
                    payloadType = "InlineBase64"
                }
            }
        }

        if (Test-Path -Path $pageJsonPath) {
            $pageJsonText = Get-Content -Path $pageJsonPath -Raw
            if (-not [string]::IsNullOrWhiteSpace($pageJsonText)) {
                $parts += @{
                    path = "definition/pages/$activePageName/page.json"
                    payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($pageJsonText))
                    payloadType = "InlineBase64"
                }
            }
        }
    }

    $existing = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $ReportName -Type "Report" -Token $Token
    if ($null -ne $existing) {
        if ($DryRun) {
            Write-Host "[WhatIf] Would update Report '$ReportName' definition ($($parts.Count) part(s))" -ForegroundColor Yellow
            return
        }
        Write-Host "Updating definition: Report '$ReportName' (id: $($existing.id))" -ForegroundColor Cyan
        Update-FabricItemDefinitionParts -WorkspaceId $WorkspaceId -ItemId ([string]$existing.id) -Token $Token -DefinitionParts $parts -DisplayContext "Report '$ReportName'" -OperationTimeoutSeconds 240
        return
    }

    if ($DryRun) {
        Write-Host "[WhatIf] Would create Report '$ReportName' from PBIR definition $PbirPath ($($parts.Count) part(s))" -ForegroundColor Yellow
        return
    }

    $body = @{
        displayName = $ReportName
        type = "Report"
        definition = @{
            format = "PBIR"
            parts = $parts
        }
    }

    $response = Invoke-PowerBiApiRaw -Method "POST" -Url "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items" -Token $Token -Body $body
    if (($response.StatusCode -eq 200) -or ($response.StatusCode -eq 201)) {
        Write-Host "Created report from PBIR: '$ReportName'" -ForegroundColor Green
        return
    }

    if ($response.StatusCode -eq 202) {
        $operationUrl = Resolve-FabricOperationUrl -Response $response -WorkspaceId $WorkspaceId
        if (-not [string]::IsNullOrWhiteSpace([string]$operationUrl)) {
            Wait-FabricOperation -OperationUrl $operationUrl -Token $Token | Out-Null
            Write-Host "Created report from PBIR: '$ReportName'" -ForegroundColor Green
            return
        }
    }

    throw "Unexpected HTTP status while creating report '$ReportName' from PBIR: $($response.StatusCode)"
}

function Ensure-PowerBiDashboard {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$DashboardName,
        [Parameter(Mandatory = $true)][string]$Token,
        [bool]$DryRun
    )

    $headers = @{ Authorization = "Bearer $Token" }
    $dashboards = Invoke-RestMethod -Method Get -Uri "https://api.powerbi.com/v1.0/myorg/groups/$WorkspaceId/dashboards" -Headers $headers
    $existing = $dashboards.value | Where-Object { $_.displayName -eq $DashboardName } | Select-Object -First 1
    if ($null -ne $existing) {
        Write-Host "Exists: Dashboard '$DashboardName' (id: $($existing.id))" -ForegroundColor Green
        return
    }

    if ($DryRun) {
        Write-Host "[WhatIf] Would create dashboard '$DashboardName'" -ForegroundColor Yellow
        return
    }

    Invoke-RestMethod -Method Post -Uri "https://api.powerbi.com/v1.0/myorg/groups/$WorkspaceId/dashboards" -Headers $headers -Body (@{ name = $DashboardName } | ConvertTo-Json) -ContentType "application/json" | Out-Null
    Write-Host "Created: Dashboard '$DashboardName'" -ForegroundColor Cyan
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
    param(
        [Parameter(Mandatory = $true)][string]$RelativePath
    )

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
    Invoke-OneLakeRequest -Method "PATCH" -Url "${fileUriBase}?action=append&position=0" -Token $Token -Body $bytes | Out-Null
    Invoke-OneLakeRequest -Method "PATCH" -Url "${fileUriBase}?action=flush&position=$($bytes.Length)" -Token $Token | Out-Null

    Write-Host "Uploaded OneLake file: $RelativeDestinationPath" -ForegroundColor Green
}

function Get-FilesRecursively {
    param([Parameter(Mandatory = $true)][string]$Path)

    if (-not (Test-Path -Path $Path)) {
        return @()
    }

    return Get-ChildItem -Path $Path -File -Recurse
}

function Get-RelativePathSafe {
    param(
        [Parameter(Mandatory = $true)][string]$BasePath,
        [Parameter(Mandatory = $true)][string]$TargetPath
    )

    $baseFull = [System.IO.Path]::GetFullPath([string]$BasePath)
    $targetFull = [System.IO.Path]::GetFullPath([string]$TargetPath)

    $baseWithSep = $baseFull.TrimEnd('\', '/') + [System.IO.Path]::DirectorySeparatorChar
    $isWindowsOs = [System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Windows)
    $comparison = if ($isWindowsOs) { [System.StringComparison]::OrdinalIgnoreCase } else { [System.StringComparison]::Ordinal }

    if ($targetFull.StartsWith($baseWithSep, $comparison)) {
        return $targetFull.Substring($baseWithSep.Length).Replace('\', '/')
    }

    # Fallback when target is outside base path.
    $baseUriPath = ($baseWithSep -replace '\', '/').TrimStart('/')
    $targetUriPath = ($targetFull -replace '\', '/').TrimStart('/')
    $baseUri = [System.Uri]("file:///" + $baseUriPath)
    $targetUri = [System.Uri]("file:///" + $targetUriPath)
    return [System.Uri]::UnescapeDataString($baseUri.MakeRelativeUri($targetUri).ToString())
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

$mockDataEnv = [string]$env:FABRICIQ_ENABLE_MOCK_DATA
$mockDataEnabled = $false
if ($EnableMockDataGeneration) {
    $mockDataEnabled = $true
} elseif (-not [string]::IsNullOrWhiteSpace($mockDataEnv)) {
    $normalizedMockDataEnv = $mockDataEnv.Trim().ToLowerInvariant()
    if (($normalizedMockDataEnv -eq "true") -or ($normalizedMockDataEnv -eq "1") -or ($normalizedMockDataEnv -eq "yes")) {
        $mockDataEnabled = $true
    }
}

$artifactRoot = (Resolve-Path "fabric").Path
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
$lakehouseItem = Ensure-FabricItem -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.lakehouse -Type "Lakehouse" -Token $token -DryRun $dryRun
Ensure-FabricItem -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.warehouse -Type "Warehouse" -Token $token -DryRun $dryRun | Out-Null

$lakehouseId = ""
if ($null -ne $lakehouseItem -and ($lakehouseItem.PSObject.Properties.Name -contains "id")) {
    $lakehouseId = [string]$lakehouseItem.id
}
if ([string]::IsNullOrWhiteSpace($lakehouseId) -and -not $dryRun) {
    $lakehouseResolved = Get-FabricItemByName -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.lakehouse -Type "Lakehouse" -Token $token
    if ($null -ne $lakehouseResolved) {
        $lakehouseId = [string]$lakehouseResolved.id
    }
}
if ([string]::IsNullOrWhiteSpace($lakehouseId) -and -not $dryRun) {
    throw "Unable to resolve Lakehouse item id for OneLake publication."
}

$artifactItemDeploymentWarnings = @()

if (-not (Test-Path -Path $semanticModelPath)) {
    throw "Semantic model file is required for deployment and was not found: $semanticModelPath"
}

$semanticModelDocument = Get-Content -Path $semanticModelPath -Raw | ConvertFrom-Json
if ([string]::IsNullOrWhiteSpace($semanticModelName)) {
    $semanticModelName = [string]$semanticModelDocument.name
}
if ([string]::IsNullOrWhiteSpace($semanticModelName)) {
    throw "Semantic model name is missing. Configure runtime.workspace.semanticModel or include 'name' in fabric/semantic-model/fabric_iq_semantic_model.json"
}

Write-Host "Deploying semantic model item..." -ForegroundColor Cyan

# Build a Direct Lake model.bim bound to the live Lakehouse SQL endpoint so the
# semantic model returns real data when reports query it.
$directLakeModelBim = Join-Path $artifactRoot "semantic-model/model.bim"
$directLakeReady = $false
if (-not $dryRun -and -not [string]::IsNullOrWhiteSpace($lakehouseId)) {
    try {
        $lhDetailsUrl = "https://api.fabric.microsoft.com/v1/workspaces/$($target.workspaceId)/lakehouses/$lakehouseId"
        $lhDetailsResp = Invoke-PowerBiApiRaw -Method "GET" -Url $lhDetailsUrl -Token $token
        if ($lhDetailsResp.StatusCode -eq 200) {
            $lhDetails = $lhDetailsResp.Content | ConvertFrom-Json
            $sqlConnString = ""
            if ($lhDetails.properties -and $lhDetails.properties.sqlEndpointProperties -and $lhDetails.properties.sqlEndpointProperties.connectionString) {
                $sqlConnString = [string]$lhDetails.properties.sqlEndpointProperties.connectionString
            }
            if (-not [string]::IsNullOrWhiteSpace($sqlConnString)) {
                $genScript = Join-Path (Resolve-Path ".").Path "scripts/generate_directlake_model.py"
                if (Test-Path -Path $genScript) {
                    $pythonExe = "python"
                    & $pythonExe $genScript `
                        --output $directLakeModelBim `
                        --sql-endpoint-server $sqlConnString `
                        --lakehouse-name $runtime.workspace.lakehouse `
                        --model-name $semanticModelName 2>&1 | Write-Host
                    if ($LASTEXITCODE -eq 0 -and (Test-Path -Path $directLakeModelBim)) {
                        $directLakeReady = $true
                        Write-Host "Direct Lake model.bim generated (sql endpoint: $sqlConnString)" -ForegroundColor Cyan
                    } else {
                        Write-Warning "Direct Lake model generation script exited with code $LASTEXITCODE; falling back to legacy semantic model JSON."
                    }
                } else {
                    Write-Warning "Direct Lake generator script not found at $genScript; falling back to legacy semantic model JSON."
                }
            } else {
                Write-Warning "Lakehouse SQL endpoint connection string not yet available; falling back to legacy semantic model JSON."
            }
        } else {
            Write-Warning "Could not fetch Lakehouse details (HTTP $($lhDetailsResp.StatusCode)); falling back to legacy semantic model JSON."
        }
    } catch {
        Write-Warning "Could not generate Direct Lake model.bim. $($_.Exception.Message)"
    }
}

$effectiveSemanticModelPath = $semanticModelPath
if ($directLakeReady) {
    $effectiveSemanticModelPath = $directLakeModelBim
}

$semanticDeployed = Try-Ensure-SemanticModelItem -WorkspaceId $target.workspaceId -SemanticModelName $semanticModelName -SemanticModelPath $effectiveSemanticModelPath -Token $token -DryRun $dryRun
if (-not $semanticDeployed) {
    $artifactItemDeploymentWarnings += "Semantic model item '$semanticModelName' was not created via Fabric API. The semantic model artifact file is still published to OneLake for downstream import."
}

$notebookFiles = Get-ChildItem -Path (Join-Path $artifactRoot "notebooks") -File -Filter "*.ipynb"
if (-not $notebookFiles -or $notebookFiles.Count -eq 0) {
    throw "No notebook artifacts were found under fabric/notebooks. At least one .ipynb is required."
}

Write-Host "Deploying notebook items..." -ForegroundColor Cyan
foreach ($notebookFile in $notebookFiles) {
    $notebookName = [System.IO.Path]::GetFileNameWithoutExtension($notebookFile.Name)
    $deployed = Try-Ensure-NotebookItemFromIpynb -WorkspaceId $target.workspaceId -NotebookName $notebookName -NotebookPath $notebookFile.FullName -Token $token -DryRun $dryRun
    if (-not $deployed) {
        $artifactItemDeploymentWarnings += "Notebook item '$notebookName' was not created via Fabric API. Notebook source is still published to OneLake deployment artifacts."
    }
}

$reportsDir = Join-Path $artifactRoot "reports"
if (Test-Path -Path $reportsDir) {
    $pbixFiles = @(Get-ChildItem -Path $reportsDir -File -Filter "*.pbix" -Recurse)
    $pbirFiles = @(Get-ChildItem -Path $reportsDir -File -Filter "*.pbir" -Recurse)

    if ($pbixFiles.Count -gt 0) {
        Write-Host "Deploying Power BI reports from PBIX artifacts..." -ForegroundColor Cyan
        foreach ($pbix in $pbixFiles) {
            $reportDisplayName = [System.IO.Path]::GetFileNameWithoutExtension($pbix.Name)
            try {
                Import-PowerBiReportPbix -WorkspaceId $target.workspaceId -ReportName $reportDisplayName -PbixPath $pbix.FullName -Token $token -DryRun $dryRun
            } catch {
                $artifactItemDeploymentWarnings += "Report '$reportDisplayName' could not be imported from PBIX. $($_.Exception.Message)"
                Write-Warning "Could not import report '$reportDisplayName'. $($_.Exception.Message)"
            }
        }
    } elseif ($pbirFiles.Count -gt 0) {
        Write-Host "Deploying Power BI reports from PBIR definitions..." -ForegroundColor Cyan
        $semanticModelItem = Get-FabricItemByName -WorkspaceId $target.workspaceId -DisplayName $semanticModelName -Type "SemanticModel" -Token $token
        $semanticModelId = if ($null -ne $semanticModelItem) { [string]$semanticModelItem.id } else { "" }

        foreach ($pbir in $pbirFiles) {
            $reportDisplayName = [System.IO.Path]::GetFileNameWithoutExtension($pbir.Name)
            try {
                Ensure-FabricReportFromPbir -WorkspaceId $target.workspaceId -ReportName $reportDisplayName -PbirPath $pbir.FullName -SemanticModelId $semanticModelId -Token $token -DryRun $dryRun
            } catch {
                $artifactItemDeploymentWarnings += "Report '$reportDisplayName' could not be created from PBIR definition. $($_.Exception.Message)"
                Write-Warning "Could not deploy report '$reportDisplayName' from PBIR. $($_.Exception.Message)"
            }
        }
    } else {
        Write-Host "Report artifact folder detected at fabric/reports but no PBIX/PBIR files were found." -ForegroundColor Yellow
    }
} else {
    Write-Host "No fabric/reports folder found. Power BI report artifact deployment is skipped until report definition files are added to fabric/reports." -ForegroundColor Yellow
}

$dashboardsDir = Join-Path $artifactRoot "dashboards"
if (Test-Path -Path $dashboardsDir) {
    $dashboardJsonFiles = @(Get-ChildItem -Path $dashboardsDir -File -Filter "*.json" -Recurse)
    if ($dashboardJsonFiles.Count -eq 0) {
        Write-Host "Dashboards folder detected at fabric/dashboards but no JSON dashboard definitions were found." -ForegroundColor Yellow
    } else {
        Write-Host "Deploying Power BI dashboards from definitions..." -ForegroundColor Cyan
        foreach ($dashboardFile in $dashboardJsonFiles) {
            try {
                $dashboardDefinition = Get-Content -Path $dashboardFile.FullName -Raw | ConvertFrom-Json
                $dashboardName = if ($dashboardDefinition.displayName) { [string]$dashboardDefinition.displayName } elseif ($dashboardDefinition.name) { [string]$dashboardDefinition.name } else { [System.IO.Path]::GetFileNameWithoutExtension($dashboardFile.Name) }
                if ($dashboardDefinition.PSObject.Properties.Name -contains "linkedReports") {
                    foreach ($linkedReport in @($dashboardDefinition.linkedReports)) {
                        $linkedReportName = [string]$linkedReport
                        if ([string]::IsNullOrWhiteSpace($linkedReportName)) {
                            continue
                        }

                        $reportExisting = Invoke-RestMethod -Method Get -Uri "https://api.powerbi.com/v1.0/myorg/groups/$($target.workspaceId)/reports" -Headers @{ Authorization = "Bearer $token" }
                        $match = $reportExisting.value | Where-Object { $_.name -eq $linkedReportName -or $_.name -eq ($linkedReportName -replace "-", " ") } | Select-Object -First 1
                        if ($null -eq $match) {
                            Write-Warning "Dashboard '$dashboardName' references linked report '$linkedReportName' but the report is not present in workspace yet."
                        }
                    }
                }

                Ensure-PowerBiDashboard -WorkspaceId $target.workspaceId -DashboardName $dashboardName -Token $token -DryRun $dryRun
            } catch {
                $artifactItemDeploymentWarnings += "Dashboard definition '$($dashboardFile.Name)' could not be applied. $($_.Exception.Message)"
                Write-Warning "Could not deploy dashboard from '$($dashboardFile.FullName)'. $($_.Exception.Message)"
            }
        }
    }
} else {
    Write-Host "No fabric/dashboards folder found. Dashboard creation is skipped until dashboard definitions are added to fabric/dashboards." -ForegroundColor Yellow
}

$lookbackDays = 730
if ($runtime.training -and ($runtime.training.PSObject.Properties.Name -contains "lookbackDays")) {
    $lookbackDays = [int]$runtime.training.lookbackDays
}

$generatedObjectsDir = Join-Path $artifactRoot "output/objects"
$ontologySourcePath = Join-Path $artifactRoot "ontology/fabric_iq_ontology.ttl"
$ontologyTriplesCsvPath = Join-Path $generatedObjectsDir "ontology_triples.csv"

Write-Host "Materializing ontology triples table artifact..." -ForegroundColor Cyan
if ($dryRun) {
    Write-Host "[WhatIf] Would run: python scripts/parse_ontology_to_table.py --ontology $ontologySourcePath --output $ontologyTriplesCsvPath --name fabric_iq_ontology" -ForegroundColor Yellow
} else {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        throw "Python is required to parse ontology to table CSV. Ensure Python 3 is available in PATH."
    }

    & python "scripts/parse_ontology_to_table.py" --ontology $ontologySourcePath --output $ontologyTriplesCsvPath --name "fabric_iq_ontology"
    if ($LASTEXITCODE -ne 0) {
        throw "Ontology parse-to-table step failed with exit code $LASTEXITCODE"
    }
}

if ($mockDataEnabled) {
    Write-Host "[NON-CUSTOMER/DEMO] Generating synthetic data objects for OneLake upload..." -ForegroundColor Cyan
    if ($dryRun) {
        Write-Host "[WhatIf] Would run: python fabric/notebooks/generate_data_objects.py --days $lookbackDays --output-dir fabric/output/objects" -ForegroundColor Yellow
    } else {
        if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
            throw "Python is required to generate data objects. Ensure Python 3 is available in PATH."
        }

        & python "fabric/notebooks/generate_data_objects.py" --days $lookbackDays --output-dir "fabric/output/objects"
        if ($LASTEXITCODE -ne 0) {
            throw "Data generation script failed with exit code $LASTEXITCODE"
        }
    }
} else {
    Write-Host "[CUSTOMER-SAFE] Mock data generation is disabled. Existing customer OneLake data will be preserved." -ForegroundColor Green
}

Write-Host "Publishing deployment artifacts and data files to OneLake..." -ForegroundColor Cyan
$storageToken = ""
if (-not $dryRun) {
    $storageToken = az account get-access-token --resource "https://storage.azure.com/" --query accessToken -o tsv
    if ([string]::IsNullOrWhiteSpace($storageToken)) {
        throw "Unable to acquire OneLake storage token."
    }
}

$oneLakeUploadFiles = @()
$ontologyFiles = Get-FilesRecursively -Path (Join-Path $artifactRoot "ontology")
$semanticFiles = Get-FilesRecursively -Path (Join-Path $artifactRoot "semantic-model")
$sqlFiles = Get-FilesRecursively -Path (Join-Path $artifactRoot "sql")
$reportFiles = Get-FilesRecursively -Path (Join-Path $artifactRoot "reports")
$dashboardFiles = Get-FilesRecursively -Path (Join-Path $artifactRoot "dashboards")
$objectFiles = Get-FilesRecursively -Path $generatedObjectsDir

$oneLakeUploadFiles += $ontologyFiles
$oneLakeUploadFiles += $semanticFiles
$oneLakeUploadFiles += $sqlFiles
$oneLakeUploadFiles += $notebookFiles
$oneLakeUploadFiles += $reportFiles
$oneLakeUploadFiles += $dashboardFiles
$oneLakeUploadFiles += $objectFiles

if (-not $oneLakeUploadFiles -or $oneLakeUploadFiles.Count -eq 0) {
    throw "No files were collected for OneLake publication."
}

foreach ($file in $oneLakeUploadFiles) {
    $relativeFromFabricRoot = (Get-RelativePathSafe -BasePath $artifactRoot -TargetPath $file.FullName).Replace("\\", "/")
    $destination = "deployment/$relativeFromFabricRoot"
    Publish-OneLakeFile -WorkspaceId $target.workspaceId -LakehouseId $lakehouseId -RelativeDestinationPath $destination -SourcePath $file.FullName -Token $storageToken -DryRun $dryRun
}

# Register ontology triples CSV as a Lakehouse Delta table so it is visible in the workspace Lakehouse explorer.
Write-Host "Registering ontology Lakehouse table (ontology.ontology_triples)..." -ForegroundColor Cyan
$ontologySchemaName = "ontology"
$ontologyTableName = "ontology_triples"
$ontologyRelativePath = "Files/deployment/output/objects/ontology_triples.csv"
$ontologyLoadUrl = "https://api.fabric.microsoft.com/v1/workspaces/$workspaceId/lakehouses/$lakehouseId/tables/$([Uri]::EscapeDataString($ontologyTableName))/load?schema=$([Uri]::EscapeDataString($ontologySchemaName))"
$ontologyLoadBody = @{
    relativePath = $ontologyRelativePath
    pathType = "File"
    mode = "Overwrite"
    recursive = $false
    formatOptions = @{
        format = "Csv"
        header = $true
        delimiter = ","
    }
}

if ($dryRun) {
    Write-Host "[WhatIf] Would POST Lakehouse Load Table API: $ontologyLoadUrl with relativePath=$ontologyRelativePath" -ForegroundColor Yellow
} else {
    try {
        $ontologyLoadResponse = Invoke-PowerBiApiRaw -Method "POST" -Url $ontologyLoadUrl -Token $token -Body $ontologyLoadBody
        $ontologyOperationUrl = Resolve-FabricOperationUrl -Response $ontologyLoadResponse -WorkspaceId $workspaceId
        if (-not [string]::IsNullOrWhiteSpace([string]$ontologyOperationUrl)) {
            Wait-FabricOperation -OperationUrl $ontologyOperationUrl -Token $token -TimeoutSeconds 600 | Out-Null
        }
        Write-Host "Ontology Lakehouse table registered: $ontologySchemaName.$ontologyTableName" -ForegroundColor Green
    } catch {
        Write-Warning "Ontology Lakehouse table registration failed: $($_.Exception.Message)"
        $artifactItemDeploymentWarnings += "Ontology Lakehouse table '$ontologySchemaName.$ontologyTableName' was not registered. Ontology CSV is still published to OneLake at $ontologyRelativePath."
    }
}

if ($mockDataEnabled -and -not $dryRun) {
    $minimumDataFile = Join-Path $generatedObjectsDir "ecc.zspm_shortages.csv"
    if (-not (Test-Path -Path $minimumDataFile)) {
        throw "Expected generated data file was not found after generation: $minimumDataFile"
    }

    Write-Host "Verified generated data presence: $minimumDataFile" -ForegroundColor Green
}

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
        if (Test-Path -Path "dashboards") {
            $artifactPaths += "dashboards"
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
        $semanticExisting = Get-FabricItemByName -WorkspaceId $target.workspaceId -DisplayName $semanticModelName -Type "SemanticModel" -Token $token
        if ($null -ne $semanticExisting) {
            Assert-FabricItemExists -WorkspaceId $target.workspaceId -DisplayName $semanticModelName -Type "SemanticModel" -Token $token
        } else {
            Write-Warning "Semantic model item '$semanticModelName' is not present in the workspace. A valid Fabric semantic model definition (model.bim + definition.pbism or TMDL definition) is required for item deployment."
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($reportName)) {
        $reportExisting = Get-FabricItemByName -WorkspaceId $target.workspaceId -DisplayName $reportName -Type "Report" -Token $token
        if ($null -ne $reportExisting) {
            Assert-FabricItemExists -WorkspaceId $target.workspaceId -DisplayName $reportName -Type "Report" -Token $token
        } else {
            Write-Warning "Report item '$reportName' is not present in the workspace. Add report definition artifacts under fabric/reports to enable report deployment."
        }
    }
}

# Deploy/overwrite the Fabric Ontology item (preview) with business entities + relationships.
Write-Host "Deploying Fabric Ontology item (on_part_shortages) entities and relationships..." -ForegroundColor Cyan
$ontologyEntitiesDir = Join-Path (Resolve-Path "fabric/ontology").Path "entities"
if (-not (Test-Path -Path $ontologyEntitiesDir)) {
    Write-Warning "Ontology entities source dir not found: $ontologyEntitiesDir. Skipping ontology item deployment."
} else {
    if ($dryRun) {
        Write-Host "[WhatIf] Would run: python scripts/deploy_fabric_ontology.py --workspace $($target.workspaceId) --lakehouse $lakehouseId --source $ontologyEntitiesDir --dry-run" -ForegroundColor Yellow
    } else {
        if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
            throw "Python is required to deploy the Fabric Ontology item. Ensure Python 3 is available in PATH."
        }
        $env:FABRIC_WORKSPACE_ID = $target.workspaceId
        $env:FABRIC_LAKEHOUSE_ID = $lakehouseId
        & python "scripts/deploy_fabric_ontology.py" --source $ontologyEntitiesDir
        if ($LASTEXITCODE -ne 0) {
            throw "Fabric Ontology item deployment failed with exit code $LASTEXITCODE"
        }
    }
}

Write-Host "Fabric deployment complete: core items plus OneLake artifact/data publication succeeded." -ForegroundColor Green
if ($artifactItemDeploymentWarnings.Count -gt 0) {
    Write-Host "Deployment completed with warnings for item-definition imports:" -ForegroundColor Yellow
    foreach ($warningEntry in $artifactItemDeploymentWarnings) {
        Write-Host " - $warningEntry" -ForegroundColor Yellow
    }
}
