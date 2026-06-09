import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, Input, OnChanges, OnDestroy, SimpleChanges, inject, signal } from '@angular/core';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { FormsModule } from '@angular/forms';
import {
  IonBadge,
  IonButton,
  IonChip,
  IonIcon,
  IonLabel,
  IonSelect,
  IonSelectOption,
  IonTextarea
} from '@ionic/angular/standalone';
import { Chart } from 'chart.js';
import DOMPurify from 'dompurify';
import { marked } from 'marked';
import { AgentChatCitation, AgentChatService } from '../../services/agent-chat.service';
import { AgentTool } from '../../services/chat-bus.service';
import { registerAgentChatIcons } from '../agent-chat-icons';
import { ChartSpec, destroyCharts, extractCharts, mountCharts } from '../chat-charts';

interface ConsoleTurn {
  readonly id: string;
  readonly prompt: string;
  readonly response: string;
  readonly prose: string;
  readonly proseHtml: SafeHtml;
  readonly charts: ReadonlyArray<ChartSpec>;
  readonly sqlBlocks: ReadonlyArray<string>;
  readonly timestamp: string;
  readonly source: 'api' | 'fallback';
  readonly sessionId?: string;
  readonly traceId?: string;
  readonly chatId?: string;
  readonly accuracyScore?: number;
  readonly accuracyRationale?: string;
  readonly accuracyBreakdown?: Readonly<Record<string, boolean>>;
  readonly citations: ReadonlyArray<DisplayCitation>;
  /** API retry telemetry: how many times the Foundry agent ran for this
   *  prompt and whether at least one retry occurred. The API retries once
   *  when the first attempt looks like a no-data refusal so the UI can
   *  flag that the answer is the second pass. */
  readonly attempts?: number;
  readonly retried?: boolean;
  feedback: 'up' | 'down' | null;
  feedbackComment: string;
  feedbackOpen: boolean;
  feedbackSubmitted: boolean;
  traceOpen: boolean;
  /** Whether the per-turn trace details panel (revealed by clicking the
   *  trace id chip) is currently expanded. Shows every Fabric Data Agent
   *  tool call + the SQL it ran against OneLake. */
  traceDetailsOpen: boolean;
}

/** UI-side citation wrapper: same shape as AgentChatCitation plus a per-row
 *  collapse flag so each Fabric Data Agent query block can be expanded
 *  individually inside the trace panel without affecting siblings. */
interface DisplayCitation extends AgentChatCitation {
  /** True when the user clicked "Show query" on this citation. Defaults to
   *  false so the trace panel is compact by default. */
  sqlOpen: boolean;
}

/**
 * Inline chat console widget used by the Fabric Data Agent page and the
 * Foundry Orchestration Agent page. Backed by the same /agents/chat endpoint
 * but bound to a fixed `tool` so each page steers Foundry with a tailored
 * system prompt. Includes per-turn thumbs up/down feedback.
 */
@Component({
  selector: 'app-agent-chat-console',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IonBadge,
    IonButton,
    IonChip,
    IonIcon,
    IonLabel,
    IonSelect,
    IonSelectOption,
    IonTextarea
  ],
  templateUrl: './agent-chat-console.component.html',
  styleUrl: './agent-chat-console.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AgentChatConsoleComponent implements OnChanges, OnDestroy {
  private readonly chatService = inject(AgentChatService);
  private readonly sanitizer = inject(DomSanitizer);
  private readonly liveCharts = new Map<string, Chart>();
  private readonly defaultToolLabels: Readonly<Record<AgentTool, string>> = {
    'fabric-data-agent': 'Operations Data Assistant',
    'foundry-orchestrator': 'Operations Orchestration Assistant',
    'chat-assistant': 'Recommendation Copilot Assistant'
  };

  @Input({ required: true }) tool!: AgentTool;
  @Input() surface = 'inline-page';
  @Input() title = 'Live Chat Console';
  @Input() toolLabel?: string;
  @Input() autoSendPrompt?: string;
  @Input() placeholder = 'Ask a question…';
  @Input() emptyHint = 'No conversation yet. Type a question or trigger one from the Agent Prompt Lab.';
  @Input() suggestions: ReadonlyArray<string> = [];

  protected readonly turns = signal<ReadonlyArray<ConsoleTurn>>([]);
  protected readonly sending = signal(false);
  protected readonly draft = signal('');
  protected readonly sessionId = signal<string | undefined>(undefined);
  protected readonly selectedSuggestion = signal('');
  private lastAutoSentPrompt: string | null = null;

  protected get displayToolLabel(): string {
    const explicitLabel = this.toolLabel?.trim();
    if (explicitLabel) {
      return explicitLabel;
    }
    return this.defaultToolLabels[this.tool] ?? 'Assistant';
  }

  constructor() {
    registerAgentChatIcons();
  }

  ngOnChanges(changes: SimpleChanges): void {
    if ('autoSendPrompt' in changes) {
      void this.tryAutoSendPrompt();
    }
  }

  ngOnDestroy(): void {
    destroyCharts(this.liveCharts);
  }

  protected onDraftChange(value: string | number | null | undefined): void {
    this.draft.set(String(value ?? ''));
  }

  protected onCommentChange(turn: ConsoleTurn, value: string | number | null | undefined): void {
    turn.feedbackComment = String(value ?? '');
  }

  protected useSuggestion(prompt: string): void {
    const value = (prompt ?? '').trim();
    if (!value) {
      return;
    }
    this.selectedSuggestion.set(value);
    this.draft.set(value);
    void this.sendCurrent();
  }

  protected toggleTrace(turn: ConsoleTurn): void {
    this.replaceTurn(turn.id, { ...turn, traceOpen: !turn.traceOpen });
  }

  /** Toggle the per-turn trace details panel (the expander anchored on the
   *  trace id). Always available when the turn carries a traceId so even
   *  responses without captured SQL show *what* was queried. */
  protected toggleTraceDetails(turn: ConsoleTurn): void {
    this.replaceTurn(turn.id, { ...turn, traceDetailsOpen: !turn.traceDetailsOpen });
  }

  /** Toggle the inline query block for a single citation inside the trace
   *  panel. Keeps every row collapsed by default so a turn with several
   *  Fabric Data Agent calls doesn't dump a wall of text on the operator. */
  protected toggleCitationSql(cite: DisplayCitation, event?: Event): void {
    event?.stopPropagation();
    cite.sqlOpen = !cite.sqlOpen;
  }

  /** True when the agent run produced at least one Fabric Data Agent tool
   *  call or fenced SQL block worth showing inside the trace panel. */
  protected hasTraceDetails(turn: ConsoleTurn): boolean {
    return (turn.citations?.length ?? 0) > 0 || turn.sqlBlocks.length > 0;
  }

  /** Copy just the trace id to the clipboard so operators can paste it into
   *  Foundry / Application Insights to look up the full run trace. */
  protected async copyTraceId(turn: ConsoleTurn, event?: Event): Promise<void> {
    event?.stopPropagation();
    const id = turn.traceId?.trim();
    if (!id) {
      return;
    }
    try {
      await navigator.clipboard.writeText(id);
    } catch {
      // ignore clipboard errors
    }
  }

  private parseResponse(text: string): { prose: string; sqlBlocks: string[] } {
    const sqlBlocks: string[] = [];
    const fenceRegex = /```(?:sql|kql|tsql)\s*([\s\S]*?)```/gi;
    const prose = (text ?? '').replace(fenceRegex, (_match, body: string) => {
      const trimmed = (body ?? '').trim();
      if (trimmed) {
        sqlBlocks.push(trimmed);
      }
      return '';
    }).trim();
    return { prose: this.normalizePlainTextTables(prose || text || ''), sqlBlocks };
  }

  /**
   * Some agent responses contain fixed-width text tables (space-separated
   * columns) instead of GFM markdown tables. Convert these blocks to markdown
   * so they render as <table> with borders/padding in the chat UI.
   *
   * When the block looks tabular but can't be confidently split into columns
   * (single-space separators, ragged alignment), fall back to wrapping it in
   * a fenced code block so whitespace is preserved verbatim — the
   * `.acc-markdown pre` styling then renders a clearly-bordered, monospaced
   * box around the data instead of a wall of collapsed-whitespace prose.
   */
  private normalizePlainTextTables(text: string): string {
    if (!text.trim()) {
      return text;
    }

    const lines = text.split(/\r?\n/);
    const out: string[] = [];

    let i = 0;
    while (i < lines.length) {
      const current = lines[i] ?? '';
      const isTabularStart =
        this.isFixedWidthTableLine(current) || this.isIdentifierTableLine(current);
      const next = lines[i + 1] ?? '';
      const isTabularNext =
        this.isFixedWidthTableLine(next) || this.isIdentifierTableLine(next);
      if (!isTabularStart || !isTabularNext) {
        out.push(current);
        i += 1;
        continue;
      }

      const block: string[] = [];
      let j = i;
      while (j < lines.length) {
        const candidate = lines[j] ?? '';
        if (!candidate.trim()) {
          break;
        }
        if (
          !this.isFixedWidthTableLine(candidate) &&
          !this.isIdentifierTableLine(candidate)
        ) {
          break;
        }
        block.push(candidate);
        j += 1;
      }

      const markdown = this.fixedWidthBlockToMarkdown(block);
      if (markdown) {
        out.push(markdown);
      } else {
        // Preserve original column alignment by wrapping in a code fence —
        // ```text content``` renders as a styled monospace <pre> box where
        // whitespace is honoured exactly, so columns don't collide.
        out.push('```text');
        out.push(...block);
        out.push('```');
      }

      i = j;
      if (i < lines.length && !lines[i].trim()) {
        out.push(lines[i]);
        i += 1;
      }
    }

    return out.join('\n');
  }

  private isFixedWidthTableLine(line: string): boolean {
    const trimmed = (line ?? '').trim();
    if (!trimmed) {
      return false;
    }
    // Already markdown or list/prose rows should be left unchanged.
    if (trimmed.includes('|') || /^[-*]\s/.test(trimmed) || /^\d+\.\s/.test(trimmed)) {
      return false;
    }
    const cols = this.splitFixedWidthColumns(trimmed);
    return cols.length >= 3;
  }

  /**
   * Detect lines that look like a data-table row but use single-space
   * separators (which `splitFixedWidthColumns` can't safely split on).
   * Examples: `M0100930 MYJB S100369 0.1375 PATH D: MONITOR ONLY`.
   * Requires an uppercase identifier-style token at the start AND 4+ raw
   * whitespace-separated tokens so prose sentences are not mistaken for
   * tables. Lines already containing `|` or markdown list markers are
   * excluded.
   */
  private isIdentifierTableLine(line: string): boolean {
    const trimmed = (line ?? '').trim();
    if (!trimmed) {
      return false;
    }
    if (trimmed.includes('|') || /^[-*]\s/.test(trimmed) || /^\d+\.\s/.test(trimmed)) {
      return false;
    }
    if (trimmed.startsWith('#') || trimmed.startsWith('>') || trimmed.startsWith('`')) {
      return false;
    }
    if (!/^[A-Z][A-Z0-9._/-]{2,}\b/.test(trimmed)) {
      return false;
    }
    const tokens = trimmed.split(/\s+/).filter(Boolean);
    return tokens.length >= 4;
  }

  private splitFixedWidthColumns(line: string): string[] {
    return line
      .trim()
      .split(/\t+|\s{2,}/)
      .map((value) => value.trim())
      .filter((value) => value.length > 0);
  }

  private fixedWidthBlockToMarkdown(lines: ReadonlyArray<string>): string | null {
    if (!lines.length || lines.length < 2) {
      return null;
    }

    const rows = lines.map((line) => this.splitFixedWidthColumns(line));
    const maxCols = rows.reduce((acc, row) => Math.max(acc, row.length), 0);
    if (maxCols < 3) {
      return null;
    }

    const paddedRows = rows.map((row) => {
      const next = row.slice(0, maxCols);
      while (next.length < maxCols) {
        next.push('');
      }
      return next;
    });

    const escapeCell = (value: string): string => value.replace(/\|/g, '\\|');
    const header = `| ${paddedRows[0].map(escapeCell).join(' | ')} |`;
    const separator = `| ${new Array(maxCols).fill('---').join(' | ')} |`;
    const body = paddedRows
      .slice(1)
      .map((row) => `| ${row.map(escapeCell).join(' | ')} |`)
      .join('\n');
    return body ? `${header}\n${separator}\n${body}` : null;
  }

  /**
   * Build a structured citations list for the response footer. Priority:
   * 1) Backend-supplied citations (from Fabric Data Agent tool calls — these
   *    include actual OneLake table names + row counts + sample columns).
   * 2) Regex over fenced SQL blocks in the response (fallback when the agent
   *    path is unavailable or the LLM emitted SQL directly).
   *
   * Each citation is wrapped in a DisplayCitation so the template can track
   * a per-row sqlOpen flag without mutating the readonly API response.
   */
  private buildCitations(
    backendCitations: ReadonlyArray<AgentChatCitation> | undefined,
    sqlBlocks: ReadonlyArray<string>
  ): DisplayCitation[] {
    const wrap = (c: AgentChatCitation): DisplayCitation => ({ ...c, sqlOpen: false });
    if (backendCitations && backendCitations.length > 0) {
      return backendCitations.slice(0, 8).map(wrap);
    }
    if (!sqlBlocks?.length) {
      return [];
    }
    const found = new Map<string, AgentChatCitation>();
    const tableRegex = /(?:\bfrom|\bjoin)\s+((?:\[[^\]]+\]|"[^"]+"|`[^`]+`|[A-Za-z_][\w$]*)(?:\.(?:\[[^\]]+\]|"[^"]+"|`[^`]+`|[A-Za-z_][\w$]*)){0,2})/gi;
    for (const block of sqlBlocks) {
      let match: RegExpExecArray | null;
      while ((match = tableRegex.exec(block)) !== null) {
        const raw = (match[1] ?? '').replace(/[\[\]`"]/g, '').trim();
        if (!raw || raw.startsWith('(') || raw.toLowerCase() === 'select') {
          continue;
        }
        if (!found.has(raw)) {
          found.set(raw, { tool: 'sql', table: raw, sql: block });
        }
      }
    }
    return Array.from(found.values()).slice(0, 8).map(wrap);
  }

  protected formatCitationRowCount(c: AgentChatCitation): string {
    if (typeof c.rowCount === 'number' && Number.isFinite(c.rowCount)) {
      return `${c.rowCount} row${c.rowCount === 1 ? '' : 's'}`;
    }
    return '';
  }

  protected formatCitationColumns(c: AgentChatCitation): string {
    if (!c.columns?.length) {
      return '';
    }
    return c.columns.slice(0, 6).join(', ');
  }

  protected formatCitationSample(c: AgentChatCitation): string {
    if (!c.sampleRow) {
      return '';
    }
    const entries = Object.entries(c.sampleRow).slice(0, 4);
    if (!entries.length) {
      return '';
    }
    return entries
      .map(([k, v]) => `${k}=${this.formatSampleValue(v)}`)
      .join(', ');
  }

  private formatSampleValue(v: unknown): string {
    if (v === null || v === undefined) {
      return '∅';
    }
    if (typeof v === 'number' || typeof v === 'boolean') {
      return String(v);
    }
    const s = String(v);
    return s.length > 40 ? `${s.slice(0, 37)}…` : s;
  }

  private renderProse(text: string): SafeHtml {
    const html = marked.parse(text ?? '', { breaks: true, gfm: true, async: false }) as string;
    const safe = DOMPurify.sanitize(html, { USE_PROFILES: { html: true } });
    return this.sanitizer.bypassSecurityTrustHtml(safe);
  }

  protected clearHistory(): void {
    destroyCharts(this.liveCharts);
    this.turns.set([]);
    this.sessionId.set(undefined);
  }

  private async tryAutoSendPrompt(): Promise<void> {
    const prompt = (this.autoSendPrompt ?? '').trim();
    if (!prompt) {
      return;
    }
    if (this.turns().length > 0 || this.sending()) {
      return;
    }
    if (this.lastAutoSentPrompt === prompt) {
      return;
    }

    this.lastAutoSentPrompt = prompt;
    this.draft.set(prompt);
    await this.sendCurrent();
  }

  protected async sendCurrent(): Promise<void> {
    const prompt = this.draft().trim();
    if (!prompt || this.sending()) {
      return;
    }
    this.sending.set(true);
    try {
      const result = await this.chatService.sendPrompt({
        prompt,
        tool: this.tool,
        sessionId: this.sessionId()
      });
      const parsed = this.parseResponse(result.response);
      const turnId = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      // Charts are derived from the SQL-stripped prose: explicit ```chart
      // fences first, otherwise auto-derive a bar chart from the first
      // numeric GFM table so visualisations appear without the agent having
      // to know about chart syntax.
      const { prose: proseAfterCharts, charts } = extractCharts(parsed.prose, turnId);
      const turn: ConsoleTurn = {
        id: turnId,
        prompt,
        response: result.response,
        prose: proseAfterCharts || parsed.prose,
        proseHtml: this.renderProse(proseAfterCharts || parsed.prose),
        charts,
        sqlBlocks: parsed.sqlBlocks,
        timestamp: result.timestamp,
        source: result.source,
        sessionId: result.sessionId,
        traceId: result.traceId,
        chatId: result.chatId,
        accuracyScore: result.accuracyScore,
        accuracyRationale: result.accuracyRationale,
        accuracyBreakdown: result.accuracyBreakdown,
        citations: this.buildCitations(result.citations, parsed.sqlBlocks),
        attempts: result.attempts,
        retried: result.retried,
        feedback: null,
        feedbackComment: '',
        feedbackOpen: false,
        feedbackSubmitted: false,
        traceOpen: false,
        // Default trace details CLOSED so the demo stays clean. Operators
        // can expand the trace panel via the trace id chip to inspect the
        // Fabric Data Agent SQL / OneLake queries when needed.
        traceDetailsOpen: false
      };
      this.turns.set([turn, ...this.turns()].slice(0, 25));
      if (result.sessionId) {
        this.sessionId.set(result.sessionId);
      }
      this.draft.set('');
      if (turn.charts.length > 0) {
        // Defer until @if/@for blocks have created the <canvas> elements.
        setTimeout(() => mountCharts(turn.charts, this.liveCharts), 0);
      }
    } finally {
      this.sending.set(false);
    }
  }

  protected async copyResponse(turn: ConsoleTurn): Promise<void> {
    try {
      await navigator.clipboard.writeText(turn.response);
    } catch {
      // ignore clipboard errors
    }
  }

  protected setFeedback(turn: ConsoleTurn, rating: 'up' | 'down'): void {
    this.replaceTurn(turn.id, { ...turn, feedback: rating, feedbackOpen: true, feedbackSubmitted: false });
  }

  protected cancelFeedback(turn: ConsoleTurn): void {
    this.replaceTurn(turn.id, { ...turn, feedbackOpen: false });
  }

  protected async submitFeedback(turn: ConsoleTurn): Promise<void> {
    if (!turn.feedback) {
      return;
    }
    const ok = await this.chatService.submitFeedback({
      rating: turn.feedback,
      prompt: turn.prompt,
      response: turn.response,
      tool: this.tool,
      sessionId: turn.sessionId,
      traceId: turn.traceId,
      chatId: turn.chatId,
      comments: turn.feedbackComment,
      surface: this.surface
    });
    if (ok) {
      this.replaceTurn(turn.id, { ...turn, feedbackOpen: false, feedbackSubmitted: true });
    }
  }

  private replaceTurn(id: string, replacement: ConsoleTurn): void {
    this.turns.set(this.turns().map((existing) => (existing.id === id ? replacement : existing)));
  }
}
