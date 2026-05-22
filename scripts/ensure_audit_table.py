"""Provision the OneLake Delta table backing the login audit log.

Creates an empty ``audit.login_audit_log`` table at
``abfss://<workspace_id>@onelake.dfs.fabric.microsoft.com/<lakehouse_id>/Tables/audit.login_audit_log``.

The script is **idempotent**: if the table already exists it leaves it
untouched. On a fresh workspace this is what makes the table appear in the
Data Sources -> OneLake Tables admin page (under the "System" filter chip)
even before the first sign-in event is captured by ``api/audit_store.py``.

Required environment variables
-------------------------------
- ``FABRIC_AUDIT_WORKSPACE_ID``: workspace GUID where the lakehouse lives.
- ``FABRIC_AUDIT_LAKEHOUSE_ID``: lakehouse GUID (or lakehouse name).
- (optional) ``FABRIC_AUDIT_TABLE_NAME``: defaults to ``audit.login_audit_log``.

Authentication uses ``DefaultAzureCredential`` (Azure CLI login works for
local runs; managed identity works inside the App Service / GitHub runner).

Usage
-----
    $env:FABRIC_AUDIT_WORKSPACE_ID = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
    $env:FABRIC_AUDIT_LAKEHOUSE_ID = "<lakehouse-guid>"
    python scripts/ensure_audit_table.py
"""

from __future__ import annotations

import os
import sys


def _fail(msg: str) -> None:
    print(f"[ensure_audit_table] ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def main() -> None:
    workspace_id = os.getenv("FABRIC_AUDIT_WORKSPACE_ID", "").strip()
    lakehouse_id = os.getenv("FABRIC_AUDIT_LAKEHOUSE_ID", "").strip()
    table_name = os.getenv("FABRIC_AUDIT_TABLE_NAME", "audit.login_audit_log").strip()

    if not workspace_id or not lakehouse_id:
        _fail(
            "FABRIC_AUDIT_WORKSPACE_ID and FABRIC_AUDIT_LAKEHOUSE_ID must both be set."
        )

    try:
        from azure.identity import DefaultAzureCredential
        from deltalake import DeltaTable, write_deltalake
        import pyarrow as pa
    except ImportError as exc:
        _fail(
            f"Required packages missing ({exc}). Install with: pip install deltalake pyarrow azure-identity"
        )

    cred = DefaultAzureCredential()
    token = cred.get_token("https://storage.azure.com/.default").token
    uri = (
        f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/"
        f"{lakehouse_id}/Tables/{table_name}"
    )
    storage_options = {
        "bearer_token": token,
        "use_fabric_endpoint": "true",
    }

    # Canonical schema — keep in sync with the @dataclass AuditEvent in
    # api/audit_store.py and the DDL in fabric/sql/create_audit_tables.sql.
    schema = pa.schema(
        [
            ("eventId", pa.string()),
            ("eventType", pa.string()),
            ("occurredAtUtc", pa.string()),
            ("email", pa.string()),
            ("provider", pa.string()),
            ("success", pa.bool_()),
            ("message", pa.string()),
            ("clientIp", pa.string()),
            ("userAgent", pa.string()),
            ("sessionHint", pa.string()),
        ]
    )

    try:
        existing = DeltaTable(uri, storage_options=storage_options)
        print(
            f"[ensure_audit_table] OK: table {table_name} already exists "
            f"(version={existing.version()})."
        )
        return
    except Exception:
        # Table does not exist yet — fall through and create an empty one.
        pass

    empty_table = pa.Table.from_pylist([], schema=schema)
    write_deltalake(
        uri,
        empty_table,
        mode="append",
        storage_options=storage_options,
    )
    print(
        f"[ensure_audit_table] CREATED: empty Delta table {table_name} at {uri}"
    )


if __name__ == "__main__":
    main()
