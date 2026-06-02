# Bisect probe: test dataSources-only and actions-only payloads separately
# to isolate which is rejected. Throwaway.

[CmdletBinding()]
param(
  [string]$WorkspaceId = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d",
  [string]$AgentId     = "19b27ae5-6c88-4a9d-9833-8cbf82f9f041",
  [string]$OntologyId  = "81ddb082-ec37-475b-bba2-3cb159657a07",
  [string]$NotebookId  = "a6e42428-38f6-43b5-8257-f25222109dda"
)

$ErrorActionPreference = "Continue"
[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12

$tok = az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv
$h   = @{ Authorization = "Bearer $tok"; "Content-Type" = "application/json" }
$url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/updateDefinition?updateMetadata=False"

function Send-Cfg([string]$Label, $cfgObj) {
  Write-Host ""
  Write-Host "=================================================================" -ForegroundColor Cyan
  Write-Host "TEST: $Label" -ForegroundColor Cyan
  Write-Host "=================================================================" -ForegroundColor Cyan
  $cfgJson = $cfgObj | ConvertTo-Json -Depth 50
  Write-Host "--- Configurations.json ---"
  Write-Host $cfgJson
  $plt = [ordered]@{
    '$schema' = "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json"
    metadata  = [ordered]@{ type = "OperationsAgent"; displayName = "opsAgent_part_shortages" }
    config    = [ordered]@{ version = "2.0"; logicalId = "00000000-0000-0000-0000-000000000000" }
  }
  $pltJson = $plt | ConvertTo-Json -Depth 50
  $cfgB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($cfgJson))
  $pltB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($pltJson))
  $body = [ordered]@{
    definition = [ordered]@{
      format = "OperationsAgentV1"
      parts  = @(
        [ordered]@{ path = "Configurations.json"; payload = $cfgB64; payloadType = "InlineBase64" }
        [ordered]@{ path = ".platform";           payload = $pltB64; payloadType = "InlineBase64" }
      )
    }
  } | ConvertTo-Json -Depth 50 -Compress

  try {
    $resp = Invoke-WebRequest -Method POST -Uri $url -Headers $h -Body $body -UseBasicParsing
    Write-Host ("STATUS: {0}" -f $resp.StatusCode) -ForegroundColor Green
    Write-Host "RESPONSE:"; Write-Host $resp.Content
  } catch {
    Write-Host "EXCEPTION: $($_.Exception.Message)" -ForegroundColor Red
    if ($_.Exception.Response) {
      try {
        $stream = $_.Exception.Response.GetResponseStream()
        $reader = New-Object System.IO.StreamReader($stream)
        $errBody = $reader.ReadToEnd()
        Write-Host "BODY: $errBody" -ForegroundColor Red
      } catch {}
    }
  }
}

# ---------- TEST 1: dataSources only (no actions) ----------
Send-Cfg -Label "dataSources only (1x Ontology, actions empty)" -cfgObj ([ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{
    goals = "- bisect probe"
    instructions = "bisect"
    dataSources = [ordered]@{
      shortagesOntology = [ordered]@{
        id          = $OntologyId
        type        = "Ontology"
        workspaceId = $WorkspaceId
      }
    }
    actions = @{}
  }
  shouldRun = $false
})

# ---------- TEST 2: actions only (no dataSources) -- PowerAutomateAction only ----------
Send-Cfg -Label "actions: PowerAutomateAction only" -cfgObj ([ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{
    goals = "- bisect"
    instructions = "bisect"
    dataSources = @{}
    actions = [ordered]@{
      probePA = [ordered]@{
        id          = [Guid]::NewGuid().ToString()
        displayName = "ProbePA"
        description = "PowerAutomate only"
        kind        = "PowerAutomateAction"
        parameters  = @( [ordered]@{ name = "shortage_id"; description = "p" } )
      }
    }
  }
  shouldRun = $false
})

# ---------- TEST 3: actions only -- FabricJobAction only ----------
Send-Cfg -Label "actions: FabricJobAction only" -cfgObj ([ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{
    goals = "- bisect"
    instructions = "bisect"
    dataSources = @{}
    actions = [ordered]@{
      probeFJ = [ordered]@{
        id          = [Guid]::NewGuid().ToString()
        displayName = "ProbeFJ"
        description = "FabricJob only"
        kind        = "FabricJobAction"
        parameters  = @( [ordered]@{ name = "shortage_id"; description = "p" } )
        connection  = [ordered]@{
          jobArtifactId  = $NotebookId
          jobWorkspaceId = $WorkspaceId
          itemType       = "Notebook"
          jobType        = "RunNotebook"
        }
      }
    }
  }
  shouldRun = $false
})

# ---------- TEST 4: restore the known-good empty {} state so the agent is left clean ----------
Send-Cfg -Label "RESTORE: empty dataSources + actions" -cfgObj ([ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{
    goals = "- bisect cleanup -- leaving for next real publish"
    instructions = "cleanup"
    dataSources = @{}
    actions = @{}
  }
  shouldRun = $false
})
