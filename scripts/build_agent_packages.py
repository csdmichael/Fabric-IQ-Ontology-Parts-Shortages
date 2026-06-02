"""Pre-build Teams app packages for the Fabric IQ agents.

What it does
------------
Generates the same zip artifact that the browser packaging page produces
client-side, but server-side, so the zips can be checked in under
src/assets/agent-packages/ and downloaded directly from the deployed UI
without any browser rendering / JSZip / Canvas dependency.

Outputs three deterministic zip files under src/assets/agent-packages/:
- fabric-data-agent.zip
- recommendation-copilot.zip
- foundry-orchestrator.zip

Each zip contains:
- manifest.json           Teams App Manifest v1.17 with plain-GUID id
- color.png               192x192 brand-coloured icon (Pillow-rendered)
- outline.png             32x32 transparent white outline icon
- prompts-catalog.json    Sample prompt catalog
- fabric-iq-metadata.json Side-car with Foundry endpoints + tool key
- readme-agent-package.md Operator notes

The agent definitions, GUIDs, accent colours, and icon glyph shapes are
kept in sync with src/app/pages/packaging/packaging.page.ts so that the
pre-built zip matches the browser-generated one byte-for-byte where it
matters (manifest content + icon look).

Usage
-----
    .venv/Scripts/python.exe scripts/build_agent_packages.py
"""

from __future__ import annotations

import json
import math
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import List

from PIL import Image, ImageDraw

# ---------------------------------------------------------------------------
# Runtime endpoints. These match src/config/app-config.json so the manifest
# and side-car carry absolute production URLs (a Teams bot or M365 Copilot
# connector calls from outside the SPA proxy, so relative /api won't work).
# ---------------------------------------------------------------------------
API_BASE_URL = "https://fabriciq-shortages-api-b3.azurewebsites.net"
UI_BASE_URL = "https://fabriciq-shortages-ui-b3.azurewebsites.net"
FOUNDRY_PROJECT_ENDPOINT = (
    "https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default"
)

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = REPO_ROOT / "src" / "assets" / "agent-packages"


# ---------------------------------------------------------------------------
# Agent definitions — keep in sync with AGENT_PACKAGES in
# src/app/pages/packaging/packaging.page.ts.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AgentDefinition:
    id: str
    name: str
    tool_key: str
    description: str
    ui_path: str
    capabilities: List[str]
    teams_app_id: str
    accent_color: str
    glyph: str  # 'layers' | 'sparkles' | 'cube'


AGENTS: List[AgentDefinition] = [
    AgentDefinition(
        id="fabric-data-agent",
        name="Fabric Data Agent",
        tool_key="fabric-data-agent",
        description=(
            "Natural-language OneLake querying, shortage summarization, and "
            "ontology-aware briefings powered by Microsoft Fabric AI Skills."
        ),
        ui_path="/fabric-data-agent",
        capabilities=[
            "OneLake table querying via Fabric Data Agent",
            "Ontology-grounded answers (entities + relationships)",
            "Direct launch link to the Power BI AI Skill workspace",
        ],
        teams_app_id="b6f1d2a3-4c5e-4a1b-9d7e-1f2a3b4c5d6e",
        accent_color="#117865",
        glyph="layers",
    ),
    AgentDefinition(
        id="recommendation-copilot",
        name="Recommendation Copilot",
        tool_key="chat-assistant",
        description=(
            "AI-ranked mitigation actions with a conversational SPM approval "
            "workflow and a closed feedback loop into the retraining pipeline."
        ),
        ui_path="/recommendation-copilot",
        capabilities=[
            "Mitigation action ranking (Path A/B/C/D)",
            "SPM approve / reject with reason capture",
            "Feedback writeback to OneLake for retraining",
        ],
        teams_app_id="c7a2e3b4-5d6f-4b2c-8e9f-2a3b4c5d6e7f",
        accent_color="#5B2D8F",
        glyph="sparkles",
    ),
    AgentDefinition(
        id="foundry-orchestrator",
        name="Foundry Orchestration Agent",
        tool_key="foundry-orchestrator",
        description=(
            "Multi-step shortage response, escalation drafting, and mitigation "
            "path comparison orchestrated across Foundry tools."
        ),
        ui_path="/ai-agents",
        capabilities=[
            "Multi-step shortage triage workflow",
            "Escalation email/Teams message drafting",
            "Cross-agent context handoff (Fabric Data Agent + Copilot)",
        ],
        teams_app_id="d8b3f4c5-6e7a-4c3d-9fa1-3b4c5d6e7f8a",
        accent_color="#0078D4",
        glyph="cube",
    ),
]


# ---------------------------------------------------------------------------
# Icon rendering. We mirror the canvas geometry used in the browser to keep
# the look consistent — same glyphs (layers / sparkles / cube), same accent
# fills, same rounded-square brand tile for color.png, same transparent
# white stroke for outline.png.
# ---------------------------------------------------------------------------
def _hex_to_rgb(hex_color: str) -> tuple:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _rounded_rectangle(
    draw: ImageDraw.ImageDraw,
    xy: tuple,
    radius: int,
    fill: tuple,
) -> None:
    """Draw a filled rounded rectangle. Pillow's built-in works for our use."""
    draw.rounded_rectangle(xy, radius=radius, fill=fill)


def _draw_star(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    outer: float,
    inner: float,
    fill: tuple | None,
    outline: tuple | None,
    width: int,
) -> None:
    points = []
    n_points = 4
    for i in range(n_points * 2):
        r = outer if i % 2 == 0 else inner
        angle = (math.pi / n_points) * i - math.pi / 2
        points.append((cx + math.cos(angle) * r, cy + math.sin(angle) * r))
    if fill is not None:
        draw.polygon(points, fill=fill)
    if outline is not None:
        # Close the loop for stroke
        draw.line(points + [points[0]], fill=outline, width=width, joint="curve")


def _draw_glyph(
    draw: ImageDraw.ImageDraw,
    glyph: str,
    size: int,
    *,
    outline_only: bool,
    stroke_width: int,
) -> None:
    """Render the agent glyph centered in a `size x size` square."""
    cx = size / 2
    cy = size / 2
    unit = size / 12
    white = (255, 255, 255, 255)
    fill = None if outline_only else white
    outline = white if outline_only else None

    if glyph == "layers":
        # Three stacked parallelograms (Lakehouse layers).
        w = unit * 6
        h = unit * 1.3
        gap = unit * 0.9
        for i in (-1, 0, 1):
            y_top = cy + i * (h + gap) - h / 2
            poly = [
                (cx - w / 2 + unit, y_top),
                (cx + w / 2, y_top + h / 2),
                (cx + w / 2 - unit, y_top + h),
                (cx - w / 2, y_top + h / 2),
            ]
            if fill is not None:
                draw.polygon(poly, fill=fill)
            if outline is not None:
                draw.line(poly + [poly[0]], fill=outline, width=stroke_width, joint="curve")
        return

    if glyph == "sparkles":
        _draw_star(draw, cx, cy, unit * 4.2, unit * 1.4, fill, outline, stroke_width)
        _draw_star(
            draw,
            cx + unit * 3.5,
            cy - unit * 3.0,
            unit * 1.6,
            unit * 0.55,
            fill,
            outline,
            stroke_width,
        )
        _draw_star(
            draw,
            cx - unit * 3.2,
            cy + unit * 3.0,
            unit * 1.4,
            unit * 0.5,
            fill,
            outline,
            stroke_width,
        )
        return

    if glyph == "cube":
        s = unit * 4
        dx = s * 0.55
        dy = s * 0.32
        x = cx - s / 2
        y = cy - s / 2 + dy / 2
        # Front face (square)
        front = [(x, y), (x + s, y), (x + s, y + s), (x, y + s)]
        # Top face (parallelogram)
        top = [(x, y), (x + dx, y - dy), (x + s + dx, y - dy), (x + s, y)]
        # Right face (parallelogram)
        right = [
            (x + s, y),
            (x + s + dx, y - dy),
            (x + s + dx, y + s - dy),
            (x + s, y + s),
        ]
        for poly in (front, top, right):
            if fill is not None:
                draw.polygon(poly, fill=fill)
            if outline is not None:
                draw.line(poly + [poly[0]], fill=outline, width=stroke_width, joint="curve")
        return

    raise ValueError(f"Unknown glyph kind: {glyph!r}")


def render_color_icon(agent: AgentDefinition) -> bytes:
    """192x192 brand-coloured tile with a white glyph.

    Mirrors the canvas pipeline in packaging.page.ts:
    1. solid rounded-square fill in the agent accent colour
    2. very subtle top-half highlight (white @ 8% alpha, alpha-blended)
    3. white glyph drawn over the top with rounded line joins
    """
    size = 192
    accent_rgb = _hex_to_rgb(agent.accent_color)

    # Base tile.
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    base_draw = ImageDraw.Draw(base)
    _rounded_rectangle(base_draw, (0, 0, size, size), radius=32, fill=accent_rgb + (255,))

    # Subtle highlight — Pillow draw replaces pixels rather than blending,
    # so render on a transparent layer and alpha-composite onto the base
    # to match the browser canvas behaviour.
    highlight = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    highlight_draw = ImageDraw.Draw(highlight)
    inset = 6
    highlight_height = (size - 12) // 2
    _rounded_rectangle(
        highlight_draw,
        (inset, inset, size - inset, inset + highlight_height),
        radius=28,
        fill=(255, 255, 255, 20),
    )
    base = Image.alpha_composite(base, highlight)

    # Glyph on top.
    glyph_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    glyph_draw = ImageDraw.Draw(glyph_layer)
    _draw_glyph(glyph_draw, agent.glyph, size, outline_only=False, stroke_width=10)
    base = Image.alpha_composite(base, glyph_layer)

    buf = BytesIO()
    base.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_outline_icon(agent: AgentDefinition) -> bytes:
    """32x32 transparent white-on-transparent outline icon."""
    size = 32
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    _draw_glyph(draw, agent.glyph, size, outline_only=True, stroke_width=2)
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Manifest + side-car builders.
# ---------------------------------------------------------------------------
def _strip_trailing_slash(url: str) -> str:
    return url.rstrip("/")


def build_teams_manifest(agent: AgentDefinition, generated_at_utc: str) -> dict:
    version_stamp = int(generated_at_utc[:10].replace("-", "")) % 100000
    teams_version = f"1.0.{version_stamp}"
    website_url = _strip_trailing_slash(UI_BASE_URL) or "https://example.com"
    short_name = agent.name if len(agent.name) <= 30 else agent.name[:30]
    short_desc = (
        agent.description if len(agent.description) <= 80 else agent.description[:77] + "..."
    )
    valid_domains = []
    for url in (UI_BASE_URL, API_BASE_URL, FOUNDRY_PROJECT_ENDPOINT):
        if not url:
            continue
        try:
            host = url.split("://", 1)[1].split("/", 1)[0]
            if host and host not in valid_domains:
                valid_domains.append(host)
        except IndexError:
            continue

    return {
        "$schema": (
            "https://developer.microsoft.com/en-us/json-schemas/teams/v1.17/"
            "MicrosoftTeams.schema.json"
        ),
        "manifestVersion": "1.17",
        "version": teams_version,
        "id": agent.teams_app_id,
        "packageName": f"com.fabriciq.agents.{agent.id}",
        "developer": {
            "name": "Fabric IQ",
            "websiteUrl": website_url,
            "privacyUrl": f"{website_url}/privacy",
            "termsOfUseUrl": f"{website_url}/terms",
        },
        "name": {
            "short": short_name,
            "full": f"Fabric IQ — {agent.name}",
        },
        "description": {
            "short": short_desc,
            "full": agent.description,
        },
        "icons": {"color": "color.png", "outline": "outline.png"},
        "accentColor": agent.accent_color,
        "staticTabs": [
            {
                "entityId": f"fabric-iq-{agent.id}",
                "name": agent.name,
                "contentUrl": f"{website_url}{agent.ui_path}",
                "websiteUrl": f"{website_url}{agent.ui_path}",
                "scopes": ["personal"],
            }
        ],
        "permissions": ["identity", "messageTeamMembers"],
        "validDomains": valid_domains,
    }


def build_fabric_iq_metadata(agent: AgentDefinition, generated_at_utc: str) -> dict:
    api_chat_url = f"{_strip_trailing_slash(API_BASE_URL)}/agents/chat" if API_BASE_URL else ""
    return {
        "schemaVersion": "1.0",
        "packageId": f"fabric-iq-{agent.id}",
        "toolKey": agent.tool_key,
        "foundryAgentName": agent.tool_key,
        "endpoints": {
            "api": API_BASE_URL,
            "ui": UI_BASE_URL,
            "foundryProject": FOUNDRY_PROJECT_ENDPOINT,
            "agentChat": api_chat_url,
            "agentChatRequest": {
                "method": "POST",
                "body": {
                    "tool": agent.tool_key,
                    "prompt": "<user prompt>",
                    "authMode": "managed-identity",
                },
            },
        },
        "capabilities": agent.capabilities,
        "generatedAtUtc": generated_at_utc,
    }


def build_prompts_catalog(agent: AgentDefinition, generated_at_utc: str) -> dict:
    # Mirrors the browser path: sample prompts come from
    # agent-chat-suggestions.json at runtime. The pre-built zip ships an
    # empty samples array because the file is empty in the repo today.
    return {
        "schemaVersion": "1.0",
        "agentId": agent.id,
        "agentName": agent.name,
        "samples": [],
        "generatedAtUtc": generated_at_utc,
    }


def build_readme(
    agent: AgentDefinition,
    manifest: dict,
    metadata: dict,
) -> str:
    capabilities = "\n".join(f"- {c}" for c in agent.capabilities)
    agent_chat = metadata["endpoints"].get("agentChat") or "<api>/agents/chat"
    request_body = json.dumps(
        {"tool": agent.tool_key, "prompt": "<user prompt>", "authMode": "managed-identity"},
        indent=2,
    )
    return "\n".join(
        [
            f"# {agent.name} — Fabric IQ Agent Package",
            "",
            agent.description,
            "",
            "## Identity",
            "",
            f"- Teams app id (GUID): `{manifest['id']}`",
            f"- Teams manifest version: `{manifest['manifestVersion']}`",
            f"- Teams package version: `{manifest['version']}`",
            f"- Tool key: `{agent.tool_key}`",
            f"- UI path: `{agent.ui_path}`",
            f"- Generated: {metadata['generatedAtUtc']}",
            "",
            "## Capabilities",
            "",
            capabilities,
            "",
            "## Package Contents",
            "",
            "- `manifest.json` — Teams app manifest (schema v1.17, plain-GUID id)",
            "- `color.png` — 192x192 color icon",
            "- `outline.png` — 32x32 transparent outline icon",
            "- `prompts-catalog.json` — sample prompt catalog",
            "- `fabric-iq-metadata.json` — Foundry endpoints + tool key (operator side-car)",
            "- `readme-agent-package.md` — this document",
            "",
            "## How to import into Teams",
            "",
            "1. Open https://dev.teams.microsoft.com (Teams Developer Portal).",
            "2. Apps → Import app package → select this zip.",
            "3. Confirm name, description, accent color, and static tab URL.",
            "4. Publish to your tenant org catalog.",
            "",
            "## Agent Parity (UI / Teams / M365 Copilot)",
            "",
            "The Fabric IQ API routes `POST /agents/chat` through the persistent Foundry",
            f"agent named `{agent.tool_key}` using the Foundry threads/runs API. The same",
            "agent definition (instructions + attached Microsoft Fabric data agent tool)",
            "serves the Fabric IQ UI consoles and this package, so the answer your Teams",
            "or M365 Copilot users get is identical to the answer the Fabric IQ web users",
            "see for the same prompt.",
            "",
            "Example request body the Teams bot or M365 Copilot connector must send:",
            "",
            "```json",
            request_body,
            "```",
            "",
            f"Wire your bot/connector to call `{agent_chat}` with that body.",
        ]
    )


# ---------------------------------------------------------------------------
# Zip writer. We force a fixed mtime on every member so subsequent builds
# produce byte-identical zips when only the date stamp changes — git churn
# stays minimal.
# ---------------------------------------------------------------------------
FIXED_MTIME = (2026, 1, 1, 0, 0, 0)


def _write_zip(out_path: Path, members: dict) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        out_path,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as zf:
        # Sort for deterministic ordering across runs.
        for name in sorted(members):
            data = members[name]
            info = zipfile.ZipInfo(filename=name, date_time=FIXED_MTIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            # rwxr-xr-x for dirs, rw-r--r-- for files.
            info.external_attr = 0o644 << 16
            if isinstance(data, str):
                data = data.encode("utf-8")
            zf.writestr(info, data)


def build_one(agent: AgentDefinition, generated_at_utc: str) -> Path:
    manifest = build_teams_manifest(agent, generated_at_utc)
    metadata = build_fabric_iq_metadata(agent, generated_at_utc)
    prompts = build_prompts_catalog(agent, generated_at_utc)
    readme = build_readme(agent, manifest, metadata)
    color_png = render_color_icon(agent)
    outline_png = render_outline_icon(agent)

    members = {
        "manifest.json": json.dumps(manifest, indent=2),
        "color.png": color_png,
        "outline.png": outline_png,
        "prompts-catalog.json": json.dumps(prompts, indent=2),
        "fabric-iq-metadata.json": json.dumps(metadata, indent=2),
        "readme-agent-package.md": readme,
    }

    out_path = OUTPUT_DIR / f"{agent.id}.zip"
    _write_zip(out_path, members)
    return out_path


def main() -> None:
    # Use a stable date stamp so re-runs on the same UTC date produce the
    # same zip bytes. Time-of-day is intentionally zeroed out.
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")
    print(f"Generating agent packages (generatedAtUtc={today_utc}) into {OUTPUT_DIR}")
    if OUTPUT_DIR.exists():
        for existing in OUTPUT_DIR.glob("*.zip"):
            existing.unlink()

    manifest_entries = []
    for agent in AGENTS:
        out = build_one(agent, today_utc)
        size_kb = out.stat().st_size / 1024
        print(f"  -> {out.name} ({size_kb:.1f} KB)")
        manifest_entries.append(
            {
                "id": agent.id,
                "name": agent.name,
                "teamsAppId": agent.teams_app_id,
                "file": out.name,
                "sizeBytes": out.stat().st_size,
            }
        )

    # Index file so the SPA (and operators browsing the assets folder) can
    # discover the available packages without listing the directory.
    index = {
        "schemaVersion": "1.0",
        "generatedAtUtc": today_utc,
        "packages": manifest_entries,
    }
    (OUTPUT_DIR / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
    print(f"  -> index.json ({len(manifest_entries)} entries)")


if __name__ == "__main__":
    main()
