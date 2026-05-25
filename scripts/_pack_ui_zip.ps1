# Build a POSIX-path zip of ui-dist\staging for Kudu zipdeploy on Linux App Service.
# See user memory: Windows->Linux zip recipe requires manual ZipArchive loop with '\\' -> '/'.
[CmdletBinding()]
param(
    [string]$Source = (Resolve-Path "$PSScriptRoot\..\ui-dist\staging").Path,
    [string]$OutZip = (Join-Path (Resolve-Path "$PSScriptRoot\..\ui-dist").Path 'ui-package.zip')
)

Add-Type -AssemblyName System.IO.Compression.FileSystem | Out-Null

if (Test-Path $OutZip) { Remove-Item $OutZip -Force }

$root = (Resolve-Path $Source).Path
$fs   = [System.IO.File]::Create($OutZip)
$zip  = New-Object System.IO.Compression.ZipArchive($fs, [System.IO.Compression.ZipArchiveMode]::Create)

$count = 0
try {
    Get-ChildItem -Path $root -Recurse -File | ForEach-Object {
        $rel = $_.FullName.Substring($root.Length + 1) -replace '\\', '/'
        $entry = $zip.CreateEntry($rel, [System.IO.Compression.CompressionLevel]::Fastest)
        $es = $entry.Open()
        $fr = [System.IO.File]::OpenRead($_.FullName)
        try { $fr.CopyTo($es) } finally { $fr.Dispose(); $es.Dispose() }
        $count++
    }
}
finally {
    $zip.Dispose()
    $fs.Dispose()
}

$len = (Get-Item $OutZip).Length
Write-Host "Wrote $count entries to $OutZip ($([math]::Round($len/1MB, 2)) MiB)"
