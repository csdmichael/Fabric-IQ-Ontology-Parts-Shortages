param()
$ErrorActionPreference = 'Stop'
Set-Location 'c:\Projects\Fabric\Fabric-IQ-Ontology-Parts-Shortages'

$src    = 'dist/fabric-iq-ontology-parts-shortages/browser'
$dstDir = 'ui-dist/staging/browser'
if (Test-Path $dstDir) { Remove-Item -Recurse -Force $dstDir }
Copy-Item -Recurse $src $dstDir
# server.js + package.json + node_modules excluded
if (Test-Path 'server.js')    { Copy-Item 'server.js'    'ui-dist/staging/' -Force }
if (Test-Path 'package.json') { Copy-Item 'package.json' 'ui-dist/staging/' -Force }

Add-Type -AssemblyName System.IO.Compression.FileSystem
$dst = (Resolve-Path 'ui-dist').Path + '\fabriciq-ui-fast.zip'
if (Test-Path $dst) { Remove-Item $dst -Force }

$zip   = [System.IO.Compression.ZipFile]::Open($dst, 'Create')
try {
  $root  = (Resolve-Path 'ui-dist/staging').Path
  $files = Get-ChildItem -Recurse -File 'ui-dist/staging' |
           Where-Object { $_.FullName -notmatch '\\node_modules\\' }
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
