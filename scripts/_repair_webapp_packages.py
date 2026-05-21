"""One-off helper: install missing Python packages directly into a running
Linux App Service via Kudu's VFS / zip endpoints.

Workflow 04 keeps timing out on Oryx build inside SCM, leaving wwwroot in a
partial-install state (pyodbc + azure-communication-email + python-dotenv are
missing). This script bypasses the workflow:

  1. `pip download` Linux manylinux wheels for missing deps to a temp dir
     (Python on Windows can target linux/python-3.12 via --platform flags).
  2. Unpack every wheel into a flat staging dir (wheels are just zips; the
     `<pkg>/` and `<pkg>-<ver>.dist-info/` entries land at the top).
  3. Repack staging dir into a zip whose root entries match the existing
     flat layout already in /home/site/wwwroot (no nested folder prefix).
  4. POST the zip to `/api/zip/site/wwwroot/` so Kudu extracts it onto the
     running app's wwwroot.
  5. Restart the webapp so gunicorn picks up the new modules.

USAGE:
    python scripts/_repair_webapp_packages.py
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path


SCM_HOST = "fabriciq-shortages-api-b3.scm.azurewebsites.net"
WEBAPP = "fabriciq-shortages-api-b3"
RESOURCE_GROUP = "ai-myaacoub"

# Packages confirmed missing from wwwroot (May-19 partial install + failed
# Oryx replays dropped these).
MISSING_PACKAGES = [
    "pyodbc==5.2.0",
    "azure-communication-email==1.0.0",
    "python-dotenv",
]


def get_token() -> str:
    out = subprocess.check_output(
        "az account get-access-token --resource https://management.azure.com "
        "--query accessToken -o tsv",
        shell=True,
        text=True,
    )
    return out.strip()


def pip_download(target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "download",
        "--only-binary=:all:",
        "--platform",
        "manylinux2014_x86_64",
        "--platform",
        "manylinux_2_17_x86_64",
        "--platform",
        "manylinux_2_28_x86_64",
        "--python-version",
        "3.12",
        "--implementation",
        "cp",
        "-d",
        str(target_dir),
        *MISSING_PACKAGES,
    ]
    print("$ " + " ".join(cmd))
    subprocess.check_call(cmd)


def unpack_wheels(wheels_dir: Path, staging: Path) -> None:
    staging.mkdir(parents=True, exist_ok=True)
    wheels = sorted(wheels_dir.glob("*.whl"))
    print(f"Found {len(wheels)} wheels:")
    for wheel in wheels:
        print(f"  - {wheel.name}")
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as zf:
            zf.extractall(staging)


def make_payload_zip(staging: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for entry in sorted(staging.rglob("*")):
            if entry.is_dir():
                continue
            arcname = entry.relative_to(staging).as_posix()
            zf.write(entry, arcname)
    return buf.getvalue()


def post_zip(token: str, payload: bytes) -> None:
    # Kudu's /api/zip extracts the uploaded zip into the given path under the
    # site root; merges with existing contents (no wipe).
    req = urllib.request.Request(
        f"https://{SCM_HOST}/api/zip/site/wwwroot/",
        data=payload,
        method="PUT",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/zip",
        },
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        print(f"POST /api/zip -> HTTP {resp.status} ({len(payload)} bytes)")


def restart_webapp() -> None:
    cmd = f"az webapp restart -n {WEBAPP} -g {RESOURCE_GROUP}"
    print(f"$ {cmd}")
    subprocess.check_call(cmd, shell=True)


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="repair_webapp_"))
    print(f"Working dir: {work}")
    wheels_dir = work / "wheels"
    staging = work / "stage"
    try:
        pip_download(wheels_dir)
        unpack_wheels(wheels_dir, staging)
        payload = make_payload_zip(staging)
        print(f"Payload zip: {len(payload)} bytes")
        token = get_token()
        post_zip(token, payload)
        restart_webapp()
        print("\nDone. Probe /health and /docs in ~60-180s.")
        return 0
    finally:
        # leave the work dir on failure for inspection; on success cleanup
        if "--keep" not in sys.argv:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())


if __name__ == "__main__":
    sys.exit(main())
