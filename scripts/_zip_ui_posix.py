"""Zip ui-dist/staging -> ui-dist/fabriciq-ui.zip with POSIX paths.

Replaces the PowerShell System.IO.Compression recipe, which proved unreliable
when archiving the full Angular node_modules tree (~24K files): the script
silently exited after ~18K entries without writing the central directory,
producing 0-byte / "End of Central Directory record could not be found" zips.

Python's zipfile module handles this volume cleanly and always emits forward
slashes in entry names (required for Linux App Service unzip to lay the SPA
out correctly).
"""

from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGE = ROOT / "ui-dist" / "staging"
OUT = ROOT / "ui-dist" / "fabriciq-ui.zip"


def main() -> int:
    if not STAGE.is_dir():
        print(f"ERROR: staging dir not found: {STAGE}", file=sys.stderr)
        return 1
    if OUT.exists():
        try:
            OUT.unlink()
        except OSError as exc:
            print(f"ERROR: could not remove existing zip ({exc}). Pick a fresh path or unlock.", file=sys.stderr)
            return 2

    files: list[Path] = []
    for dirpath, _dirs, fnames in os.walk(STAGE):
        for n in fnames:
            files.append(Path(dirpath) / n)
    total = len(files)
    print(f"Staging: {STAGE}")
    print(f"Output:  {OUT}")
    print(f"Total files: {total}")

    written = 0
    errors = 0
    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as zf:
        for f in files:
            rel = f.relative_to(STAGE).as_posix()  # forward slashes guaranteed
            try:
                zf.write(f, arcname=rel)
                written += 1
                if written % 2000 == 0:
                    print(f"  processed {written}/{total}")
            except OSError as exc:
                print(f"  ERR {rel}: {exc}")
                errors += 1

    size_mb = OUT.stat().st_size / (1024 * 1024)
    print(f"Done. wrote={written} errors={errors} size={size_mb:.2f} MB")

    # Validate by reopening
    with zipfile.ZipFile(OUT, "r") as zf:
        names = zf.namelist()
    print(f"Reopen entry count: {len(names)}")
    must_have = ["server.js", "package.json", "browser/index.html"]
    for n in must_have:
        present = n in names
        print(f"  {'OK ' if present else 'MISS'} {n}")
    if any(n not in names for n in must_have):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
