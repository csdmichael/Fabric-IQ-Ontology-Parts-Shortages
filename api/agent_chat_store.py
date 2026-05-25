"""Agent chat persistence and accuracy scoring (Cosmos DB primary).

Every prompt submitted via ``POST /agents/chat`` lands here. We capture
the prompt, the response, the user, the agent tool, an API-side accuracy
score, and (later) the user's thumbs up / thumbs down + comments. The
result powers two surfaces:

* the floating chat / agent console UI (returns ``chatId`` and the
  accuracy score so the operator can give immediate feedback), and
* the **Admin Operations -> Cosmos DB Tables -> agent_chat_log** browser
  (App Owner / Admin only).

Storage model
-------------
* **Primary:** Azure Cosmos DB container ``agentchat`` (partition key
  ``/tool``). One document per chat turn. Each document is updated
  in-place when feedback arrives.
* **Fallback when Cosmos is unavailable:** an in-memory ring buffer so
  the API stays bootable in dev mode. Buffered chats are *not* persisted
  across restarts.

Accuracy score (0.0 - 1.0)
--------------------------
The score is a deterministic, fast heuristic computed in-process; it is
NOT a Foundry-LLM-judge call. Goal: give the operator an at-a-glance
"how grounded does this answer look?" signal. The breakdown is exposed
back to the UI so the chip is explainable. Components:

* ``hasContent``      Response is non-empty and longer than 80 chars.
* ``citesTables``     Mentions at least one OneLake/Cosmos table name.
* ``noFabrication``   Does not contain weasel phrases ("I think",
                      "in my experience", "generally speaking", ...).
* ``inDomain``        Mentions at least one supply-chain / parts term.
* ``properFormat``    For fabric-data-agent only: appended fenced
                      ```sql block. For others: contains markdown
                      structure (heading / bullet / table row).
* ``sourceLive``      ``responseSource == "api"`` (Foundry actually
                      replied; fallbacks / errors are penalised).

Each component contributes equally; the final score is rounded to two
decimals. ``noDataDisclaimer`` short-circuits to 1.0 because verbatim
returning "I don't have enough data in OneLake" is the desired safe
behaviour.
"""

from __future__ import annotations

import logging
import re
import threading
import uuid
from collections import deque
from datetime import UTC, datetime
from typing import Any, Iterable

import cosmos_tables

logger = logging.getLogger("fabriciq.agent_chat")
logger.setLevel(logging.INFO)


TABLE_NAME = "agent_chat_log"

VALID_TOOLS: tuple[str, ...] = (
    "fabric-data-agent",
    "foundry-orchestrator",
    "chat-assistant",
)

_MEMORY_BUFFER_MAX = 2000
_MEMORY_BUFFER: deque[dict[str, Any]] = deque(maxlen=_MEMORY_BUFFER_MAX)
_MEMORY_BY_ID: dict[str, dict[str, Any]] = {}
_MEMORY_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Accuracy scoring
# ---------------------------------------------------------------------------

_TABLE_NAME_PATTERN = re.compile(
    r"\b("
    r"ecc\.\w+|mdm\.\w+|eng\.\w+|quality\.\w+|scm\.\w+|"
    r"mlout\.\w+|mlcfg\.\w+|audit\.\w+|"
    r"pred_\w+|ml_\w+|"
    r"zspm_shortages|zmmforecast|zsupp_code_mstr|zt_iplm_\w+|"
    r"rpt_purchase_orders|rpt_nci_legacy|zpp_lpr_\w+|"
    r"supplier|marc|ekko|mbew|mdkp|mdtb|resb|vbap"
    r")\b",
    re.IGNORECASE,
)

_DOMAIN_TERM_PATTERN = re.compile(
    r"\b("
    r"shortage|supplier|part|material|plant|forecast|risk|"
    r"path\s*[abcd]|expedite|buffer|pull-?in|re-?sequence|ppo|"
    r"clearing|mitigation|po\b|purchase\s*order|on-?hand|"
    r"week|severity|confidence|impact|recommend|inventory|demand"
    r")\b",
    re.IGNORECASE,
)

_WEASEL_PHRASES: tuple[str, ...] = (
    "i think",
    "i believe",
    "in my experience",
    "generally speaking",
    "as an ai",
    "i'm not sure but",
    "probably",
    "it seems likely",
    "my guess",
    "i would estimate",
)

_NO_DATA_DISCLAIMER = "i don't have enough data in onelake"
_SQL_FENCE_PATTERN = re.compile(r"```sql\b", re.IGNORECASE)
_MARKDOWN_STRUCTURE_PATTERN = re.compile(r"(^|\n)\s*(#{1,6}\s|[-*]\s|\d+\.\s|\|)", re.MULTILINE)


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def score_response(
    *,
    tool: str,
    prompt: str,
    response: str,
    response_source: str,
) -> dict[str, Any]:
    """Compute a 0.0-1.0 accuracy score with a per-component breakdown.

    Returns ``{"score": float, "breakdown": {component: bool|float, ...},
    "rationale": str}``. Never raises.
    """
    text = (response or "").strip()
    lower = text.lower()
    tool_norm = (tool or "chat-assistant").strip().lower()

    # Verbatim "no data" disclaimer is the *correct* answer when grounding
    # is impossible. Reward it explicitly so operators don't down-vote it.
    if lower.startswith(_NO_DATA_DISCLAIMER):
        return {
            "score": 1.0,
            "breakdown": {
                "hasContent": True,
                "citesTables": False,
                "noFabrication": True,
                "inDomain": True,
                "properFormat": True,
                "sourceLive": response_source == "api",
                "noDataDisclaimer": True,
            },
            "rationale": "Returned the canonical 'no data in OneLake' disclaimer (grounded refusal).",
        }

    has_content = len(text) >= 80
    cites_tables = bool(_TABLE_NAME_PATTERN.search(text))
    no_fabrication = not any(phrase in lower for phrase in _WEASEL_PHRASES)
    in_domain = bool(_DOMAIN_TERM_PATTERN.search(text))

    if tool_norm == "fabric-data-agent":
        proper_format = bool(_SQL_FENCE_PATTERN.search(text))
    else:
        proper_format = bool(_MARKDOWN_STRUCTURE_PATTERN.search(text))

    source_live = response_source == "api"

    components: dict[str, bool] = {
        "hasContent": has_content,
        "citesTables": cites_tables,
        "noFabrication": no_fabrication,
        "inDomain": in_domain,
        "properFormat": proper_format,
        "sourceLive": source_live,
        "noDataDisclaimer": False,
    }

    # Six equally-weighted components (noDataDisclaimer excluded — it's a
    # short-circuit case handled above).
    weighted = sum(1 for k, v in components.items() if k != "noDataDisclaimer" and v)
    score = round(weighted / 6.0, 2)

    rationale_parts: list[str] = []
    if not source_live:
        rationale_parts.append("Foundry call did not return a live response.")
    if not cites_tables:
        rationale_parts.append("No OneLake/Cosmos table names cited.")
    if not no_fabrication:
        rationale_parts.append("Detected hedging phrases that suggest fabrication.")
    if not in_domain:
        rationale_parts.append("Response lacks supply-chain domain vocabulary.")
    if not proper_format:
        if tool_norm == "fabric-data-agent":
            rationale_parts.append("Missing trailing ```sql``` traceability block.")
        else:
            rationale_parts.append("No markdown structure (headings / bullets / table).")
    if not has_content:
        rationale_parts.append("Response is unusually short (< 80 chars).")

    if not rationale_parts:
        rationale = "Cites tables, in-domain, well-formatted, live from Foundry."
    else:
        rationale = " ".join(rationale_parts)

    return {"score": score, "breakdown": components, "rationale": rationale}


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _cosmos_doc(row: dict[str, Any]) -> dict[str, Any]:
    """Render a chat row into a Cosmos document.

    Stamps ``id``, ``table`` discriminator, and forces the partition-key
    field ``tool`` to one of the three recognised values (unknown tools
    collapse to ``chat-assistant``).
    """
    doc = dict(row)
    doc["id"] = row.get("chatId") or uuid.uuid4().hex
    doc["table"] = TABLE_NAME
    tool = str(row.get("tool", "")).strip().lower() or "chat-assistant"
    if tool not in VALID_TOOLS:
        tool = "chat-assistant"
    doc["tool"] = tool
    return doc


def _normalize_tool(tool: str | None) -> str:
    candidate = (tool or "").strip().lower() or "chat-assistant"
    if candidate not in VALID_TOOLS:
        candidate = "chat-assistant"
    return candidate


def record_chat(
    *,
    prompt: str,
    response: str,
    tool: str | None,
    session_id: str,
    trace_id: str,
    response_source: str,
    submitted_by: str,
    accuracy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist a single chat turn. Never raises.

    Returns the row that was written (or buffered) so the caller can
    include ``chatId`` / ``accuracyScore`` in the API response.
    """
    chat_id = uuid.uuid4().hex
    tool_norm = _normalize_tool(tool)
    accuracy = accuracy or score_response(
        tool=tool_norm,
        prompt=prompt,
        response=response,
        response_source=response_source,
    )
    row = {
        "chatId": chat_id,
        "tool": tool_norm,
        "sessionId": session_id or "",
        "traceId": trace_id or "",
        "prompt": (prompt or "")[:8000],
        "response": (response or "")[:32000],
        "responseSource": (response_source or "unknown").strip().lower(),
        "accuracyScore": float(accuracy.get("score") or 0.0),
        "accuracyBreakdown": accuracy.get("breakdown") or {},
        "accuracyRationale": accuracy.get("rationale") or "",
        "submittedBy": (submitted_by or "anonymous").strip().lower() or "anonymous",
        "submittedAtUtc": _utc_now_iso(),
        "feedbackRating": "",
        "feedbackComments": "",
        "feedbackBy": "",
        "feedbackAtUtc": "",
    }

    container = cosmos_tables.get_container(cosmos_tables.CONTAINER_AGENTCHAT)
    if container is None:
        with _MEMORY_LOCK:
            _MEMORY_BUFFER.appendleft(row)
            _MEMORY_BY_ID[chat_id] = row
        return row
    try:
        container.upsert_item(body=_cosmos_doc(row))
    except Exception as exc:  # pragma: no cover - chat must never break
        logger.warning("Cosmos agentchat write failed (chatId=%s): %s", chat_id, exc)
        with _MEMORY_LOCK:
            _MEMORY_BUFFER.appendleft(row)
            _MEMORY_BY_ID[chat_id] = row
    return row


def attach_feedback(
    *,
    chat_id: str,
    tool: str | None,
    rating: str,
    comments: str,
    submitted_by: str,
) -> dict[str, Any] | None:
    """Attach thumbs up / down + comments to an existing chat row.

    Returns the patched row, or ``None`` when the chat could not be found
    (cold-start memory buffer, container offline, etc.).
    """
    rating_norm = rating.strip().lower()
    if rating_norm not in {"up", "down"}:
        raise ValueError("rating must be 'up' or 'down'")
    tool_norm = _normalize_tool(tool)
    by = (submitted_by or "anonymous").strip().lower() or "anonymous"
    comments_clean = (comments or "")[:2000]
    now = _utc_now_iso()

    container = cosmos_tables.get_container(cosmos_tables.CONTAINER_AGENTCHAT)
    if container is not None:
        # Try the supplied partition first; fall back to a cross-partition
        # lookup so a UI mis-classification still finds the doc.
        item = _read_doc(container, chat_id, tool_norm)
        if item is None:
            item = _find_doc_any_partition(container, chat_id)
        if item is not None:
            item["feedbackRating"] = rating_norm
            item["feedbackComments"] = comments_clean
            item["feedbackBy"] = by
            item["feedbackAtUtc"] = now
            try:
                container.upsert_item(body=item)
                return _strip_meta(item)
            except Exception as exc:  # pragma: no cover
                logger.warning("Cosmos agentchat feedback upsert failed (chatId=%s): %s", chat_id, exc)

    # Memory fallback
    with _MEMORY_LOCK:
        row = _MEMORY_BY_ID.get(chat_id)
        if row is None:
            return None
        row["feedbackRating"] = rating_norm
        row["feedbackComments"] = comments_clean
        row["feedbackBy"] = by
        row["feedbackAtUtc"] = now
        return dict(row)


def list_chats(
    *,
    tool: str | None = None,
    rating: str | None = None,
    submitted_by: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Return recent chat rows (newest first), with optional filters.

    Used by the Admin Operations -> Cosmos DB Tables -> agent_chat_log
    panel and by ``GET /agents/feedback`` (filters down to rated rows).
    """
    safe_limit = max(1, min(1000, int(limit or 200)))

    container = cosmos_tables.get_container(cosmos_tables.CONTAINER_AGENTCHAT)
    if container is None:
        with _MEMORY_LOCK:
            rows = list(_MEMORY_BUFFER)
    else:
        try:
            rows = list(
                container.query_items(
                    query="SELECT * FROM c ORDER BY c.submittedAtUtc DESC",
                    enable_cross_partition_query=True,
                )
            )
            rows = [_strip_meta(r) for r in rows]
        except Exception as exc:  # pragma: no cover
            logger.warning("Cosmos agentchat read failed: %s", exc)
            with _MEMORY_LOCK:
                rows = list(_MEMORY_BUFFER)

    def _ok(row: dict[str, Any]) -> bool:
        if tool and str(row.get("tool", "")).strip().lower() != tool.strip().lower():
            return False
        if rating and str(row.get("feedbackRating", "")).strip().lower() != rating.strip().lower():
            return False
        if submitted_by and str(row.get("submittedBy", "")).strip().lower() != submitted_by.strip().lower():
            return False
        return True

    return [r for r in rows if _ok(r)][:safe_limit]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _read_doc(container: Any, chat_id: str, tool: str) -> dict[str, Any] | None:
    try:
        return container.read_item(item=chat_id, partition_key=tool)
    except Exception:
        return None


def _find_doc_any_partition(container: Any, chat_id: str) -> dict[str, Any] | None:
    try:
        rows = list(
            container.query_items(
                query="SELECT TOP 1 * FROM c WHERE c.id = @id OR c.chatId = @id",
                parameters=[{"name": "@id", "value": chat_id}],
                enable_cross_partition_query=True,
            )
        )
    except Exception:
        return None
    return rows[0] if rows else None


def _strip_meta(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if not k.startswith("_")}


__all__ = [
    "TABLE_NAME",
    "VALID_TOOLS",
    "score_response",
    "record_chat",
    "attach_feedback",
    "list_chats",
]
