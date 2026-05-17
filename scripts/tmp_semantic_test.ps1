$ErrorActionPreference = 'Stop'
$ws = '2b2c447d-86e1-4982-a5b6-09d2e0f3482d'
$name = 'sm-import-test-' + [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()

$model = @"
{
  "name": "sm_import_test",
  "compatibilityLevel": 1567,
  "model": {
    "culture": "en-US",
    "defaultPowerBIDataSourceVersion": "powerBI_V3",
    "tables": [
      {
        "name": "HealthCheck",
        "columns": [
          {
            "name": "Message",
            "dataType": "string",
            "sourceColumn": "Message"
          }
        ],
        "partitions": [
          {
            "name": "HealthCheck",
            "mode": "import",
            "source": {
              "type": "m",
              "expression": [
                "let",
                "    Source = #table({\"Message\"}, {{\"FabricSemanticModel\"}})",
                "in",
                "    Source"
              ]
            }
          }
        ]
      }
    ]
  }
}
"@

$pbism = '{"version":"1.0"}'
$modelPayload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($model))
$pbismPayload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($pbism))
$token = az account get-access-token --resource https://analysis.windows.net/powerbi/api --query accessToken -o tsv
$h = @{ Authorization = "Bearer $token" }
$body = @{
  displayName = $name
  type = 'SemanticModel'
  definition = @{
    parts = @(
      @{ path = 'model.bim'; payload = $modelPayload; payloadType = 'InlineBase64' },
      @{ path = 'definition.pbism'; payload = $pbismPayload; payloadType = 'InlineBase64' }
    )
  }
} | ConvertTo-Json -Depth 30

$resp = Invoke-WebRequest -Method Post -Uri "https://api.fabric.microsoft.com/v1/workspaces/$ws/items" -Headers $h -Body $body -ContentType 'application/json' -UseBasicParsing
"STATUS=$($resp.StatusCode)"
$op = $resp.Headers['x-ms-operation-id']
"OP=$op"
Start-Sleep -Seconds 8
Invoke-RestMethod -Method Get -Uri "https://api.fabric.microsoft.com/v1/operations/$op" -Headers $h | ConvertTo-Json -Depth 20
