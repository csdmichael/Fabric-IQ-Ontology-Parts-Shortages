# THROWAWAY probe: try to publish the OperationsAgent definition WITH knowledge + actions
# to learn which action 'kind' the live API accepts and what the dataSources block looks like.
# Will be deleted before commit.

[CmdletBinding()]
param(
  [string]$WorkspaceId = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d",
  [string]$AgentId     = "19b27ae5-6c88-4a9d-9833-8cbf82f9f041",
  [string]$OntologyId  = "81ddb082-ec37-475b-bba2-3cb159657a07",
  [string]$NotebookId  = "a6e42428-38f6-43b5-8257-f25222109dda" # 05_ml_prediction_action_recommender
)

$ErrorActionPreference = "Stop"
[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12

$tok = az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv
$h   = @{ Authorization = "Bearer $tok"; "Content-Type" = "application/json" }

# Probe 1: PowerAutomateAction WITHOUT connection block, FabricJobAction WITH connection block.
# Plus one Ontology dataSource entry.

$cfg = [ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration = [ordered]@{
    goals = "- probe"
    instructions = "probe"
    dataSources = [ordered]@{
      shortagesOntology = [ordered]@{
        id          = $OntologyId
        type        = "Ontology"
        workspaceId = $WorkspaceId
      }
    }
    actions = [ordered]@{
      probePowerAutomate = [ordered]@{
        id          = [Guid]::NewGuid().ToString()
        displayName = "ProbePowerAutomate"
        description = "Probe: PowerAutomateAction without connection block"
        kind        = "PowerAutomateAction"
        parameters  = @(
          [ordered]@{ name = "shortage_id"; description = "Test param" }
        )
      }
      probeFabricJob = [ordered]@{
        id          = [Guid]::NewGuid().ToString()
        displayName = "ProbeFabricJob"
        description = "Probe: FabricJobAction with notebook connection"
        kind        = "FabricJobAction"
        parameters  = @(
          [ordered]@{ name = "shortage_id"; description = "Test param" }
        )
        connection  = [ordered]@{
          jobArtifactId   = $NotebookId
          jobWorkspaceId  = $WorkspaceId
          itemType        = "Notebook"
          jobType         = "RunNotebook"
        }
      }
    }
  }
  shouldRun = $false
}

$plt = [ordered]@{
  '$schema' = "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json"
  metadata  = [ordered]@{ type = "OperationsAgent"; displayName = "opsAgent_part_shortages" }
  config    = [ordered]@{ version = "2.0"; logicalId = "00000000-0000-0000-0000-000000000000" }
}

$cfgJson = $cfg | ConvertTo-Json -Depth 50
$pltJson = $plt | ConvertTo-Json -Depth 50

Write-Host "--- Configurations.json being sent ---" -ForegroundColor Cyan
Write-Host $cfgJson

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

$url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/updateDefinition?updateMetadata=False"
Write-Host ""
Write-Host "POST $url" -ForegroundColor Cyan

try {
  $resp = Invoke-WebRequest -Method POST -Uri $url -Headers $h -Body $body -UseBasicParsing
  Write-Host ("STATUS: {0}" -f $resp.StatusCode) -ForegroundColor Green
  Write-Host "RESPONSE:"
  Write-Host $resp.Content
} catch {
  Write-Host "EXCEPTION:" -ForegroundColor Red
  Write-Host $_.Exception.Message
  if ($_.Exception.Response) {
    $stream = $_.Exception.Response.GetResponseStream()
    $reader = New-Object System.IO.StreamReader($stream)
    $errBody = $reader.ReadToEnd()
    Write-Host "RESPONSE BODY:" -ForegroundColor Red
    Write-Host $errBody
  }
}
