"""Minimal Bot Framework aiohttp app for Foundry/VNet bot.

Routes:
  GET  /          -> health text (sanity check from a browser)
  GET  /healthz   -> JSON config snapshot (no secrets)
  POST /api/messages -> Bot Framework channel endpoint

Behaviour:
  * Validates Bot Framework JWT via SingleTenant CloudAdapter.
  * Forwards `message` activity text to APIM_CHAT_URL and posts the reply back.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Optional

import aiohttp
from aiohttp import web
from botbuilder.core import ActivityHandler, MessageFactory, TurnContext
from botbuilder.integration.aiohttp import (
    CloudAdapter,
    ConfigurationBotFrameworkAuthentication,
)
from botbuilder.schema import Activity

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("foundry-bot")

APIM_CHAT_URL = os.environ.get("APIM_CHAT_URL", "").strip()
APIM_KEY = os.environ.get("APIM_SUBSCRIPTION_KEY", "").strip()
REQUEST_TIMEOUT = float(os.environ.get("APIM_TIMEOUT_S", "60"))


class _Config:
    """Plain object whose attribute names match ConfigurationBotFrameworkAuthentication."""

    def __init__(self) -> None:
        self.APP_ID = os.environ.get("MicrosoftAppId", "")
        self.APP_PASSWORD = os.environ.get("MicrosoftAppPassword", "")
        self.APP_TYPE = os.environ.get("MicrosoftAppType", "MultiTenant")
        self.APP_TENANTID = os.environ.get("MicrosoftAppTenantId", "")


_config = _Config()
_auth = ConfigurationBotFrameworkAuthentication(_config)
_adapter = CloudAdapter(_auth)


async def _on_error(context: TurnContext, error: Exception) -> None:
    log.exception("Unhandled bot error: %s", error)
    try:
        await context.send_activity("Sorry, something went wrong handling that message.")
    except Exception:  # pragma: no cover - best-effort
        pass


_adapter.on_turn_error = _on_error


def _extract_reply(data: object) -> Optional[str]:
    """Best-effort extraction from common chat API response shapes."""

    if isinstance(data, str):
        return data
    if not isinstance(data, dict):
        return None
    for key in ("reply", "answer", "content", "message", "output", "text"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val
        if isinstance(val, dict):
            nested = _extract_reply(val)
            if nested:
                return nested
    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            msg = first.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                return msg["content"]
            if isinstance(first.get("text"), str):
                return first["text"]
    return None


async def _forward_to_apim(text: str) -> str:
    if not APIM_CHAT_URL:
        return "Bot is not configured: APIM_CHAT_URL missing."
    payload = {"messages": [{"role": "user", "content": text}]}
    headers = {"Content-Type": "application/json"}
    if APIM_KEY:
        headers["Ocp-Apim-Subscription-Key"] = APIM_KEY
    timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as sess:
            async with sess.post(APIM_CHAT_URL, json=payload, headers=headers) as resp:
                body = await resp.text()
                if resp.status >= 400:
                    log.warning("APIM %s: %s", resp.status, body[:500])
                    return f"Upstream error ({resp.status})."
                try:
                    data = json.loads(body)
                except ValueError:
                    return body[:4000] or "(empty upstream response)"
                reply = _extract_reply(data)
                if reply:
                    return reply
                return json.dumps(data)[:4000]
    except asyncio.TimeoutError:
        return "Upstream timed out."
    except Exception as exc:  # pragma: no cover - network failure path
        log.exception("forward error: %s", exc)
        return f"Upstream error: {exc}"


class FoundryBot(ActivityHandler):
    async def on_members_added_activity(self, members_added, turn_context: TurnContext):
        for member in members_added or []:
            if member.id != turn_context.activity.recipient.id:
                await turn_context.send_activity(
                    MessageFactory.text(
                        "Hello! I'm the Fabric IQ bot. Ask me about parts shortages."
                    )
                )

    async def on_message_activity(self, turn_context: TurnContext):
        text = (turn_context.activity.text or "").strip()
        if not text:
            await turn_context.send_activity(MessageFactory.text("(empty message)"))
            return
        reply = await _forward_to_apim(text)
        await turn_context.send_activity(MessageFactory.text(reply))


BOT = FoundryBot()


async def messages(req: web.Request) -> web.Response:
    if "application/json" not in (req.headers.get("Content-Type") or ""):
        return web.Response(status=415, text="Content-Type must be application/json")
    try:
        body = await req.json()
    except json.JSONDecodeError:
        return web.Response(status=400, text="invalid JSON")
    activity = Activity().deserialize(body)
    auth_header = req.headers.get("Authorization", "")
    try:
        response = await _adapter.process_activity(auth_header, activity, BOT.on_turn)
    except PermissionError as exc:
        return web.Response(status=401, text=str(exc) or "unauthorized")
    except Exception as exc:  # noqa: BLE001 - return controlled response
        log.exception("process_activity failed: %s", exc)
        return web.Response(status=500, text=f"{type(exc).__name__}: {exc}")
    if response:
        return web.json_response(data=response.body, status=response.status)
    return web.Response(status=200)


async def healthz(_: web.Request) -> web.Response:
    return web.json_response(
        {
            "ok": True,
            "appIdPrefix": (_config.APP_ID[:8] + "...") if _config.APP_ID else "",
            "appType": _config.APP_TYPE,
            "tenantPrefix": (_config.APP_TENANTID[:8] + "...") if _config.APP_TENANTID else "",
            "apimConfigured": bool(APIM_CHAT_URL),
        }
    )


async def root(_: web.Request) -> web.Response:
    return web.Response(status=200, text="foundry-vnet-bot online. POST /api/messages")


app = web.Application()
app.router.add_get("/", root)
app.router.add_get("/healthz", healthz)
app.router.add_post("/api/messages", messages)


if __name__ == "__main__":  # pragma: no cover - local dev only
    web.run_app(app, host="0.0.0.0", port=int(os.environ.get("PORT", "3978")))
