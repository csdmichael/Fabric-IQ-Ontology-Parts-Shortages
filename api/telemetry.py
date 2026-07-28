"""Agent tracing + usage telemetry to Azure Monitor / Log Analytics.

Every persistent Foundry agent invocation routed through ``POST /agents/chat``
is traced here so operators can slice **agent usage by user id** in Log
Analytics (KQL) and Power BI.

How it lands in Log Analytics
-----------------------------
When ``APPLICATIONINSIGHTS_CONNECTION_STRING`` is set (App Setting on the API
web app), :func:`init_telemetry` calls ``configure_azure_monitor`` from the
``azure-monitor-opentelemetry`` distro. That wires up:

* an OpenTelemetry **trace** exporter -> the span opened per agent call becomes
  a row in the ``AppDependencies`` table (workspace-based App Insights) /
  ``dependencies`` (classic), carrying its duration + user dimensions, and
* an OpenTelemetry **log** exporter -> the structured ``agent_usage`` log
  record becomes a row in the ``AppTraces`` table (``traces`` classic) whose
  ``Properties`` / ``customDimensions`` column holds ``userId``, ``userEmail``,
  ``tenantId``, ``tool``, ``agentName``, ``responseSource``, ``latencyMs``,
  ``accuracyScore``, ``sessionId``, ``traceId``, and more.

Both are keyed by the same ``userId`` (the Entra object id / ``oid``), so the
KQL in ``deployments/kql/agent-usage-by-user.kql`` can aggregate usage per
user and drive a Power BI report.

Design notes
------------
* Fully optional. If the connection string is unset **or** the
  ``azure-monitor-opentelemetry`` package is not installed (e.g. local dev),
  every function here is a safe no-op -- the API keeps running.
* Never raises. Telemetry must not break a chat turn.
* ``userId`` is set as the OpenTelemetry ``enduser.id`` span attribute so it is
  also discoverable via the standard end-user dimension.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

logger = logging.getLogger("fabriciq.telemetry")
logger.setLevel(logging.INFO)

# Dedicated logger for the structured usage record. Kept separate from the
# module logger so the Azure Monitor log handler surfaces a stable
# ``agent_usage`` message in AppTraces without noise from diagnostics.
_usage_logger = logging.getLogger("fabriciq.agent.usage")
_usage_logger.setLevel(logging.INFO)

_INIT_LOCK = threading.Lock()
_INITIALIZED = False
_ENABLED = False
_tracer: Any | None = None


def _connection_string() -> str:
    return str(os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "")).strip()


def init_telemetry() -> bool:
    """Configure Azure Monitor once. Returns True when telemetry is live.

    Safe to call multiple times (e.g. per worker) -- the actual configuration
    runs at most once per process. No-ops when the connection string is not
    configured or the distro is not installed.
    """
    global _INITIALIZED, _ENABLED, _tracer
    if _INITIALIZED:
        return _ENABLED
    with _INIT_LOCK:
        if _INITIALIZED:
            return _ENABLED
        _INITIALIZED = True

        conn = _connection_string()
        if not conn:
            logger.info(
                "Agent telemetry disabled: APPLICATIONINSIGHTS_CONNECTION_STRING not set."
            )
            _ENABLED = False
            return False

        try:
            from azure.monitor.opentelemetry import configure_azure_monitor
            from opentelemetry import trace

            configure_azure_monitor(
                connection_string=conn,
                # Roll every agent-usage log record up under one cloud role so
                # the Application Map + KQL filters group cleanly.
                logger_name="fabriciq.agent.usage",
            )
            _tracer = trace.get_tracer("fabriciq.agent")
            _ENABLED = True
            logger.info("Agent telemetry enabled (Azure Monitor / Log Analytics).")
        except Exception as exc:  # noqa: BLE001 -- telemetry must never break boot
            logger.warning("Agent telemetry init failed; continuing without it: %s", exc)
            _ENABLED = False
            _tracer = None
        return _ENABLED


def is_enabled() -> bool:
    return _ENABLED


def _clean_str(value: Any, *, limit: int = 512) -> str:
    text = "" if value is None else str(value)
    text = text.strip()
    return text[:limit]


def _emit_agent_span(dims: dict[str, Any], latency_ms: float) -> None:
    """Emit an AppDependencies span carrying the user id + call measures.

    The span start time is backdated by the measured latency so the dependency
    duration in Log Analytics reflects the real agent round-trip.
    """
    if _tracer is None:
        return
    try:
        end_ns = time.time_ns()
        start_ns = end_ns - int(max(0.0, float(latency_ms)) * 1_000_000)
        span = _tracer.start_span("agent.chat", start_time=start_ns)
        try:
            user_id = dims.get("userId") or ""
            if user_id:
                # OpenTelemetry semantic convention for the authenticated user.
                span.set_attribute("enduser.id", user_id)
                span.set_attribute("user.id", user_id)
            if dims.get("userEmail"):
                span.set_attribute("user.email", dims["userEmail"])
            if dims.get("tenantId"):
                span.set_attribute("user.tenantId", dims["tenantId"])
            span.set_attribute("user.isInternal", bool(dims.get("isInternal")))
            span.set_attribute("agent.tool", dims.get("tool") or "unknown")
            if dims.get("agentName"):
                span.set_attribute("agent.name", dims["agentName"])
            span.set_attribute("agent.responseSource", dims.get("responseSource") or "")
            span.set_attribute("agent.latencyMs", dims.get("latencyMs") or 0.0)
            span.set_attribute("agent.promptTokens", int(dims.get("promptTokens") or 0))
            span.set_attribute("agent.completionTokens", int(dims.get("completionTokens") or 0))
            span.set_attribute("agent.totalTokens", int(dims.get("totalTokens") or 0))
            span.set_attribute("agent.accuracyScore", dims.get("accuracyScore") or 0.0)
            span.set_attribute("agent.attempts", int(dims.get("attempts") or 0))
            span.set_attribute("agent.retried", bool(dims.get("retried")))
            span.set_attribute("agent.sessionId", dims.get("sessionId") or "")
            span.set_attribute("agent.traceId", dims.get("traceId") or "")
            if dims.get("error"):
                span.set_attribute("agent.error", dims["error"])
        finally:
            span.end(end_time=end_ns)
    except Exception as exc:  # noqa: BLE001
        logger.debug("_emit_agent_span failed: %s", exc)


def record_agent_usage(
    *,
    user_ctx: dict[str, Any] | None,
    tool: str,
    agent_name: str | None,
    response_source: str,
    session_id: str,
    trace_id: str,
    latency_ms: float,
    prompt_chars: int,
    response_chars: int,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    accuracy_score: float,
    attempts: int,
    retried: bool,
    error: str | None = None,
) -> None:
    """Emit one usage record (AppTraces) + one span (AppDependencies). Never raises.

    Both rows carry ``userId`` so the agent-usage-by-user KQL can aggregate on
    it. In AppTraces every dimension lands in the ``Properties`` /
    ``customDimensions`` column.
    """
    if not _ENABLED:
        return

    user_ctx = user_ctx or {}
    dims: dict[str, Any] = {
        "event": "agent_usage",
        "userId": _clean_str(user_ctx.get("userId"), limit=128) or "anonymous",
        "userEmail": _clean_str(user_ctx.get("email"), limit=256),
        "userName": _clean_str(user_ctx.get("name"), limit=256),
        "tenantId": _clean_str(user_ctx.get("tenantId"), limit=128),
        "isInternal": bool(user_ctx.get("isInternal")),
        "tool": _clean_str(tool, limit=64) or "unknown",
        "agentName": _clean_str(agent_name, limit=128),
        "responseSource": _clean_str(response_source, limit=32),
        "sessionId": _clean_str(session_id, limit=64),
        "traceId": _clean_str(trace_id, limit=64),
        "latencyMs": round(float(latency_ms), 1),
        "promptChars": int(prompt_chars),
        "responseChars": int(response_chars),
        "promptTokens": int(prompt_tokens),
        "completionTokens": int(completion_tokens),
        "totalTokens": int(total_tokens),
        "accuracyScore": round(float(accuracy_score), 3),
        "attempts": int(attempts),
        "retried": bool(retried),
    }
    if error:
        dims["error"] = _clean_str(error, limit=512)

    _emit_agent_span(dims, latency_ms)

    # ``extra`` keys become customDimensions/Properties on the AppTraces row.
    try:
        _usage_logger.info("agent_usage", extra=dims)
    except Exception as exc:  # noqa: BLE001
        logger.debug("record_agent_usage log emit failed: %s", exc)
