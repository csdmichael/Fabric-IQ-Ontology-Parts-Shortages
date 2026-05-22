from pathlib import Path
import zipfile

src = Path('ui-dist/staging')
dst = Path('ui-dist/ui-package.zip')
dst.parent.mkdir(parents=True, exist_ok=True)
if dst.exists():
    dst.unlink()
n = 0
with zipfile.ZipFile(dst, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
    for p in src.rglob('*'):
        if p.is_file():
            zf.write(p, arcname=p.relative_to(src).as_posix())
            n += 1
print(f"Wrote {n} files to {dst} ({dst.stat().st_size/1024/1024:.2f} MB)")
