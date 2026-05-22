/**
 * Lightweight, dependency-free table export helpers used by the Power BI
 * report cards. Each helper produces a download in a format that the named
 * Office app opens natively:
 *
 *  - Excel: an HTML table served as `application/vnd.ms-excel` with a `.xls`
 *    extension. Excel opens this directly (no SheetJS needed).
 *  - Word: an HTML table served as `application/msword` with a `.doc`
 *    extension. Word opens this directly.
 *  - PDF: a printable HTML window with `window.print()` triggered, letting
 *    the user "Save as PDF" via the browser print dialog (no jsPDF needed).
 */

export interface ExportTable {
  title: string;
  headers: ReadonlyArray<string>;
  rows: ReadonlyArray<ReadonlyArray<string | number>>;
  subtitle?: string;
}

function escapeHtml(value: string | number): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function buildHtmlDocument(table: ExportTable): string {
  const head = table.headers.map((h) => `<th>${escapeHtml(h)}</th>`).join('');
  const body = table.rows
    .map(
      (row) =>
        `<tr>${row.map((cell) => `<td>${escapeHtml(cell)}</td>`).join('')}</tr>`
    )
    .join('');
  return `<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>${escapeHtml(table.title)}</title>
<style>
  body { font-family: 'Segoe UI', Arial, sans-serif; color: #1f2933; padding: 24px; }
  h1 { font-size: 18px; margin: 0 0 4px 0; }
  .sub { color: #6b7280; font-size: 12px; margin-bottom: 16px; }
  table { border-collapse: collapse; width: 100%; font-size: 12px; }
  th, td { border: 1px solid #cbd5e1; padding: 6px 10px; text-align: left; }
  th { background: #f1f5f9; }
  tr:nth-child(even) td { background: #fafafa; }
</style></head>
<body>
  <h1>${escapeHtml(table.title)}</h1>
  ${table.subtitle ? `<div class="sub">${escapeHtml(table.subtitle)}</div>` : ''}
  <table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>
</body></html>`;
}

function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  // Defer revoke so download can start in all browsers.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function slugify(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60) || 'export';
}

function timestamp(): string {
  const d = new Date();
  const pad = (n: number): string => String(n).padStart(2, '0');
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}`;
}

function baseFilename(title: string): string {
  return `${slugify(title)}-${timestamp()}`;
}

export function exportTableToExcel(table: ExportTable): void {
  const html = buildHtmlDocument(table);
  // BOM helps Excel detect UTF-8 in the HTML payload.
  const blob = new Blob(['\ufeff' + html], {
    type: 'application/vnd.ms-excel;charset=utf-8'
  });
  triggerDownload(blob, `${baseFilename(table.title)}.xls`);
}

export function exportTableToWord(table: ExportTable): void {
  const html = buildHtmlDocument(table);
  const blob = new Blob(['\ufeff' + html], {
    type: 'application/msword;charset=utf-8'
  });
  triggerDownload(blob, `${baseFilename(table.title)}.doc`);
}

export function exportTableToPdf(table: ExportTable): void {
  const html = buildHtmlDocument(table);
  // Open a hidden-ish print window. Some pop-up blockers will block this;
  // the call is made synchronously from a user click, which is the documented
  // requirement for `window.open` to be allowed.
  const win = window.open('', '_blank', 'noopener,noreferrer,width=900,height=700');
  if (!win) {
    // Fallback: download the HTML so the user can print it manually.
    const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    triggerDownload(blob, `${baseFilename(table.title)}.html`);
    return;
  }
  win.document.open();
  win.document.write(html);
  win.document.close();
  win.focus();
  // Give the new document a tick to lay out before printing.
  setTimeout(() => {
    try {
      win.print();
    } catch {
      // Ignore — user can still print manually from the opened window.
    }
  }, 250);
}

export type ExportFormat = 'excel' | 'pdf' | 'word';

/**
 * Generic page-level exporter used by the "Export: Excel | PDF | Word" chips
 * across all pages. It walks up from the clicked button to the nearest visual
 * container (an `ion-card`, a `.page-section`, or `ion-content`), scrapes any
 * `<table>` data inside it, and falls back to metric tiles / headings when no
 * tables are present. The caller only has to wire `(click)` to this function
 * and pass a human-readable title.
 */
export function exportFromTrigger(
  event: Event,
  title: string,
  format: ExportFormat
): void {
  const trigger = event.currentTarget as HTMLElement | null;
  // Resolution order is intentional: explicit opt-in via [data-export-scope]
  // wins, then an enclosing card (per-asset export buttons), then the page's
  // full ion-content body. We deliberately do NOT match generic <section>
  // ancestors here — the page header itself is usually a <section> and
  // matching it would scrape only the eyebrow/title/persona chips, making
  // every page's export look identical (the original bug).
  const scope =
    (trigger?.closest('[data-export-scope]') as HTMLElement | null) ||
    (trigger?.closest('ion-card') as HTMLElement | null) ||
    (trigger?.closest('ion-content') as HTMLElement | null) ||
    (document.querySelector('ion-content') as HTMLElement | null) ||
    document.body;
  const table = scrapeTableFromDom(scope, title);
  dispatchExport(table, format);
}

export function dispatchExport(table: ExportTable, format: ExportFormat): void {
  if (format === 'excel') {
    exportTableToExcel(table);
  } else if (format === 'word') {
    exportTableToWord(table);
  } else {
    exportTableToPdf(table);
  }
}

function cleanText(node: Element | null | undefined): string {
  return (node?.textContent ?? '')
    .replace(/\s+/g, ' ')
    .trim();
}

function scrapeTableFromDom(root: HTMLElement, title: string): ExportTable {
  const headers: string[] = [];
  const rows: string[][] = [];

  // 1) Prefer real <table> elements (the export chips themselves are skipped).
  const tables = Array.from(root.querySelectorAll('table')) as HTMLTableElement[];
  for (const tbl of tables) {
    if (tbl.closest('.export-format-icons')) continue;
    const ths = Array.from(tbl.querySelectorAll('thead th'));
    if (!headers.length && ths.length) {
      for (const th of ths) headers.push(cleanText(th));
    }
    const trs = Array.from(tbl.querySelectorAll('tbody tr'));
    for (const tr of trs) {
      const cells = Array.from(tr.querySelectorAll('th,td')).map((c) => cleanText(c));
      if (cells.some((c) => c.length)) rows.push(cells);
    }
  }

  // 2) Fallback: metric tiles / chips (label + value pairs).
  if (rows.length === 0) {
    const tiles = Array.from(
      root.querySelectorAll(
        '.metric-chip, .metric-tile, .metric-card, .summary-tile, .kpi-card, .kpi-tile, .stat-card, .stat-tile, .stat'
      )
    );
    const tileRows: string[][] = [];
    for (const tile of tiles) {
      const label = cleanText(
        tile.querySelector(
          '.label, .metric-label, .kpi-label, .stat-label, ion-card-subtitle, .caption, dt'
        )
      );
      const value = cleanText(
        tile.querySelector(
          '.value, .metric-value, .kpi-value, .stat-value, h2, h3, strong, .display, dd'
        )
      );
      if (label || value) tileRows.push([label, value]);
    }
    if (tileRows.length) {
      headers.push('Metric', 'Value');
      rows.push(...tileRows);
    }
  }

  // 3) Final fallback: dump headings + list/paragraph text.
  if (rows.length === 0) {
    headers.push('Section', 'Content');
    const items = Array.from(
      root.querySelectorAll(
        'ion-card-title, ion-card-subtitle, h1, h2, h3, h4, li, p'
      )
    );
    for (const el of items) {
      if (el.closest('.export-format-icons')) continue;
      const txt = cleanText(el);
      if (txt) rows.push([el.tagName.toLowerCase(), txt]);
    }
  }

  return {
    title,
    headers: headers.length ? headers : ['Content'],
    rows,
    subtitle: `Generated ${new Date().toLocaleString()}`
  };
}
