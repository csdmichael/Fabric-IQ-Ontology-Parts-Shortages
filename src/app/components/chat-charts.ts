// Shared chart utilities for the floating chat widget and the inline agent
// chat console. Provides:
//
//   1. Parsing of explicit ```chart { ... }``` fenced JSON blocks (Chart.js
//      spec shape: { type, title, labels, datasets[] }).
//   2. Auto-derivation of a bar chart from the first GFM markdown table in
//      the response that has a numeric column. This makes graphs appear
//      automatically whenever an agent returns tabular data — no agent
//      prompt change required.
//   3. Mount/destroy helpers that wire ChartSpec entries to <canvas> elements
//      already rendered by the template.
//
// The two chat components both call `extractCharts(text, idPrefix)` after
// stripping their own non-chart fenced blocks (SQL/KQL in both, plus the
// `chart` fence here), then iterate over the returned ChartSpec list to
// render canvases. After the @for in the template has run, each component
// calls `mountCharts(specs, liveCharts)` inside a setTimeout(0) so the DOM
// nodes exist before Chart.js binds to them.

import { Chart, ChartConfiguration, ChartType, registerables } from 'chart.js';

// Register Chart.js controllers/elements/scales exactly once per bundle.
// Repeated calls are harmless (Chart.register overwrites), but consolidating
// the call here means individual components don't need to remember to do it.
Chart.register(...registerables);

const CHART_PALETTE: ReadonlyArray<string> = [
  '#0e7879', '#f5a524', '#3b82f6', '#a855f7', '#ef4444', '#14b8a6'
];

// Auto-derived charts are useful for compact tables; once a table grows
// past ~30 rows the chart becomes unreadable and the underlying GFM table is
// the better presentation. Skip charting in that case.
const MAX_DERIVED_ROWS = 30;
const MIN_DERIVED_ROWS = 2;
// Tables with this many rows or fewer derive a doughnut chart (better for
// part-to-whole comparisons like severity mix); larger tables derive a bar
// chart (better for ranking / comparing many categories).
const DOUGHNUT_THRESHOLD = 8;

const ALLOWED_TYPES: ReadonlyArray<string> = ['bar', 'line', 'doughnut', 'pie', 'radar'];

export interface ChartSpec {
  readonly id: string;
  readonly type: ChartType;
  readonly title?: string;
  readonly config: ChartConfiguration;
  // `true` when the spec was synthesised from a markdown table rather than
  // supplied explicitly by the agent. Surfaces can use this to show a small
  // "auto-generated" hint if desired (currently unused).
  readonly derived: boolean;
}

export interface ChartExtractionResult {
  readonly prose: string;
  readonly charts: ReadonlyArray<ChartSpec>;
}

/**
 * Extract chart specs from a chat response. Explicit ```chart fences win;
 * if none are present we attempt to derive a single bar chart from the first
 * suitable GFM table in the prose. Markdown tables are left in the prose so
 * the reader can still scan exact values — the chart is a glanceable summary.
 */
export function extractCharts(text: string, idPrefix: string): ChartExtractionResult {
  const charts: ChartSpec[] = [];
  let chartIndex = 0;

  const fenceRegex = /```chart\s*([\s\S]*?)```/gi;
  const prose = (text ?? '').replace(fenceRegex, (_match, body: string) => {
    const spec = parseFencedChartSpec(body, `${idPrefix}-c${++chartIndex}`);
    if (spec) {
      charts.push(spec);
    }
    return '';
  });

  if (charts.length === 0) {
    const derived = deriveChartFromTable(prose, `${idPrefix}-d${++chartIndex}`);
    if (derived) {
      charts.push(derived);
    }
  }

  return { prose, charts };
}

function parseFencedChartSpec(body: string, id: string): ChartSpec | null {
  const trimmed = (body ?? '').trim();
  if (!trimmed) {
    return null;
  }
  let raw: unknown;
  try {
    raw = JSON.parse(trimmed);
  } catch {
    return null;
  }
  if (!raw || typeof raw !== 'object') {
    return null;
  }
  const obj = raw as Record<string, unknown>;
  const rawType = String(obj['type'] ?? 'bar').toLowerCase();
  const chartType = (ALLOWED_TYPES.includes(rawType) ? rawType : 'bar') as ChartType;

  const labels = Array.isArray(obj['labels']) ? (obj['labels'] as unknown[]).map(String) : [];
  const datasetsIn = Array.isArray(obj['datasets']) ? (obj['datasets'] as unknown[]) : [];
  if (labels.length === 0 || datasetsIn.length === 0) {
    return null;
  }

  const datasets = datasetsIn.slice(0, 6).map((ds, idx) => buildDatasetFromSpec(ds, idx, chartType));
  const title = typeof obj['title'] === 'string' ? (obj['title'] as string) : undefined;

  return {
    id,
    type: chartType,
    title,
    derived: false,
    config: buildConfig(chartType, labels, datasets, title)
  };
}

function buildDatasetFromSpec(ds: unknown, idx: number, chartType: ChartType): Record<string, unknown> {
  const d = (ds && typeof ds === 'object') ? (ds as Record<string, unknown>) : {};
  const data = Array.isArray(d['data'])
    ? (d['data'] as unknown[]).map((v) => Number(v) || 0)
    : [];
  const color = CHART_PALETTE[idx % CHART_PALETTE.length];
  const isFilled = chartType === 'doughnut' || chartType === 'pie';
  return {
    label: String(d['label'] ?? `Series ${idx + 1}`),
    data,
    backgroundColor: isFilled
      ? CHART_PALETTE.slice(0, data.length)
      : `${color}33`,
    borderColor: color,
    borderWidth: 2,
    tension: 0.3,
    fill: chartType === 'line' ? false : true
  };
}

interface ParsedTable {
  readonly headers: string[];
  readonly rows: string[][];
}

function deriveChartFromTable(prose: string, id: string): ChartSpec | null {
  const tables = findGfmTables(prose ?? '');
  for (const table of tables) {
    const spec = tableToBarSpec(table, id);
    if (spec) {
      return spec;
    }
  }
  return null;
}

function findGfmTables(markdown: string): ParsedTable[] {
  const lines = markdown.split(/\r?\n/);
  const tables: ParsedTable[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (looksLikeTableRow(line) && i + 1 < lines.length && isSeparatorRow(lines[i + 1])) {
      const headers = splitRow(line);
      const sepCols = splitRow(lines[i + 1]).length;
      if (sepCols !== headers.length) {
        i++;
        continue;
      }
      const rows: string[][] = [];
      let j = i + 2;
      while (j < lines.length && looksLikeTableRow(lines[j])) {
        const cells = splitRow(lines[j]);
        if (cells.length === headers.length) {
          rows.push(cells);
        }
        j++;
      }
      if (rows.length >= 1) {
        tables.push({ headers, rows });
      }
      i = j;
    } else {
      i++;
    }
  }
  return tables;
}

function looksLikeTableRow(line: string | undefined): boolean {
  if (!line) {
    return false;
  }
  const trimmed = line.trim();
  return trimmed.startsWith('|') && trimmed.endsWith('|') && trimmed.length > 2;
}

function isSeparatorRow(line: string | undefined): boolean {
  if (!looksLikeTableRow(line)) {
    return false;
  }
  return splitRow(line as string).every((cell) => /^:?-{2,}:?$/.test(cell.trim()));
}

function splitRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

function tableToBarSpec(table: ParsedTable, id: string): ChartSpec | null {
  if (table.rows.length < MIN_DERIVED_ROWS || table.rows.length > MAX_DERIVED_ROWS) {
    return null;
  }
  const numericColIdx = pickFirstNumericColumn(table);
  if (numericColIdx < 0) {
    return null;
  }
  const labelColIdx = pickLabelColumn(table, numericColIdx);

  const labels = table.rows.map((row) => stripMarkdown(row[labelColIdx] ?? ''));
  const data = table.rows.map((row) => parseNumeric(row[numericColIdx]));
  // Require at least 2 finite data points; otherwise the chart is meaningless.
  if (data.filter((v) => Number.isFinite(v)).length < 2) {
    return null;
  }

  const datasetLabel = (table.headers[numericColIdx] || 'Value').trim() || 'Value';
  const labelHeader = (table.headers[labelColIdx] || 'Item').trim() || 'Item';
  const title = `${datasetLabel} by ${labelHeader}`;
  // Small tables → doughnut (part-to-whole). Large tables → bar (ranking).
  const chartType: ChartType = table.rows.length <= DOUGHNUT_THRESHOLD ? 'doughnut' : 'bar';
  const cleanData = data.map((v) => Number.isFinite(v) ? v : 0);

  let datasets: Record<string, unknown>[];
  if (chartType === 'doughnut') {
    datasets = [{
      label: datasetLabel,
      data: cleanData,
      backgroundColor: CHART_PALETTE.slice(0, cleanData.length),
      borderColor: '#ffffff',
      borderWidth: 2
    }];
  } else {
    const color = CHART_PALETTE[0];
    datasets = [{
      label: datasetLabel,
      data: cleanData,
      backgroundColor: `${color}33`,
      borderColor: color,
      borderWidth: 2
    }];
  }

  return {
    id,
    type: chartType,
    title,
    derived: true,
    config: buildConfig(chartType, labels, datasets, title)
  };
}

function pickFirstNumericColumn(table: ParsedTable): number {
  // A "numeric" column has at least 50% finite parseable cells (or >=2 if
  // the table is tiny). We scan all non-first columns first (col 0 is
  // typically the row label), then fall back to col 0 as a last resort.
  const threshold = Math.max(2, Math.ceil(table.rows.length * 0.5));
  for (let c = 1; c < table.headers.length; c++) {
    const finiteCount = table.rows
      .map((r) => parseNumeric(r[c]))
      .filter((v) => Number.isFinite(v)).length;
    if (finiteCount >= threshold) {
      return c;
    }
  }
  const col0Finite = table.rows
    .map((r) => parseNumeric(r[0]))
    .filter((v) => Number.isFinite(v)).length;
  if (col0Finite >= threshold && table.headers.length > 1) {
    return 0;
  }
  return -1;
}

function pickLabelColumn(table: ParsedTable, numericColIdx: number): number {
  const threshold = Math.ceil(table.rows.length * 0.6);
  for (let c = 0; c < table.headers.length; c++) {
    if (c === numericColIdx) {
      continue;
    }
    const finiteCount = table.rows
      .map((r) => parseNumeric(r[c]))
      .filter((v) => Number.isFinite(v)).length;
    if (finiteCount < threshold) {
      // Mostly textual → good label column.
      return c;
    }
  }
  return numericColIdx === 0 ? Math.min(1, table.headers.length - 1) : 0;
}

function parseNumeric(cell: string | undefined): number {
  if (cell == null) {
    return NaN;
  }
  const cleaned = stripMarkdown(cell).replace(/[\$,%\s]/g, '');
  if (!cleaned || cleaned === '-' || cleaned.toLowerCase() === 'n/a') {
    return NaN;
  }
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : NaN;
}

function stripMarkdown(value: string): string {
  return String(value).replace(/[`*_]/g, '').trim();
}

function buildConfig(
  chartType: ChartType,
  labels: string[],
  datasets: ReadonlyArray<Record<string, unknown>>,
  title: string | undefined
): ChartConfiguration {
  const showScales = chartType === 'bar' || chartType === 'line' || chartType === 'radar';
  return {
    type: chartType,
    // Cast through `unknown` because the dataset shape is built dynamically
    // from arbitrary spec input (LLM JSON or derived markdown table) and
    // doesn't statically match Chart.js's strict ChartDataset<TType> union.
    data: {
      labels: [...labels],
      datasets: datasets.map((d) => ({ ...d })) as unknown as ChartConfiguration['data']['datasets']
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          display: datasets.length > 1 || chartType === 'doughnut' || chartType === 'pie',
          labels: { boxWidth: 12, font: { size: 11 } }
        },
        title: title
          ? { display: true, text: title, font: { size: 13, weight: 'bold' } }
          : { display: false }
      },
      scales: showScales && chartType !== 'radar'
        ? {
            x: { ticks: { autoSkip: false, maxRotation: 35, minRotation: 0, font: { size: 10 } } },
            y: { beginAtZero: true, ticks: { font: { size: 10 } } }
          }
        : undefined
    }
  };
}

/**
 * Mount Chart.js instances on the <canvas> elements rendered by the
 * containing template. Caller is responsible for invoking this after the
 * canvases exist in the DOM (typically `setTimeout(() => mountCharts(...), 0)`
 * right after the turn is appended to a signal-backed list).
 */
export function mountCharts(
  specs: ReadonlyArray<ChartSpec>,
  liveCharts: Map<string, Chart>
): void {
  for (const spec of specs) {
    const canvas = document.getElementById(spec.id) as HTMLCanvasElement | null;
    if (!canvas) {
      continue;
    }
    const existing = liveCharts.get(spec.id);
    if (existing) {
      existing.destroy();
    }
    try {
      const chart = new Chart(canvas, spec.config);
      liveCharts.set(spec.id, chart);
    } catch {
      // Bad spec — prose is already rendered, so silent skip is the right call.
    }
  }
}

/** Destroy all live Chart.js instances and clear the tracking map. */
export function destroyCharts(liveCharts: Map<string, Chart>): void {
  for (const chart of liveCharts.values()) {
    chart.destroy();
  }
  liveCharts.clear();
}
