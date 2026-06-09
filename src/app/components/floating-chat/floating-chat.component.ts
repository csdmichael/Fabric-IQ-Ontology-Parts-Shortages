import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnDestroy, OnInit, effect, inject, signal, untracked } from '@angular/core';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { FormsModule } from '@angular/forms';
import {
  IonBadge,
  IonButton,
  IonChip,
  IonIcon,
  IonLabel,
  IonTextarea
} from '@ionic/angular/standalone';
import { Chart } from 'chart.js';
import DOMPurify from 'dompurify';
import { marked } from 'marked';
import { AgentChatService } from '../../services/agent-chat.service';
import { AgentTool, ChatBusService } from '../../services/chat-bus.service';
import { registerAgentChatIcons } from '../agent-chat-icons';
import { ChartSpec, destroyCharts, extractCharts, mountCharts } from '../chat-charts';

interface ChatTurn {
  readonly id: string;
  readonly prompt: string;
  readonly response: string;
  readonly proseHtml: SafeHtml;
  readonly charts: ReadonlyArray<ChartSpec>;
  readonly tool: AgentTool;
  readonly sessionId?: string;
  readonly traceId?: string;
  readonly chatId?: string;
  readonly accuracyScore?: number;
  readonly accuracyRationale?: string;
  readonly accuracyBreakdown?: Readonly<Record<string, boolean>>;
  readonly timestamp: string;
  readonly source: 'api' | 'fallback';
  feedback: 'up' | 'down' | null;
  feedbackComment: string;
  feedbackOpen: boolean;
  feedbackSubmitted: boolean;
}

/**
 * Floating chat widget pinned to the bottom-right of the Business Operations
 * subsite. Listens to ChatBusService to accept triggered prompts from the
 * Agent Lab and other pages. Supports thumbs up/down feedback per turn.
 */
@Component({
  selector: 'app-floating-chat',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IonButton,
    IonIcon,
    IonChip,
    IonLabel,
    IonBadge,
    IonTextarea
  ],
  templateUrl: './floating-chat.component.html',
  styleUrl: './floating-chat.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class FloatingChatComponent implements OnInit, OnDestroy {
  private readonly chatService = inject(AgentChatService);
  private readonly sanitizer = inject(DomSanitizer);
  protected readonly bus = inject(ChatBusService);
  private readonly liveCharts = new Map<string, Chart>();

  protected readonly open = this.bus.open;
  protected readonly turns = signal<ReadonlyArray<ChatTurn>>([]);
  protected readonly sending = signal(false);
  protected readonly draft = signal('');
  protected readonly selectedTool = signal<AgentTool>('chat-assistant');
  protected readonly sessionId = signal<string | undefined>(undefined);

  protected readonly toolOptions: ReadonlyArray<{ value: AgentTool; label: string }> = [
    { value: 'chat-assistant', label: 'Shortage Assistant' },
    { value: 'fabric-data-agent', label: 'Fabric Data Agent' },
    { value: 'foundry-orchestrator', label: 'Foundry Orchestrator' }
  ];

  constructor() {
    registerAgentChatIcons();

    // React to external pushPrompt() calls from other pages. Angular 18
    // requires `allowSignalWrites: true` because the effect writes to local
    // signals (`selectedTool`, `draft`); without it the writes are dropped
    // and the prompt never appears in the textarea — only the panel opens.
    effect(() => {
      const event = this.bus.trigger();
      if (!event) {
        return;
      }
      this.selectedTool.set(event.tool);
      this.draft.set(event.prompt);
      if (event.autoSend) {
        void this.sendDraft(event.prompt, event.tool);
      }
    }, { allowSignalWrites: true });

    // Re-mount Chart.js canvases when the panel reopens. Closing the panel
    // destroys the @else block, which removes every <canvas> element; the
    // Chart instances retained in `liveCharts` then point at detached nodes.
    // On reopen, the @for block re-creates fresh canvases with the same ids
    // but `mountCharts` is otherwise only called for newly-sent turns, so
    // existing turns come back blank. This effect destroys stale instances
    // on close and re-binds fresh ones on reopen.
    effect(() => {
      const isOpen = this.open();
      if (!isOpen) {
        destroyCharts(this.liveCharts);
        return;
      }
      const allSpecs = untracked(() => this.turns().flatMap((t) => t.charts));
      if (allSpecs.length === 0) {
        return;
      }
      // Defer until @if/@else and @for have rendered the fresh <canvas>
      // elements; otherwise getElementById returns null.
      setTimeout(() => mountCharts(allSpecs, this.liveCharts), 0);
    });
  }

  ngOnInit(): void {
    // no-op: state is signal-driven
  }

  protected toggleOpen(): void {
    this.bus.toggle();
  }

  protected close(): void {
    this.bus.setOpen(false);
  }

  protected onDraftChange(value: string | number | null | undefined): void {
    this.draft.set(String(value ?? ''));
  }

  protected onCommentChange(turn: ChatTurn, value: string | number | null | undefined): void {
    turn.feedbackComment = String(value ?? '');
  }

  protected onToolChange(value: string): void {
    this.selectedTool.set(value as AgentTool);
  }

  protected clearHistory(): void {
    destroyCharts(this.liveCharts);
    this.turns.set([]);
    this.sessionId.set(undefined);
  }

  protected async sendCurrent(): Promise<void> {
    const prompt = this.draft().trim();
    if (!prompt) {
      return;
    }
    await this.sendDraft(prompt, this.selectedTool());
  }

  private async sendDraft(prompt: string, tool: AgentTool): Promise<void> {
    if (!prompt.trim() || this.sending()) {
      return;
    }
    this.sending.set(true);
    try {
      const result = await this.chatService.sendPrompt({
        prompt,
        tool,
        sessionId: this.sessionId()
      });
      const turnId = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const { prose, charts } = this.parseResponse(result.response, turnId);
      const turn: ChatTurn = {
        id: turnId,
        prompt,
        response: result.response,
        proseHtml: this.renderProse(prose),
        charts,
        tool,
        sessionId: result.sessionId,
        traceId: result.traceId,
        chatId: result.chatId,
        accuracyScore: result.accuracyScore,
        accuracyRationale: result.accuracyRationale,
        accuracyBreakdown: result.accuracyBreakdown,
        timestamp: result.timestamp,
        source: result.source,
        feedback: null,
        feedbackComment: '',
        feedbackOpen: false,
        feedbackSubmitted: false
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

  protected async copyResponse(turn: ChatTurn): Promise<void> {
    try {
      await navigator.clipboard.writeText(turn.response);
    } catch {
      // clipboard access may be denied in iframes; swallow.
    }
  }

  protected setFeedback(turn: ChatTurn, rating: 'up' | 'down'): void {
    const updated = { ...turn, feedback: rating, feedbackOpen: true, feedbackSubmitted: false };
    this.replaceTurn(turn.id, updated);
  }

  protected async submitFeedback(turn: ChatTurn): Promise<void> {
    if (!turn.feedback) {
      return;
    }
    const ok = await this.chatService.submitFeedback({
      rating: turn.feedback,
      prompt: turn.prompt,
      response: turn.response,
      tool: turn.tool,
      sessionId: turn.sessionId,
      traceId: turn.traceId,
      chatId: turn.chatId,
      comments: turn.feedbackComment,
      surface: 'floating-chat'
    });
    if (ok) {
      this.replaceTurn(turn.id, { ...turn, feedbackOpen: false, feedbackSubmitted: true });
    }
  }

  protected cancelFeedback(turn: ChatTurn): void {
    this.replaceTurn(turn.id, { ...turn, feedbackOpen: false });
  }

  private replaceTurn(id: string, replacement: ChatTurn): void {
    this.turns.set(this.turns().map((existing) => (existing.id === id ? replacement : existing)));
  }

  ngOnDestroy(): void {
    destroyCharts(this.liveCharts);
  }

  // ---------------------------------------------------------------------------
  // Rich response rendering: Markdown prose + optional chart specs.
  // Chart extraction (explicit ```chart fences plus auto-derived bar charts
  // from GFM tables) is delegated to the shared chat-charts helper so the
  // inline AgentChatConsole component renders graphs the same way.
  // SQL/KQL trace blocks are stripped from the visible prose before chart
  // extraction so they do not appear in the bubble.
  // ---------------------------------------------------------------------------

  private parseResponse(
    text: string,
    turnId: string
  ): { prose: string; charts: ReadonlyArray<ChartSpec> } {
    const sqlStripped = (text ?? '').replace(/```(?:sql|kql|tsql)\s*[\s\S]*?```/gi, '').trim();
    const seed = sqlStripped || text || '';
    // Some agent responses ship tabular data as whitespace/tab-aligned text
    // instead of a GFM `| col | col |` table. Marked then renders the rows as
    // paragraph text, HTML collapses the runs of whitespace, and columns
    // visually mash together with no borders. Promote those blocks to real
    // GFM tables here so the existing `.fc-markdown table` CSS (borders +
    // 8x12 cell padding + zebra rows) does the work. This mirrors the same
    // helper used by the inline agent-chat-console.
    const normalized = this.normalizePlainTextTables(seed);
    const { prose, charts } = extractCharts(normalized, turnId);
    return { prose: prose || normalized, charts };
  }

  private renderProse(text: string): SafeHtml {
    const html = marked.parse(text ?? '', { breaks: true, gfm: true, async: false }) as string;
    const safe = DOMPurify.sanitize(html, { USE_PROFILES: { html: true } });
    return this.sanitizer.bypassSecurityTrustHtml(safe);
  }

  /**
   * Promote consecutive whitespace/tab-aligned text rows into a GFM markdown
   * table so the chat bubble renders bordered, padded cells instead of a
   * paragraph whose runs of whitespace get collapsed by the browser. Lines
   * already containing `|` or starting with list markers are left alone.
   *
   * When the block looks tabular but can't be confidently split into columns
   * (e.g. single-space separators, ragged alignment), fall back to wrapping
   * it in a fenced code block so whitespace is preserved verbatim — the
   * `.fc-markdown pre` styling then provides a clearly-bordered, monospaced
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
    if (trimmed.includes('|') || /^[-*]\s/.test(trimmed) || /^\d+\.\s/.test(trimmed)) {
      return false;
    }
    return this.splitFixedWidthColumns(trimmed).length >= 3;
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
    if (lines.length < 2) {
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
}
