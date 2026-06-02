"""Smoke-test every Agent Prompt Lab prompt against the live /agents/chat endpoint.

What it does
------------
1. Mints a fresh guest JWT via POST /auth/guest.
2. Iterates every prompt in src/assets/data/fabric-agent-prompts.json.
3. POSTs each one to /agents/chat with tool="fabric-data-agent" and a fresh sessionId.
4. Captures: response text, citations[], attempts, retried, accuracyScore, response_source,
   round-trip ms, and a quality verdict (good / weak / no_data / error).
5. Writes a JSON + a Markdown report under logs/prompt_smoke_test_<utc>/ for the next phase.

Quality verdict heuristics
--------------------------
- error      -> non-200 HTTP status OR API error text in body.
- no_data    -> matches no-data refusal phrases ("no open shortages", "I couldn't find",
                "no records", "not present", "no data") with no citations.
- weak       -> < 80 chars OR no markdown table when prompt asked for one AND no citations.
- good       -> everything else (passes basic shape checks).

Usage
-----
python scripts/smoke_test_agent_prompts.py
python scripts/smoke_test_agent_prompts.py --base https://fabriciq-shortages-api-b3.azurewebsites.net
python scripts/smoke_test_agent_prompts.py --only "Source Data"   # category substring filter
python scripts/smoke_test_agent_prompts.py --max-prompts 5         # quick sample
python scripts/smoke_test_agent_prompts.py --resume               # skip categories already in latest report

Requires: requests (pip install requests).
"""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROMPTS = ROOT / "src/assets/data/fabric-agent-prompts.json"
DEFAULT_BASE = "https://fabriciq-shortages-api-b3.azurewebsites.net"
DEFAULT_TOOL = "fabric-data-agent"

# Phrases that indicate the agent ran but found no rows / refused to answer.
NO_DATA_PHRASES = [
    "no currently open shortages",
    "no open shortages",
    "there are no",
    "i couldn't find",
    "i could not find",
    "couldn't find rows",
    "could not find an exact row-level match",
    "could not find rows",
    "not present in the data",
    "no records",
    "no data",
    "no matching",
    "no results",
    "unable to find",
    "do not appear in",
    "does not appear in",
    "no relevant data",
    "no rows were returned",
    "returned no rows",
    "data is not available",
    "is not available in the",
]

# If the agent returned a markdown table where every numeric cell is 0,
# that's almost certainly a fabricated empty-skeleton response (the prompt
# asked for counts and there ARE rows in the source but the agent fell back).
_NUM_CELL_RE = re.compile(r"\|\s*([0-9]+(?:\.[0-9]+)?)\s*\|")


def table_is_all_zeros(text: str) -> bool:
    if "|" not in text:
        return False
    nums = _NUM_CELL_RE.findall(text)
    if len(nums) < 3:
        return False
    try:
        return all(float(n) == 0 for n in nums)
    except ValueError:
        return False


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", default=DEFAULT_BASE, help="API base URL")
    p.add_argument("--prompts", default=str(DEFAULT_PROMPTS), help="Path to prompts JSON")
    p.add_argument("--tool", default=DEFAULT_TOOL, help="Agent tool name")
    p.add_argument("--only", default="", help="Category substring filter (case-insensitive)")
    p.add_argument("--max-prompts", type=int, default=0, help="Stop after N prompts (0 = all)")
    p.add_argument("--timeout", type=int, default=180, help="HTTP timeout per call (seconds)")
    p.add_argument("--out-dir", default=str(ROOT / "logs"), help="Where to write report directory")
    p.add_argument("--guest-email", default="prompt-smoketest@fabriciq.local")
    return p.parse_args()


def mint_guest_token(base: str, email: str, timeout: int) -> str:
    """POST /auth/guest -> JWT."""
    url = f"{base.rstrip('/')}/auth/guest"
    r = requests.post(url, json={"email": email, "name": "prompt smoke test"}, timeout=timeout)
    r.raise_for_status()
    body = r.json()
    token = body.get("token") or body.get("accessToken") or ""
    if not token:
        raise RuntimeError(f"/auth/guest returned no token: {body!r}")
    return token


def looks_like_no_data(text: str) -> bool:
    if not text:
        return True
    low = text.lower()
    return any(phrase in low for phrase in NO_DATA_PHRASES)


def has_markdown_table(text: str) -> bool:
    """Heuristic: a markdown table has at least one '|' separator row with a divider row."""
    if not text or "|" not in text:
        return False
    return bool(re.search(r"\|[^\n]*\|.*\n\s*\|?\s*[-:]+", text))


def asks_for_table(prompt: str) -> bool:
    low = prompt.lower()
    return "markdown table" in low or "columns " in low or "table with columns" in low


def classify(prompt: str, response: str, citations: list, http_ok: bool) -> tuple[str, str]:
    """Return (verdict, reason)."""
    if not http_ok:
        return "error", "non-200 HTTP status"
    if not response or response.strip() == "":
        return "error", "empty response body"
    low = response.lower()
    if "foundry runtime invocation failed" in low or "foundry runtime is not fully configured" in low:
        return "error", "foundry runtime failure"
    # Hardened: catch the no-data refusal EVEN IF the agent attached a citation.
    # The Fabric DataAgent sometimes cites the warehouse but still says "no rows found".
    if looks_like_no_data(response):
        return "no_data", "response contains no-data refusal phrase"
    # Asked for a table but didn't return one
    if asks_for_table(prompt) and not has_markdown_table(response):
        return "weak", "asked for table but response has no markdown table"
    # Asked for counts/numbers, table returned but every numeric cell is 0
    if asks_for_table(prompt) and table_is_all_zeros(response):
        return "weak", "markdown table returned but every numeric cell is zero (likely fabricated empty skeleton)"
    if len(response) < 80 and not citations:
        return "weak", f"very short response ({len(response)} chars) and no citations"
    return "good", "passed basic shape checks"


def run_one(
    base: str,
    token: str,
    prompt: str,
    tool: str,
    timeout: int,
) -> dict[str, Any]:
    url = f"{base.rstrip('/')}/agents/chat"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    body = {"prompt": prompt, "tool": tool}
    started = time.monotonic()
    http_status = 0
    response_text = ""
    citations: list = []
    attempts: int | None = None
    retried: bool | None = None
    accuracy_score: float | None = None
    response_source: str = ""
    err = ""
    try:
        r = requests.post(url, json=body, headers=headers, timeout=timeout)
        http_status = r.status_code
        try:
            payload = r.json()
            response_text = str(payload.get("response") or "")
            citations = list(payload.get("citations") or [])
            attempts = payload.get("attempts")
            retried = payload.get("retried")
            accuracy_score = payload.get("accuracyScore")
            response_source = str(payload.get("source") or payload.get("response_source") or "")
        except Exception as parse_err:
            err = f"json parse: {parse_err!r}; body[:200]={r.text[:200]!r}"
    except Exception as call_err:
        err = f"http call: {call_err!r}"
    elapsed_ms = int((time.monotonic() - started) * 1000)
    http_ok = 200 <= http_status < 300
    verdict, reason = classify(prompt, response_text, citations, http_ok)
    return {
        "verdict": verdict,
        "reason": reason,
        "http_status": http_status,
        "elapsed_ms": elapsed_ms,
        "attempts": attempts,
        "retried": retried,
        "accuracyScore": accuracy_score,
        "response_source": response_source,
        "citations_count": len(citations),
        "response_chars": len(response_text),
        "response_preview": response_text[:400],
        "response_full": response_text,
        "error": err,
    }


def main() -> int:
    args = parse_args()
    catalog = json.loads(Path(args.prompts).read_text(encoding="utf-8"))

    # Flatten with category + index for tracking
    work: list[tuple[int, int, str, str]] = []  # (cat_idx, prompt_idx, category, prompt)
    for ci, cat in enumerate(catalog):
        name = cat.get("category", f"cat-{ci}")
        if args.only and args.only.lower() not in name.lower():
            continue
        for pi, p in enumerate(cat.get("prompts", [])):
            work.append((ci, pi, name, p))
    if args.max_prompts > 0:
        work = work[: args.max_prompts]
    if not work:
        print("No prompts to run after filtering.")
        return 2

    print(f"Minting guest token at {args.base}/auth/guest ...")
    token = mint_guest_token(args.base, args.guest_email, args.timeout)
    print(f"Token acquired ({len(token)} chars).")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.out_dir) / f"prompt_smoke_test_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Writing results to {out_dir}")

    results: list[dict[str, Any]] = []
    counts = {"good": 0, "weak": 0, "no_data": 0, "error": 0}
    started = time.monotonic()
    for n, (ci, pi, cat, prompt) in enumerate(work, 1):
        print(f"[{n:>3}/{len(work)}] cat[{ci}].p[{pi}]  {prompt[:90]}")
        outcome = run_one(args.base, token, prompt, args.tool, args.timeout)
        counts[outcome["verdict"]] = counts.get(outcome["verdict"], 0) + 1
        row = {
            "n": n,
            "category_index": ci,
            "prompt_index": pi,
            "category": cat,
            "prompt": prompt,
            **outcome,
        }
        results.append(row)
        verdict_emoji = {
            "good": "OK ",
            "weak": "WEAK",
            "no_data": "NDAT",
            "error": "ERR ",
        }.get(outcome["verdict"], "????")
        print(
            f"        {verdict_emoji}  http={outcome['http_status']}  "
            f"{outcome['elapsed_ms']} ms  attempts={outcome['attempts']}  "
            f"retried={outcome['retried']}  citations={outcome['citations_count']}  "
            f"chars={outcome['response_chars']}  reason={outcome['reason']}"
        )
        # Persist after each run so partial results survive a crash
        (out_dir / "results.json").write_text(
            json.dumps({"counts": counts, "results": results}, indent=2),
            encoding="utf-8",
        )

    total_s = int(time.monotonic() - started)
    write_markdown_report(out_dir, results, counts, total_s, args)
    print()
    print(f"Done in {total_s}s. Counts: {counts}")
    print(f"Report: {out_dir / 'report.md'}")
    return 0


def write_markdown_report(
    out_dir: Path,
    results: list[dict[str, Any]],
    counts: dict[str, int],
    elapsed_s: int,
    args: argparse.Namespace,
) -> None:
    lines: list[str] = []
    lines.append(f"# Prompt smoke test — {datetime.now(timezone.utc).isoformat()}Z")
    lines.append("")
    lines.append(f"- API base: `{args.base}`")
    lines.append(f"- Tool: `{args.tool}`")
    lines.append(f"- Prompts file: `{args.prompts}`")
    lines.append(f"- Total prompts: **{len(results)}**")
    lines.append(f"- Elapsed: {elapsed_s}s")
    lines.append("")
    lines.append("## Verdict counts")
    lines.append("")
    lines.append("| Verdict | Count |")
    lines.append("|---|---|")
    for k in ("good", "weak", "no_data", "error"):
        lines.append(f"| {k} | {counts.get(k, 0)} |")
    lines.append("")
    lines.append("## Per-prompt results")
    lines.append("")
    lines.append(
        "| # | Category | Prompt (first 100 chars) | Verdict | http | ms | attempts | retried | citations | chars | reason |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in results:
        cat = r["category"].replace("|", "/")
        prompt = r["prompt"].replace("|", "/").replace("\n", " ")
        if len(prompt) > 100:
            prompt = prompt[:100] + "…"
        reason = r["reason"].replace("|", "/")
        lines.append(
            f"| {r['n']} | {cat} | {prompt} | {r['verdict']} | {r['http_status']} | "
            f"{r['elapsed_ms']} | {r['attempts']} | {r['retried']} | "
            f"{r['citations_count']} | {r['response_chars']} | {reason} |"
        )
    lines.append("")
    # Weak / no_data / error appendix with full responses
    lines.append("## Failures and weak responses (full text)")
    lines.append("")
    failures = [r for r in results if r["verdict"] in ("weak", "no_data", "error")]
    if not failures:
        lines.append("_None_ ✅")
    for r in failures:
        lines.append(f"### #{r['n']}  [{r['verdict']}]  {r['category']}")
        lines.append("")
        lines.append(f"**Prompt:** {r['prompt']}")
        lines.append("")
        lines.append(f"**Reason:** {r['reason']}")
        lines.append("")
        lines.append("**Response:**")
        lines.append("")
        lines.append("```")
        lines.append(r["response_full"] or "(empty)")
        lines.append("```")
        if r.get("error"):
            lines.append("")
            lines.append(f"**Error:** {r['error']}")
        lines.append("")
    (out_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
