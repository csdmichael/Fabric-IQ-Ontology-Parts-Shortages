$ErrorActionPreference = "Stop"
$token = az account get-access-token --resource https://management.azure.com --query accessToken -o tsv
$base = "https://fabriciq-shortages-ui-b3.scm.azurewebsites.net/api/vfs/site/wwwroot"

# Wipe wwwroot of every stale artifact from a previous deploy layout, leaving
# only the empty node_modules directory (Kudu's Express Node Deploy expects
# that as a sibling of node_modules.tar.gz). The next deploy will lay down
# browser/, package.json, server.js, etc. cleanly.

Write-Host "=== Listing wwwroot ==="
$listing = & curl.exe -sS --max-time 60 -H "Authorization: Bearer $token" "$base/" | ConvertFrom-Json
$dirs = @($listing | Where-Object { $_.mime -eq "inode/directory" } | Select-Object -ExpandProperty name)
$files = @($listing | Where-Object { $_.mime -ne "inode/directory" } | Select-Object -ExpandProperty name)
Write-Host "Found $($dirs.Count) dirs and $($files.Count) files"

# 1. Delete every root-level file (Kudu's clean=true does this on deploy too,
#    but doing it pre-flight keeps the wwwroot tidy and avoids races).
foreach ($f in $files) {
    $code = & curl.exe -sS -o NUL -w "%{http_code}" -X DELETE -H "Authorization: Bearer $token" -H "If-Match: *" "$base/$f"
    Write-Host "DELETE file $f -> $code"
}

# 2. Delete every directory except an empty node_modules placeholder.
foreach ($d in $dirs) {
    if ($d -eq "node_modules") {
        Write-Host "Emptying node_modules/ ..."
        $sub = & curl.exe -sS --max-time 60 -H "Authorization: Bearer $token" "$base/node_modules/" | ConvertFrom-Json
        foreach ($e in $sub) {
            if ($e.mime -eq "inode/directory") {
                $c = & curl.exe -sS -o NUL -w "%{http_code}" -X DELETE -H "Authorization: Bearer $token" -H "If-Match: *" "$base/node_modules/$($e.name)/?recursive=true"
                Write-Host "  DELETE node_modules/$($e.name)/ -> $c"
            } else {
                $c = & curl.exe -sS -o NUL -w "%{http_code}" -X DELETE -H "Authorization: Bearer $token" -H "If-Match: *" "$base/node_modules/$($e.name)"
                Write-Host "  DELETE node_modules/$($e.name) -> $c"
            }
        }
        continue
    }
    $code = & curl.exe -sS -o NUL -w "%{http_code}" -X DELETE -H "Authorization: Bearer $token" -H "If-Match: *" "$base/$d/?recursive=true"
    Write-Host "DELETE dir  $d/ -> $code"
}

Write-Host "=== After cleanup ==="
$after = & curl.exe -sS --max-time 60 -H "Authorization: Bearer $token" "$base/" | ConvertFrom-Json
$after | Select-Object name, mtime, size, mime | Sort-Object name | Format-Table -AutoSize
