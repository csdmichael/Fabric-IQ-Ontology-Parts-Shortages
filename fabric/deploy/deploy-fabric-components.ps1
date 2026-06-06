param(
    [string]$TargetConfigPath = "deployments/config/deployment.target.json",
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

function Get-FabricNotebookPySource {
    # The canonical Fabric notebook source format (`# CELL **** / # MARKDOWN ****
    # / # METADATA ****` markers) is already what lives in `.fabric.py`. Read
    # it as-is -- no conversion required. The .ipynb format was retired.
    param(
        [Parameter(Mandatory = $true)][string]$NotebookPath
    )

    if (-not (Test-Path -Path $NotebookPath)) {
        throw "Notebook source file not found: $NotebookPath"
    }

    return Get-Content -Path $NotebookPath -Raw
}

function Try-Ensure-NotebookItemFromIpynb {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspaceId,
        [Parameter(Mandatory = $true)][string]$NotebookName,
        [Parameter(Mandatory = $true)][string]$NotebookPath,
        [Parameter(Mandatory = $true)][string]$Token,
        [bool]$DryRun,
        [bool]$UpdateIfExists = $true
    )

    try {
        $notebookPy = Get-FabricNotebookPySource -NotebookPath $NotebookPath
        $payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($notebookPy))
        $parts = @(
            @{
                path = "notebook-content.py"
                payload = $payload
                payloadType = "InlineBase64"
            }
        )

        $existing = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $NotebookName -Type "Notebook" -Token $Token
        if ($null -ne $existing) {
            if (-not $UpdateIfExists) {
                Write-Host "Exists: Notebook '$NotebookName' (id: $($existing.id))" -ForegroundColor Green
                return $true
            }

            if ($DryRun) {
                Write-Host "[WhatIf] Would update Notebook '$NotebookName' (id: $($existing.id)) from $NotebookPath" -ForegroundColor Yellow
                return $true
            }

            Update-FabricItemDefinitionParts -WorkspaceId $WorkspaceId -ItemId $existing.id -Token $Token -DefinitionParts $parts -DisplayContext "Notebook '$NotebookName'"
            return $true
        }

        if ($DryRun) {
            Write-Host "[WhatIf] Would create Notebook '$NotebookName' from $NotebookPath" -ForegroundColor Yellow
            return $true
        }

        $body = @{
            displayName = $NotebookName
            type = "Notebook"
            definition = @{
                parts = $parts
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

function Invoke-FabricApi {
    param(
        [string]$Method,
        [string]$Url,
        [string]$Token,
        $Body
    )
    $headers = @{ Authorization = "Bearer $Token"; "Content-Type" = "application/json" }
    if ($null -ne $Body) {
        $json = $Body | ConvertTo-Json -Depth 10 -Compress
        return Invoke-RestMethod -Method $Method -Uri $Url -Headers $headers -Body $json
    }
    return Invoke-RestMethod -Method $Method -Uri $Url -Headers $headers
}

function Move-FabricItemToFolderWithRetry {
    param(
        [string]$WorkspaceId,
        [string]$ItemId,
        [string]$TargetFolderId,
        [string]$Token,
        [int]$MaxAttempts = 5
    )
    $url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items/$ItemId/move"
    $headers = @{ Authorization = "Bearer $Token"; "Content-Type" = "application/json" }
    $body = (@{ targetFolderId = $TargetFolderId } | ConvertTo-Json -Compress)
    for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
        try {
            Invoke-RestMethod -Method POST -Uri $url -Headers $headers -Body $body | Out-Null
            return $true
        } catch {
            $code = 0
            if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode.value__ }
            # 400 == child item (e.g. ontology auto-gen GraphModel/Lakehouse/SQLEndpoint).
            # These follow their parent automatically; do not retry.
            if ($code -eq 400) { return $false }
            if ($code -eq 429) {
                $retryAfter = $null
                if ($_.Exception.Response.Headers["Retry-After"]) {
                    $retryAfter = [int]$_.Exception.Response.Headers["Retry-After"]
                }
                $wait = if ($retryAfter) { $retryAfter } else { 5 * $attempt }
                Write-Host ("    [429] rate-limited; waiting {0}s (attempt {1}/{2})" -f $wait, $attempt, $MaxAttempts) -ForegroundColor Yellow
                Start-Sleep -Seconds $wait
                continue
            }
            throw
        }
    }
    throw "Move failed after $MaxAttempts attempts (rate-limited)."
}

function Ensure-FabricWorkspaceFolderLayout {
    # Idempotent: creates the 6 organizing folders (if missing) and moves known
    # items into them. Folder layout:
    #   ML Notebooks : 01-06 design + prediction notebooks
    #   Ontology v1  : on_part_shortages          (graph + lakehouse + SQLEndpoint follow as children)
    #   Ontology v2  : on_part_shortages_business (graph + lakehouse + SQLEndpoint follow as children)
    #                  + 07_materialize_business_views notebook
    #   Reporting    : 2 Dashboards + 2 Reports + semantic model
    #   Agents       : DataAgent + OperationsAgent + Reflexes
    #   old          : retired lakehouse + experiments
    #
    # Notes:
    #  * Ontology auto-gen GraphModel/Lakehouse/SQLEndpoint are CHILD items and
    #    are not independently movable (400 BadRequest). They follow the
    #    parent Ontology automatically. Move-FabricItemToFolderWithRetry
    #    treats 400 as a non-error skip.
    #  * Fabric move endpoint rate-limits at ~5-6 ops per burst. Pace ~1.5s
    #    between calls and retry 429 honoring Retry-After.
    #  * Workspace root (no folder) intentionally keeps the live data plane:
    #    lh_part_shortages_v2 + its SQLEndpoint + wh_part_shortages.
    param(
        [string]$WorkspaceId,
        [string]$Token,
        [bool]$DryRun
    )

    Write-Host "Ensuring Fabric workspace folder layout..." -ForegroundColor Cyan
    $base = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId"

    try {
        $items = (Invoke-FabricApi -Method "GET" -Url "$base/items" -Token $Token).value
    } catch {
        Write-Warning "Could not list workspace items; skipping folder layout. $($_.Exception.Message)"
        return
    }

    $folders = @()
    try {
        $folders = (Invoke-FabricApi -Method "GET" -Url "$base/folders" -Token $Token).value
    } catch {
        Write-Warning "Could not list workspace folders (preview API may be unavailable); skipping folder layout. $($_.Exception.Message)"
        return
    }

    function _GetFolderId([string]$name) {
        return ($folders | Where-Object { $_.displayName -eq $name } | Select-Object -First 1).id
    }

    function _EnsureFolder([string]$name) {
        $fid = _GetFolderId $name
        if ($fid) {
            Write-Host ("  [exists]  folder '{0}' id={1}" -f $name, $fid)
            return $fid
        }
        if ($DryRun) {
            Write-Host ("  [WhatIf]  create folder '{0}'" -f $name) -ForegroundColor Yellow
            return $null
        }
        try {
            $r = Invoke-FabricApi -Method "POST" -Url "$base/folders" -Token $Token -Body @{ displayName = $name }
            Write-Host ("  [created] folder '{0}' id={1}" -f $name, $r.id) -ForegroundColor Cyan
            $script:_DeployFolderCache = @($folders) + @($r)
            $folders += $r
            return $r.id
        } catch {
            Write-Warning "Could not create folder '$name'. $($_.Exception.Message)"
            return $null
        }
    }

    $mlId       = _EnsureFolder "ML Notebooks"
    $ontV1Id    = _EnsureFolder "Ontology v1"
    $ontV2Id    = _EnsureFolder "Ontology v2"
    $reportsId  = _EnsureFolder "Reporting"
    $agentsId   = _EnsureFolder "Agents"
    $oldId      = _EnsureFolder "old"

    function _Find([string]$type, [string]$displayName) {
        return $items | Where-Object { $_.type -eq $type -and $_.displayName -eq $displayName } | Select-Object -First 1
    }

    $plan = @()

    # ML Notebooks: 01-06 design + prediction
    foreach ($nb in $items | Where-Object { $_.type -eq "Notebook" -and $_.displayName -match '^0[1-6]_ml_(design|prediction)_' }) {
        $plan += [pscustomobject]@{ FolderName = "ML Notebooks"; FolderId = $mlId; Item = $nb }
    }

    # Ontology v1 (children follow automatically)
    $plan += [pscustomobject]@{ FolderName = "Ontology v1"; FolderId = $ontV1Id;   Item = (_Find "Ontology"       "on_part_shortages") }

    # Ontology v2 (children follow automatically) + the v2 materialization notebook
    $plan += [pscustomobject]@{ FolderName = "Ontology v2"; FolderId = $ontV2Id;   Item = (_Find "Ontology"       "on_part_shortages_business") }
    $plan += [pscustomobject]@{ FolderName = "Ontology v2"; FolderId = $ontV2Id;   Item = (_Find "Notebook"       "07_materialize_business_views") }

    # Reporting
    $plan += [pscustomobject]@{ FolderName = "Reporting";   FolderId = $reportsId; Item = (_Find "Dashboard"      "Shortages Executive Dashboard") }
    $plan += [pscustomobject]@{ FolderName = "Reporting";   FolderId = $reportsId; Item = (_Find "Dashboard"      "SPM Feedback and Resolution Dashboard") }
    $plan += [pscustomobject]@{ FolderName = "Reporting";   FolderId = $reportsId; Item = (_Find "Report"         "shortages-executive-report") }
    $plan += [pscustomobject]@{ FolderName = "Reporting";   FolderId = $reportsId; Item = (_Find "Report"         "spm-feedback-and-resolution-report") }
    $plan += [pscustomobject]@{ FolderName = "Reporting";   FolderId = $reportsId; Item = (_Find "SemanticModel"  "sm_part_shortages") }

    # Agents
    $plan += [pscustomobject]@{ FolderName = "Agents";      FolderId = $agentsId;  Item = (_Find "DataAgent"       "agent_part_shortages") }
    $plan += [pscustomobject]@{ FolderName = "Agents";      FolderId = $agentsId;  Item = (_Find "OperationsAgent" "opsAgent_part_shortages") }
    $plan += [pscustomobject]@{ FolderName = "Agents";      FolderId = $agentsId;  Item = (_Find "Reflex"          "ApproveClearingPath") }
    $plan += [pscustomobject]@{ FolderName = "Agents";      FolderId = $agentsId;  Item = (_Find "Reflex"          "DailyBrief") }

    # Retired
    $plan += [pscustomobject]@{ FolderName = "old";         FolderId = $oldId;     Item = (_Find "Lakehouse"       "lh_part_shortages_old") }
    $plan += [pscustomobject]@{ FolderName = "old";         FolderId = $oldId;     Item = (_Find "MLExperiment"    "ml_design_pipeline") }
    $plan += [pscustomobject]@{ FolderName = "old";         FolderId = $oldId;     Item = (_Find "MLExperiment"    "ml_design_smoke") }

    foreach ($p in $plan) {
        $it = $p.Item
        if (-not $it) { continue }
        if (-not $p.FolderId) {
            Write-Host ("  [skip]    {0,-15} {1,-50} -> {2} (folder not created)" -f $it.type, $it.displayName, $p.FolderName) -ForegroundColor Yellow
            continue
        }
        if ($it.folderId -eq $p.FolderId) {
            Write-Host ("  [already] {0,-15} {1,-50} -> {2}" -f $it.type, $it.displayName, $p.FolderName)
            continue
        }
        if ($DryRun) {
            Write-Host ("  [WhatIf]  {0,-15} {1,-50} -> {2}" -f $it.type, $it.displayName, $p.FolderName) -ForegroundColor Yellow
            continue
        }
        try {
            $ok = Move-FabricItemToFolderWithRetry -WorkspaceId $WorkspaceId -ItemId $it.id -TargetFolderId $p.FolderId -Token $Token
            if ($ok) {
                Write-Host ("  [moved]   {0,-15} {1,-50} -> {2}" -f $it.type, $it.displayName, $p.FolderName) -ForegroundColor Cyan
            } else {
                Write-Host ("  [skip]    {0,-15} {1,-50} (child item; follows parent)" -f $it.type, $it.displayName)
            }
        } catch {
            Write-Warning ("Could not move '{0}' -> {1}: {2}" -f $it.displayName, $p.FolderName, $_.Exception.Message)
        }
        Start-Sleep -Milliseconds 1500   # pace to avoid Fabric move rate limit (~5-6 ops per burst)
    }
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

$notebookFiles = Get-ChildItem -Path (Join-Path $artifactRoot "notebooks") -File -Filter "*.fabric.py"
if (-not $notebookFiles -or $notebookFiles.Count -eq 0) {
    throw "No notebook artifacts were found under fabric/notebooks. At least one .fabric.py is required."
}

Write-Host "Deploying notebook items..." -ForegroundColor Cyan
foreach ($notebookFile in $notebookFiles) {
    # Strip both `.py` and the trailing `.fabric` so e.g. 01_ml_design_risk_classifier.fabric.py
    # publishes as `01_ml_design_risk_classifier` in Fabric.
    $notebookName = [System.IO.Path]::GetFileNameWithoutExtension($notebookFile.Name)
    if ($notebookName.EndsWith('.fabric')) {
        $notebookName = $notebookName.Substring(0, $notebookName.Length - '.fabric'.Length)
    }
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

Write-Host "Skipping ontology triples materialization (strict customer CSV table scope)." -ForegroundColor Yellow
if (-not $dryRun) {
    $ontologyTriplesCsvPath = Join-Path $generatedObjectsDir "ontology_triples.csv"
    if (Test-Path -Path $ontologyTriplesCsvPath) {
        Remove-Item -Path $ontologyTriplesCsvPath -Force
        Write-Host "Removed generated ontology_triples.csv from deployment objects." -ForegroundColor Yellow
    }
}

Write-Host "[CUSTOMER-SAFE] Mock data generation is disabled in this workflow. Customer CSV ingestion is owned by workflow 08 (populate-demo-lakehouse-tables.ps1)." -ForegroundColor Green

# Organize newly-created and existing items into the canonical workspace
# folder layout (ML Notebooks / Ontology v1 / Ontology v2 / Reporting /
# Agents / old). Safe to re-run; already-placed items are skipped.
Ensure-FabricWorkspaceFolderLayout -WorkspaceId $target.workspaceId -Token $token -DryRun $dryRun

Write-Host "Publishing deployment artifacts to OneLake..." -ForegroundColor Cyan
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

$oneLakeUploadFiles += $ontologyFiles
$oneLakeUploadFiles += $semanticFiles
$oneLakeUploadFiles += $sqlFiles
$oneLakeUploadFiles += $notebookFiles
$oneLakeUploadFiles += $reportFiles
$oneLakeUploadFiles += $dashboardFiles

# CSV source-of-truth objects for OneLake tables are owned exclusively by
# workflow 08 (populate-demo-lakehouse-tables.ps1). Workflow 03 deploys
# Fabric items and archives non-CSV deployment artifacts; it never
# publishes customer table CSVs.

if (-not $oneLakeUploadFiles -or $oneLakeUploadFiles.Count -eq 0) {
    throw "No files were collected for OneLake publication."
}

foreach ($file in $oneLakeUploadFiles) {
    $relativeFromFabricRoot = (Get-RelativePathSafe -BasePath $artifactRoot -TargetPath $file.FullName).Replace("\\", "/")
    $destination = "deployment/$relativeFromFabricRoot"
    Publish-OneLakeFile -WorkspaceId $target.workspaceId -LakehouseId $lakehouseId -RelativeDestinationPath $destination -SourcePath $file.FullName -Token $storageToken -DryRun $dryRun
}

Write-Host "Skipping ontology Lakehouse table registration (strict customer CSV table scope)." -ForegroundColor Yellow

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

# Deploy the native Fabric Ontology item (preview) so the on_part_shortages graph is registered alongside
# the lakehouse, warehouse, semantic model, and reports. The Python script is idempotent: it discovers the
# item by display name and either creates or overwrites its definition with the curated entities under
# fabric/ontology/entities/.
$ontologyScript = Join-Path (Resolve-Path ".").Path "scripts/deploy_fabric_ontology.py"
if (Test-Path -Path $ontologyScript) {
    Write-Host "Deploying Fabric Ontology item (on_part_shortages)..." -ForegroundColor Cyan
    $pythonExe = $null
    $venvPython = Join-Path (Resolve-Path ".").Path ".venv\Scripts\python.exe"
    if (Test-Path -Path $venvPython) { $pythonExe = $venvPython }
    if ($null -eq $pythonExe) {
        $pyCmd = Get-Command -Name "python" -ErrorAction SilentlyContinue
        if ($null -ne $pyCmd) { $pythonExe = $pyCmd.Source }
    }
    if ($null -eq $pythonExe) {
        Write-Warning "Python executable not found; skipping Fabric Ontology item deployment."
    } else {
        $fabricApiToken = az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv
        if ([string]::IsNullOrWhiteSpace($fabricApiToken)) {
            Write-Warning "Unable to acquire Fabric API token; skipping Fabric Ontology item deployment."
        } else {
            $env:FABRIC_ACCESS_TOKEN = $fabricApiToken
            $env:FABRIC_WORKSPACE_ID = $target.workspaceId
            $lakehouseLookup = Get-FabricItemByName -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.lakehouse -Type "Lakehouse" -Token $token
            if ($null -ne $lakehouseLookup) {
                $env:FABRIC_LAKEHOUSE_ID = [string]$lakehouseLookup.id
            }
            try {
                & $pythonExe $ontologyScript --workspace $target.workspaceId --lakehouse $env:FABRIC_LAKEHOUSE_ID
                if ($LASTEXITCODE -ne 0) {
                    Write-Warning "Fabric Ontology item deployment exited with code $LASTEXITCODE."
                }
            }
            finally {
                Remove-Item Env:FABRIC_ACCESS_TOKEN -ErrorAction SilentlyContinue
            }
        }
    }
} else {
    Write-Warning "scripts/deploy_fabric_ontology.py not found; skipping Fabric Ontology item deployment."
}

# Deploy/overwrite the Fabric Operations Agent definition after ontology deployment.
# The operations-agent spec binds knowledge by ontology item displayName (itemName),
# so the provisioner resolves ontology id at runtime inside the current workspace.
$opsProvisionScript = Join-Path (Resolve-Path ".").Path "scripts/provision_operations_agent.ps1"
$opsSpecPath = Join-Path (Resolve-Path ".").Path "fabric/operations-agent/operations_agent_spec.json"
if ((Test-Path -Path $opsProvisionScript) -and (Test-Path -Path $opsSpecPath)) {
    Write-Host "Deploying Operations Agent (opsAgent_part_shortages)..." -ForegroundColor Cyan

    $opsSpec = Get-Content -Path $opsSpecPath -Raw | ConvertFrom-Json
    $opsAgentId = ""
    if ($opsSpec.PSObject.Properties.Name -contains "itemId") {
        $opsAgentId = [string]$opsSpec.itemId
    }
    if ([string]::IsNullOrWhiteSpace($opsAgentId) -and ($opsSpec.PSObject.Properties.Name -contains "portalConfigUrl")) {
        $portalUrl = [string]$opsSpec.portalConfigUrl
        if ($portalUrl -match "/operationalagents/([0-9a-fA-F-]{36})/") {
            $opsAgentId = $Matches[1]
        }
    }
    if ([string]::IsNullOrWhiteSpace($opsAgentId)) {
        # Current production agent from the known Power BI config URL.
        $opsAgentId = "19b27ae5-6c88-4a9d-9833-8cbf82f9f041"
    }

    $psHost = $null
    if ($PSVersionTable.PSEdition -eq "Core") {
        $psHost = (Get-Process -Id $PID).Path
    } elseif (Get-Command -Name "powershell.exe" -ErrorAction SilentlyContinue) {
        $psHost = "powershell.exe"
    } else {
        $psHost = (Get-Process -Id $PID).Path
    }

    $opsArgs = @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-File", $opsProvisionScript,
        "-WorkspaceId", [string]$target.workspaceId,
        "-AgentId", $opsAgentId,
        "-SpecPath", $opsSpecPath
    )
    if ($dryRun) {
        $opsArgs += "-WhatIfOnly"
    }

    & $psHost @opsArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Operations Agent provision script exited with code $LASTEXITCODE."
    }
} else {
    Write-Warning "Operations Agent provision script or spec not found; skipping Operations Agent deployment."
}

Write-Host "Fabric deployment complete: core items plus OneLake artifact/data publication succeeded." -ForegroundColor Green
if ($artifactItemDeploymentWarnings.Count -gt 0) {
    Write-Host "Deployment completed with warnings for item-definition imports:" -ForegroundColor Yellow
    foreach ($warningEntry in $artifactItemDeploymentWarnings) {
        Write-Host " - $warningEntry" -ForegroundColor Yellow
    }
}
