# Stream-upload a zip to Azure App Service OneDeploy using .NET HttpClient with
# StreamContent (true streaming, no full-buffer-in-memory). Reliable for files
# >100 MB where curl returns 400.0 BadRequest and Invoke-WebRequest hangs.
#
# Usage:
#   ./scripts/_onedeploy_stream.ps1 -App fabriciq-shortages-api-b3 -ZipPath ui-dist/fabriciq-api.zip
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$App,
    [Parameter(Mandatory=$true)][string]$ZipPath,
    [int]$TimeoutMinutes = 30,
    [int]$MaxAttempts = 6,
    [int]$RetryDelaySec = 20,
    [switch]$Clean = $true,
    [switch]$Restart = $true
)

if (-not (Test-Path $ZipPath)) { throw "Zip not found: $ZipPath" }
$tok = az account get-access-token --resource https://management.azure.com --query accessToken -o tsv
if (-not $tok) { throw "Failed to obtain ARM token" }

# Force TLS 1.2 (PowerShell 5.1 default is TLS 1.0/1.1 which SCM rejects).
[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12

Add-Type -AssemblyName System.Net.Http
$handler = New-Object System.Net.Http.HttpClientHandler
$handler.SslProtocols = [System.Security.Authentication.SslProtocols]::Tls12
$client  = New-Object System.Net.Http.HttpClient($handler)
$client.Timeout = [TimeSpan]::FromMinutes($TimeoutMinutes)
$client.DefaultRequestHeaders.Authorization = `
    New-Object System.Net.Http.Headers.AuthenticationHeaderValue("Bearer", $tok)
# Keep Expect:100-continue ENABLED for large bodies - SCM uses it to validate
# auth/size before accepting the upload. Disabling it caused HttpRequestException
# on the first PostAsync.
$client.DefaultRequestHeaders.ExpectContinue = $true

$zipFull = (Resolve-Path $ZipPath).Path
$sizeMb = [math]::Round((Get-Item $zipFull).Length / 1MB, 2)
try {
    $qs = "type=zip&async=true"
    if ($Clean)   { $qs += "&clean=true" }
    if ($Restart) { $qs += "&restart=true" }
    $url = "https://$App.scm.azurewebsites.net/api/publish?$qs"

    $attempt = 0
    $resp = $null
    while ($true) {
        $attempt++
        # Open a fresh FileStream each attempt - StreamContent disposes it.
        $fs = [System.IO.File]::OpenRead($zipFull)
        $content = New-Object System.Net.Http.StreamContent($fs)
        $content.Headers.ContentType = `
            [System.Net.Http.Headers.MediaTypeHeaderValue]::Parse("application/zip")
        $content.Headers.ContentLength = $fs.Length

        Write-Host "[attempt $attempt/$MaxAttempts] Uploading $sizeMb MB -> $url"
        $sw = [Diagnostics.Stopwatch]::StartNew()
        try {
            $resp = $client.PostAsync($url, $content).GetAwaiter().GetResult()
            $sw.Stop()
            break
        } catch {
            $sw.Stop()
            try { $content.Dispose() } catch {}
            try { $fs.Dispose() } catch {}
            $ex = $_.Exception
            $isPortExhaust = $false
            while ($ex) {
                if ($ex -is [System.Net.Sockets.SocketException] -and $ex.SocketErrorCode -eq [System.Net.Sockets.SocketError]::AddressAlreadyInUse) {
                    $isPortExhaust = $true; break
                }
                if ($ex.Message -match 'Only one usage of each socket') { $isPortExhaust = $true; break }
                $ex = $ex.InnerException
            }
            Write-Host "  attempt $attempt failed in $([math]::Round($sw.Elapsed.TotalSeconds,1))s: $($_.Exception.Message)"
            $ex = $_.Exception
            while ($ex.InnerException) { $ex = $ex.InnerException; Write-Host "  inner: $($ex.GetType().Name) :: $($ex.Message)" }
            if ($attempt -ge $MaxAttempts) { throw "Upload failed after $MaxAttempts attempts" }
            if ($isPortExhaust) {
                Write-Host "  (ephemeral port exhaustion - waiting $RetryDelaySec s for TCP TIME_WAIT to recycle)"
            }
            Start-Sleep -Seconds $RetryDelaySec
        }
    }
    Write-Host "HTTP $([int]$resp.StatusCode) ($($resp.StatusCode))  elapsed=$([math]::Round($sw.Elapsed.TotalSeconds,1))s"

    if ($resp.Headers.Contains('Location')) {
        Write-Host "Location: $(($resp.Headers.GetValues('Location'))[0])"
    }
    if ($resp.Headers.Contains('SCM-DEPLOYMENT-ID')) {
        Write-Host "SCM-DEPLOYMENT-ID: $(($resp.Headers.GetValues('SCM-DEPLOYMENT-ID'))[0])"
    }
    if (-not $resp.IsSuccessStatusCode) {
        $body = $resp.Content.ReadAsStringAsync().GetAwaiter().GetResult()
        Write-Host "BODY: $body"
        exit 2
    }
} finally {
    $client.Dispose()
}
