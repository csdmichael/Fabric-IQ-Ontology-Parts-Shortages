[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12
$ws  = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
$aid = "19b27ae5-6c88-4a9d-9833-8cbf82f9f041"
$ont = "81ddb082-ec37-475b-bba2-3cb159657a07"
$tok = az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv
$h   = @{ Authorization = "Bearer $tok"; "Content-Type" = "application/json" }
$url = "https://api.fabric.microsoft.com/v1/workspaces/$ws/operationsAgents/$aid/updateDefinition?updateMetadata=False"

function Test-Cfg {
  param([string]$Label, [object]$Cfg)
  $platform = [ordered]@{
    '$schema' = "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json"
    metadata  = [ordered]@{ type = "OperationsAgent"; displayName = "opsAgent_part_shortages" }
    config    = [ordered]@{ version = "2.0"; logicalId = "00000000-0000-0000-0000-000000000000" }
  }
  $cfgJson = $Cfg      | ConvertTo-Json -Depth 50
  $pltJson = $platform | ConvertTo-Json -Depth 50
  $b = [ordered]@{
    definition = [ordered]@{
      format = "OperationsAgentV1"
      parts  = @(
        [ordered]@{ path = "Configurations.json"; payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($cfgJson)); payloadType = "InlineBase64" },
        [ordered]@{ path = ".platform";           payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($pltJson)); payloadType = "InlineBase64" }
      )
    }
  } | ConvertTo-Json -Depth 50 -Compress
  Write-Host ""
  Write-Host ("=== {0} (cfg={1} bytes) ===" -f $Label, $cfgJson.Length) -ForegroundColor Cyan
  try {
    $r = Invoke-WebRequest -Method POST -Uri $url -Headers $h -Body $b -UseBasicParsing -ErrorAction Stop
    Write-Host ("  OK status={0}" -f $r.StatusCode) -ForegroundColor Green
  } catch {
    $code = 0; $body = ""
    try { $code = [int]$_.Exception.Response.StatusCode } catch {}
    try {
      $s = $_.Exception.Response.GetResponseStream()
      $rd = New-Object System.IO.StreamReader($s)
      $body = $rd.ReadToEnd()
    } catch {}
    Write-Host ("  FAIL http={0}" -f $code) -ForegroundColor Red
    Write-Host ("  body: {0}" -f $body) -ForegroundColor Red
  }
}

# T1: baseline -- goals + instructions, empty DS + actions (proven works)
Test-Cfg "T1-baseline-only-goals" ([ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{ goals = "- t1"; instructions = "t1"; dataSources = @{}; actions = @{} }
  shouldRun = $false
})

# T2: + Ontology dataSource only (using resolved id)
Test-Cfg "T2-add-ontology-ds" ([ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{
    goals = "- t2"; instructions = "t2"
    dataSources = [ordered]@{
      on_part_shortages = [ordered]@{
        id = $ont; type = "Ontology"; workspaceId = $ws
      }
    }
    actions = @{}
  }
  shouldRun = $false
})

# T3: 1 PowerAutomateAction only, no DS
Test-Cfg "T3-one-PA-no-ds" ([ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{
    goals = "- t3"; instructions = "t3"
    dataSources = @{}
    actions = [ordered]@{
      ApproveClearingPath = [ordered]@{
        id = [Guid]::NewGuid().ToString()
        displayName = "ApproveClearingPath"
        description = "approve"
        kind = "PowerAutomateAction"
        parameters = @([ordered]@{ name = "shortage_id"; description = "x" })
      }
    }
  }
  shouldRun = $false
})

# T4: 4 PowerAutomateActions, no DS
$multi = [ordered]@{}
foreach ($n in @("ApproveClearingPath","EscalateToProcurement","FlagDemandSpike","PostDailyDigest")) {
  $multi[$n] = [ordered]@{
    id = [Guid]::NewGuid().ToString()
    displayName = $n
    description = "x"
    kind = "PowerAutomateAction"
    parameters = @([ordered]@{ name = "p"; description = "p" })
  }
}
Test-Cfg "T4-four-PA-no-ds" ([ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{ goals = "- t4"; instructions = "t4"; dataSources = @{}; actions = $multi }
  shouldRun = $false
})

# Final cleanup to baseline so we don't leave junk in the live agent
Test-Cfg "T5-cleanup" ([ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{ goals = "- cleanup"; instructions = "cleanup"; dataSources = @{}; actions = @{} }
  shouldRun = $false
})
