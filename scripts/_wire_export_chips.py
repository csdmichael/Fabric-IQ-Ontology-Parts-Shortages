"""Wire decorative export chips into functional buttons across all pages.

For each (dir, page-stub, title) entry:
  - HTML: replace the 3 `<span class="export-format-chip">...</span>` lines
    with `<button type="button" class="export-format-chip"
    (click)="exportFromTrigger($event, '<title>', '<fmt>')">...</button>`.
  - TS:   add `import { exportFromTrigger } from '<rel>/_shared/asset-export.util';`
    after the last `_shared/...` import (or after the last import line) and
    insert `protected exportFromTrigger = exportFromTrigger;` as the first
    member of the page class.

Idempotent: if the marker text is already present, the page is skipped.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES_DIR = ROOT / "src" / "app" / "pages"

# (relative dir under pages/, page stub (file base), human title)
PAGES: list[tuple[str, str, str]] = [
    ("powerbi-predictions", "powerbi-predictions", "Power BI Predictions"),
    ("visualization-layer", "visualization-layer", "Visualization Layer"),
    ("powerbi-feedback", "powerbi-feedback", "Power BI Feedback"),
    ("shortages-top-at-risk", "shortages-top-at-risk", "Top At-Risk Shortages"),
    ("shortages-action-queue", "shortages-action-queue", "Shortages Action Queue"),
    ("data-sources", "ontology-explorer", "Ontology Explorer"),
    ("predictions-insights", "predictions-insights", "Predictions Insights"),
    ("powerbi-dashboards", "powerbi-dashboards", "Power BI Dashboards"),
    ("shortages-by-severity", "shortages-by-severity", "Shortages by Severity"),
    ("shortages-supplier-health", "shortages-supplier-health", "Supplier Health"),
    ("shortages-cockpit", "shortages-cockpit", "Shortages Cockpit"),
    ("shortages-by-plant", "shortages-by-plant", "Shortages by Plant"),
]

SPAN_RE = re.compile(
    r'(?P<indent>[ \t]*)<span class="export-format-chip"><ion-icon name="grid-outline"></ion-icon> Excel</span>\s*\n'
    r'[ \t]*<span class="export-format-chip"><ion-icon name="document-outline"></ion-icon> PDF</span>\s*\n'
    r'[ \t]*<span class="export-format-chip"><ion-icon name="document-text-outline"></ion-icon> Word</span>'
)


def html_replace(html: str, title: str) -> tuple[str, bool]:
    def repl(match: re.Match[str]) -> str:
        indent = match.group("indent")
        t = title.replace("'", "\\'")
        return (
            f'{indent}<button type="button" class="export-format-chip"'
            f' (click)="exportFromTrigger($event, \'{t}\', \'excel\')"'
            f' aria-label="Export {t} to Excel">'
            f'<ion-icon name="grid-outline"></ion-icon> Excel</button>\n'
            f'{indent}<button type="button" class="export-format-chip"'
            f' (click)="exportFromTrigger($event, \'{t}\', \'pdf\')"'
            f' aria-label="Export {t} to PDF">'
            f'<ion-icon name="document-outline"></ion-icon> PDF</button>\n'
            f'{indent}<button type="button" class="export-format-chip"'
            f' (click)="exportFromTrigger($event, \'{t}\', \'word\')"'
            f' aria-label="Export {t} to Word">'
            f'<ion-icon name="document-text-outline"></ion-icon> Word</button>'
        )

    new_html, n = SPAN_RE.subn(repl, html)
    return new_html, n > 0


IMPORT_LINE_TMPL = "import {{ exportFromTrigger }} from '{rel}_shared/asset-export.util';"


def ts_add_import_and_member(ts: str, rel: str) -> tuple[str, bool, list[str]]:
    notes: list[str] = []
    changed = False
    import_line = IMPORT_LINE_TMPL.format(rel=rel)

    if "exportFromTrigger" in ts:
        notes.append("already wired (exportFromTrigger present)")
        return ts, False, notes

    # 1) Insert import: after the last `_shared/...` import; fallback after the
    # last `import ... from ...;` line.
    shared_imports = list(re.finditer(r"^import .*from ['\"][^'\"]*_shared/[^'\"]+['\"];\s*$", ts, re.MULTILINE))
    if shared_imports:
        insert_at = shared_imports[-1].end()
        ts = ts[:insert_at] + "\n" + import_line + ts[insert_at:]
    else:
        all_imports = list(re.finditer(r"^import .*from ['\"][^'\"]+['\"];\s*$", ts, re.MULTILINE))
        if not all_imports:
            notes.append("no import statements found; skipped")
            return ts, False, notes
        insert_at = all_imports[-1].end()
        ts = ts[:insert_at] + "\n" + import_line + ts[insert_at:]
    changed = True

    # 2) Add member at first opportunity inside the page class.
    cls_match = re.search(r"^export class (\w+Page)[^{]*\{", ts, re.MULTILINE)
    if not cls_match:
        notes.append("could not find page class; member NOT added")
        return ts, changed, notes
    brace_pos = cls_match.end()  # position after `{`
    # Insert the property after the opening brace on its own line.
    member = "\n  protected exportFromTrigger = exportFromTrigger;\n"
    ts = ts[:brace_pos] + member + ts[brace_pos:]
    return ts, True, notes


def process_page(dir_name: str, stub: str, title: str) -> None:
    page_dir = PAGES_DIR / dir_name
    html_path = page_dir / f"{stub}.page.html"
    ts_path = page_dir / f"{stub}.page.ts"
    if not html_path.exists() or not ts_path.exists():
        print(f"  SKIP {dir_name}/{stub}: file(s) missing")
        return

    # Determine relative path from this TS file up to src/app/pages/_shared
    # The TS lives at src/app/pages/<dir>/<stub>.page.ts. From there:
    #   dir == "data-sources" -> '../'
    # In all current cases the TS is exactly one folder under pages/, so '../'.
    depth = len(Path(dir_name).parts)
    rel = "../" * depth  # leads back to src/app/pages/

    html = html_path.read_text(encoding="utf-8")
    new_html, html_changed = html_replace(html, title)
    if html_changed:
        html_path.write_text(new_html, encoding="utf-8")

    ts = ts_path.read_text(encoding="utf-8")
    new_ts, ts_changed, notes = ts_add_import_and_member(ts, rel)
    if ts_changed:
        ts_path.write_text(new_ts, encoding="utf-8")

    status = []
    status.append("HTML+" if html_changed else "HTML=")
    status.append("TS+" if ts_changed else "TS=")
    note_str = (" — " + "; ".join(notes)) if notes else ""
    print(f"  {' '.join(status)} {dir_name}/{stub}{note_str}")


def main() -> int:
    print(f"Wiring export chips for {len(PAGES)} pages…")
    for dir_name, stub, title in PAGES:
        process_page(dir_name, stub, title)
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
