"""Split api-stage into multiple smaller zips for chunked deployment.

The UI clean=true deploy wiped most files inside .python_packages/lib/site-packages/*
(only directories remain). Full re-deploy is needed but Kudu zipdeploy caps
at ~100 MB and OneDeploy times out around 120 MB on this connection. Solution:
split into chunks under 60 MB and deploy each with clean=false.

Chunk strategy: walk site-packages top-level dirs sorted by size desc,
greedily pack each into the smallest available bin (first-fit-decreasing).
A final chunk holds everything outside site-packages (root .py files,
api/, fabric/, config/, data/, deployments/, .python_packages/bin,
.python_packages root metadata).
"""
from __future__ import annotations

import sys
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGE = ROOT / "api-stage"
OUT_DIR = ROOT / "ui-dist"
SP = STAGE / ".python_packages" / "lib" / "site-packages"

CHUNK_LIMIT_MB = 55  # raw bytes; compression usually shrinks ~25-40%

if not SP.is_dir():
    print(f"ERROR: site-packages missing: {SP}", file=sys.stderr)
    sys.exit(2)


def dir_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def list_files(p: Path):
    return [f for f in p.rglob("*") if f.is_file()]


# Top-level entries in site-packages (dirs + files)
top_entries = list(SP.iterdir())
# Compute size per entry
entries = []
for e in top_entries:
    if e.is_dir():
        sz = dir_size(e)
    else:
        sz = e.stat().st_size
    entries.append((e, sz))
entries.sort(key=lambda x: x[1], reverse=True)

limit = CHUNK_LIMIT_MB * 1024 * 1024
bins: list[tuple[int, list[Path]]] = []  # (current size, [entries])


def pack(entry: Path, size: int):
    # Greedy: place in first bin that fits
    for i, (sz, items) in enumerate(bins):
        if sz + size <= limit:
            items.append(entry)
            bins[i] = (sz + size, items)
            return
    bins.append((size, [entry]))


# Special handling for oversized single entries (pyarrow=123MB, deltalake=105MB).
# Split them by their immediate subdirectories.
for entry, size in entries:
    if size <= limit:
        pack(entry, size)
    else:
        print(f"NOTE: {entry.name} is {size/1024/1024:.1f} MB, splitting into subdirs")
        # Each subdir/file inside gets packed; we record the parent dir-name
        # so the relative path in the zip is preserved.
        for sub in entry.iterdir():
            if sub.is_dir():
                sub_size = dir_size(sub)
            else:
                sub_size = sub.stat().st_size
            if sub_size > limit and sub.is_dir():
                # Recurse one more level if still too big
                for sub2 in sub.iterdir():
                    s2 = dir_size(sub2) if sub2.is_dir() else sub2.stat().st_size
                    pack(sub2, s2)
            else:
                pack(sub, sub_size)

# Final chunk: everything in api-stage NOT under site-packages
non_sp_files = []
for f in STAGE.rglob("*"):
    if f.is_file():
        try:
            f.relative_to(SP)
            continue  # inside site-packages
        except ValueError:
            non_sp_files.append(f)

non_sp_size = sum(f.stat().st_size for f in non_sp_files)
print(f"Non-site-packages: {len(non_sp_files)} files, {non_sp_size/1024/1024:.1f} MB")

# Now write zips
OUT_DIR.mkdir(parents=True, exist_ok=True)
written_zips = []


def write_zip(out_path: Path, file_paths: list[Path]):
    if out_path.exists():
        out_path.unlink()
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zf:
        for f in file_paths:
            rel = f.relative_to(STAGE).as_posix()
            zf.write(f, rel)
    size_mb = out_path.stat().st_size / 1024 / 1024
    print(f"  {out_path.name}: {len(file_paths)} files, {size_mb:.1f} MB")
    written_zips.append((out_path, size_mb))


# Chunks for site-packages
for i, (sz, items) in enumerate(bins, 1):
    files: list[Path] = []
    for e in items:
        if e.is_dir():
            files.extend(list_files(e))
        else:
            files.append(e)
    out = OUT_DIR / f"fabriciq-api-chunk{i:02d}.zip"
    write_zip(out, files)

# Final chunk for source + non-site-packages bits
out = OUT_DIR / "fabriciq-api-chunk00.zip"
write_zip(out, non_sp_files)

print("\nSummary:")
total = sum(s for _, s in written_zips)
for p, s in written_zips:
    print(f"  {p.name}  {s:.1f} MB")
print(f"  TOTAL: {total:.1f} MB across {len(written_zips)} zips")
