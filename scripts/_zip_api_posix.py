"""Zip api-stage/ into ui-dist/fabriciq-api.zip with POSIX paths.

Windows PowerShell System.IO.Compression silently fails partway through large
trees. Python zipfile handles 3K+ files reliably. Forward slashes via
.as_posix() so Linux unzip in Kudu places files at expected paths.

Before zipping, this script mirror-copies every top-level ``api/*.py`` file
(plus ``api/data/`` JSON seeds) into ``api-stage/`` so we can never again ship
stale Python sources. ``api-stage/`` keeps everything else it already owns
(``.python_packages/`` vendored deps, ``deployments/``, etc.) untouched.
"""
from __future__ import annotations

import filecmp
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "api"
STAGE = ROOT / "api-stage"
OUT = ROOT / "ui-dist" / "fabriciq-api.zip"


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sync_api_sources() -> None:
    """Copy api/*.py + api/data/*.json into api-stage/ so the zip is fresh."""
    if not SOURCE.is_dir():
        print(f"ERROR: api/ source dir missing: {SOURCE}", file=sys.stderr)
        sys.exit(2)
    STAGE.mkdir(parents=True, exist_ok=True)

    copied = 0
    skipped = 0
    # Top-level .py files (main.py, auth.py, users_api.py, ...).
    for src in sorted(SOURCE.glob("*.py")):
        dst = STAGE / src.name
        if dst.exists() and filecmp.cmp(src, dst, shallow=False):
            skipped += 1
            continue
        shutil.copy2(src, dst)
        copied += 1
        print(f"  sync py {src.name:<24} sha1={_sha1(dst)}")

    # JSON seed data under api/data/ (e.g. fabric-agent-prompts.json).
    src_data = SOURCE / "data"
    if src_data.is_dir():
        dst_data = STAGE / "data"
        dst_data.mkdir(parents=True, exist_ok=True)
        for src in sorted(src_data.glob("*.json")):
            dst = dst_data / src.name
            if dst.exists() and filecmp.cmp(src, dst, shallow=False):
                skipped += 1
                continue
            shutil.copy2(src, dst)
            copied += 1
            print(f"  sync data {src.name:<22} sha1={_sha1(dst)}")

    print(f"Sync api/ -> api-stage/: copied={copied} unchanged={skipped}")


_sync_api_sources()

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
