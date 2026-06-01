"""Fast zip builder: walks a staging dir and emits a deterministic, POSIX-path
zip suitable for Linux App Service zipdeploy. Drop-in replacement for the slow
PowerShell ForEach-Object pipeline.
"""
from __future__ import annotations

import os
import sys
import time
import zipfile


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: _fast_zip.py <staging-dir> <out-zip>", file=sys.stderr)
        return 2

    stage = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])

    if not os.path.isdir(stage):
        print(f"staging not found: {stage}", file=sys.stderr)
        return 1

    if os.path.exists(out):
        os.remove(out)

    t0 = time.monotonic()
    count = 0
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for root, _, files in os.walk(stage):
            for name in files:
                full = os.path.join(root, name)
                rel = os.path.relpath(full, stage).replace("\\", "/")
                zf.write(full, rel)
                count += 1
                if count % 5000 == 0:
                    elapsed = time.monotonic() - t0
                    print(f"  {count} files, {elapsed:.1f}s", flush=True)
    elapsed = time.monotonic() - t0
    size_mb = os.path.getsize(out) / (1024 * 1024)
    print(f"Done. Entries: {count}  Elapsed: {elapsed:.1f}s  Size: {size_mb:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
