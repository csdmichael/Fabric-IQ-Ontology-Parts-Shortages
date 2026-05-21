#!/usr/bin/env bash
# Azure App Service Linux Python container startup script.
#
# The App Service Python 3.12 image does not include the Microsoft ODBC Driver
# for SQL Server. We need it so pyodbc can talk to the Fabric Lakehouse SQL
# endpoint. We install it on every cold start; the apt layer is cached for the
# lifetime of the container, so subsequent worker restarts are no-ops.
#
# After the driver is present we exec gunicorn so PID 1 belongs to the web
# worker (matches the previous "startup file" behaviour).
set -euo pipefail

log() { printf '[startup] %s\n' "$*"; }

DRIVER_NAME="ODBC Driver 18 for SQL Server"

install_msodbc() {
  log "Installing Microsoft ODBC Driver 18 for SQL Server (one-time per container)..."

  # Microsoft repo metadata + signing key. Re-running is safe.
  if [ ! -f /etc/apt/sources.list.d/mssql-release.list ]; then
    apt-get update -y
    apt-get install -y --no-install-recommends curl gnupg2 ca-certificates apt-transport-https
    curl -fsSL https://packages.microsoft.com/keys/microsoft.asc \
      | gpg --dearmor -o /usr/share/keychain/microsoft-archive-keyring.gpg 2>/dev/null \
      || curl -fsSL https://packages.microsoft.com/keys/microsoft.asc \
        | gpg --dearmor > /usr/share/keyrings/microsoft-archive-keyring.gpg
    # Detect distro codename (App Service Python image is Debian-based).
    if [ -r /etc/os-release ]; then
      # shellcheck disable=SC1091
      . /etc/os-release
      DIST_ID="${ID:-debian}"
      DIST_VER="${VERSION_ID:-12}"
    else
      DIST_ID="debian"
      DIST_VER="12"
    fi
    log "Detected distro: ${DIST_ID} ${DIST_VER}"
    curl -fsSL "https://packages.microsoft.com/config/${DIST_ID}/${DIST_VER}/prod.list" \
      -o /etc/apt/sources.list.d/mssql-release.list
  fi

  ACCEPT_EULA=Y apt-get update -y
  ACCEPT_EULA=Y apt-get install -y --no-install-recommends \
    msodbcsql18 \
    unixodbc \
    unixodbc-dev
  log "ODBC driver install complete."
}

# Best-effort: skip install if pyodbc already sees the driver (warm container).
if python -c "import pyodbc, sys; sys.exit(0 if any('${DRIVER_NAME}' in d for d in pyodbc.drivers()) else 1)" 2>/dev/null; then
  log "${DRIVER_NAME} already present; skipping install."
else
  if [ "$(id -u)" -eq 0 ]; then
    install_msodbc || log "WARN: ODBC driver install failed; OneLake calls will return 503 until fixed."
  else
    log "Not running as root; cannot apt-install msodbcsql18. Container will report 503 for /onelake/* until rebuilt with the driver."
  fi
fi

log "Launching gunicorn (uvicorn worker)..."
exec gunicorn --bind=0.0.0.0:8000 --timeout 600 -k uvicorn.workers.UvicornWorker main:app
