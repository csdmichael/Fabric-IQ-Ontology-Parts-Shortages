-- Fabric IQ: operational / system audit tables.
--
-- Currently contains the login audit log mirrored from the API runtime.
-- Every step of the sign-in flow (entering an email, requesting / verifying
-- an OTP, signing in with Entra ID) is recorded with a success/failure
-- outcome. Drives the Admin Operations > Login Audit dashboard (Owner only).
--
-- Storage model
-- -------------
-- * Primary store (always on): ``api/data/login-audit-log.json`` ring buffer
--   maintained by ``api/audit_store.py``.
-- * OneLake mirror (opt-in): Delta table ``audit.login_audit_log`` written by
--   ``audit_store.flush_onelake_buffer`` when these env vars are set on the
--   API app service:
--     FABRIC_AUDIT_ONELAKE_ENABLED=1
--     FABRIC_AUDIT_WORKSPACE_ID=<workspace-guid>
--     FABRIC_AUDIT_LAKEHOUSE_ID=<lakehouse-guid>
--     (optional) FABRIC_AUDIT_TABLE_NAME=audit.login_audit_log
--
-- Provisioning
-- ------------
-- Run ``python scripts/ensure_audit_table.py`` to create an empty Delta table
-- in OneLake using the canonical schema below. The script is idempotent: if
-- the table already exists it leaves it untouched. After provisioning the
-- table appears in the Data Sources > OneLake Tables page under the System
-- filter chip even before the first sign-in event is captured.

CREATE SCHEMA IF NOT EXISTS audit;

-- ---------------------------------------------------------------------------
-- audit.login_audit_log
-- One row per sign-in event. ``sessionHint`` is a stable per-(email, day, ip)
-- bucket key used by the dashboard to group repeat events for the same user
-- session without storing PII beyond what the auth flow already collected.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit.login_audit_log (
  eventId        STRING    NOT NULL,   -- uuid4 stamped at record time
  eventType      STRING    NOT NULL,   -- email_entered | otp_requested | otp_verified | entra_signin | allowlist_denied | signin_failed
  occurredAtUtc  TIMESTAMP NOT NULL,
  email          STRING    NOT NULL,   -- lower-cased; "" for pre-auth events with no email yet
  provider       STRING    NOT NULL,   -- otp | entra | unknown
  success        BOOLEAN   NOT NULL,
  message        STRING,                -- short failure reason / informational note (<=512 chars)
  clientIp       STRING,                -- first hop of x-forwarded-for, or socket peer
  userAgent      STRING,                -- truncated to 256 chars
  sessionHint    STRING                 -- "<email>|<yyyymmdd>|<ip>" bucket key
);
