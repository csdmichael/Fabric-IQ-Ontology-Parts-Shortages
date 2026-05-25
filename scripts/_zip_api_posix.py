"""Zip api-stage/ into ui-dist/fabriciq-api.zip with POSIX paths.

Windows PowerShell System.IO.Compression silently fails partway through large
trees. Python zipfile handles 3K+ files reliably. Forward slashes via
.as_posix() so Linux unzip in Kudu places files at expected paths.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGE = ROOT / "api-stage"
OUT = ROOT / "ui-dist" / "fabriciq-api.zip"

if not STAGE.is_dir():
    print(f"ERROR: stage dir missing: {STAGE}", file=sys.stderr)
    sys.exit(2)

OUT.parent.mkdir(parents=True, exist_ok=True)
if OUT.exists():
    OUT.unlink()

print(f"Stage:  {STAGE}")
print(f"Output: {OUT}")

files = [p for p in STAGE.rglob("*") if p.is_file()]
total = len(files)
print(f"Total files: {total}")

written = 0
errors = 0
with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as zf:
    for i, f in enumerate(files, 1):
        rel = f.relative_to(STAGE).as_posix()  # forward slashes for Linux
        try:
            zf.write(f, rel)
            written += 1
        except Exception as e:
            errors += 1
            print(f"  ERR {rel}: {e}", file=sys.stderr)
        if i % 500 == 0:
            print(f"  processed {i}/{total}")

size_mb = OUT.stat().st_size / (1024 * 1024)
print(f"Done. wrote={written} errors={errors} size={size_mb:.2f} MB")

# Validate by reopening
must_have = ("main.py", "requirements.txt", "startup.sh", ".python_packages/lib/site-packages/fastapi/__init__.py")
with zipfile.ZipFile(OUT, "r") as zf:
    names = set(zf.namelist())
    print(f"Reopen entry count: {len(names)}")
    bad = False
    for needle in must_have:
        ok = needle in names
        print(f"  {'OK ' if ok else 'MISS'} {needle}")
        if not ok:
            bad = True
    if bad:
        sys.exit(3)
print("Zip valid.")
