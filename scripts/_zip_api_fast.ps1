param()
$ErrorActionPreference = 'Stop'
Set-Location 'c:\Projects\Fabric\Fabric-IQ-Ontology-Parts-Shortages'
Add-Type -AssemblyName System.IO.Compression.FileSystem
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
