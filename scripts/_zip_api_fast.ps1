param()
$ErrorActionPreference = 'Stop'
Set-Location 'c:\Projects\Fabric\Fabric-IQ-Ontology-Parts-Shortages'
Add-Type -AssemblyName System.IO.Compression.FileSystem

# Sync api/ source files into api-stage/ so hot-deploys ship the latest code.
# .python_packages/ and data/ in api-stage/ are preserved (they're populated
# by the full deploy and don't live in api/).
Write-Host 'Syncing api/ -> api-stage/ ...'
Get-ChildItem 'api' -File | Where-Object { $_.Name -notmatch '__pycache__' } |
  ForEach-Object { Copy-Item -Force $_.FullName 'api-stage/' }
Get-ChildItem 'api' -Directory |
  Where-Object { $_.Name -notin @('__pycache__', '.python_packages', 'data') } |
  ForEach-Object { Copy-Item -Recurse -Force $_.FullName 'api-stage/' }

$dst = (Resolve-Path '.').Path + '\fabriciq-api-fast.zip'
if (Test-Path $dst) { Remove-Item $dst -Force }
$zip  = [System.IO.Compression.ZipFile]::Open($dst, 'Create')
try {
  $root  = (Resolve-Path 'api-stage').Path
  $files = Get-ChildItem -Recurse -File 'api-stage' |
           Where-Object { $_.FullName -notmatch '\\__pycache__\\' -and $_.FullName -notmatch '\\data\\' }
  Write-Host "Adding $($files.Count) files from $root"
  foreach ($f in $files) {
    $rel = $f.FullName.Substring($root.Length + 1).Replace('\', '/')
    [void][System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
      $zip, $f.FullName, $rel, [System.IO.Compression.CompressionLevel]::Fastest
    )
  }
} finally {
  $zip.Dispose()
}
Get-Item $dst | Select-Object FullName, Length
