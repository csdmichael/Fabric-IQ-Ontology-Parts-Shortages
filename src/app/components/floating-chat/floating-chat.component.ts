import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnDestroy, OnInit, effect, inject, signal } from '@angular/core';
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
import { Chart, ChartConfiguration, ChartType, registerables } from 'chart.js';
import DOMPurify from 'dompurify';
import { marked } from 'marked';
import { AgentChatService } from '../../services/agent-chat.service';
import { AgentTool, ChatBusService } from '../../services/chat-bus.service';
import { registerAgentChatIcons } from '../agent-chat-icons';

Chart.register(...registerables);

interface ChartSpec {
  readonly id: string;
  readonly type: ChartType;
  readonly title?: string;
  readonly config: ChartConfiguration;
}

interface ChatTurn {
  readonly id: string;
  readonly prompt: string;
  readonly response: string;
  readonly proseHtml: SafeHtml;
  readonly charts: ReadonlyArray<ChartSpec>;
  readonly tool: AgentTool;
  readonly sessionId?: string;
  readonly traceId?: string;
  readonly timestamp: string;
  readonly source: 'api' | 'fallback';
  feedback: 'up' | 'down' | null;
  feedbackComment: string;
  feedbackOpen: boolean;
  feedbackSubmitted: boolean;
}

const CHART_PALETTE = [
  '#0e7879', '#f5a524', '#3b82f6', '#a855f7', '#ef4444', '#14b8a6'
];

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
    this.destroyAllCharts();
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
        setTimeout(() => this.renderTurnCharts(turn), 0);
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
    this.destroyAllCharts();
  }

  // ---------------------------------------------------------------------------
  // Rich response rendering: Markdown prose + optional chart specs.
  // The agent is instructed to use Markdown (headings, bullet lists, GFM
  // tables) for textual structure, and optionally a single fenced ```chart```
  // JSON block when a small visualisation makes the answer faster to scan.
  // SQL blocks are stripped from the prose so they do not clutter the bubble.
  // ---------------------------------------------------------------------------

  private parseResponse(
    text: string,
    turnId: string
  ): { prose: string; charts: ReadonlyArray<ChartSpec> } {
    const charts: ChartSpec[] = [];
    let chartIndex = 0;

    // 1) Pull out chart specs (```chart { ... }```).
    const chartRegex = /```chart\s*([\s\S]*?)```/gi;
    let prose = (text ?? '').replace(chartRegex, (_match, body: string) => {
      const spec = this.parseChartSpec(body, `${turnId}-c${++chartIndex}`);
      if (spec) {
        charts.push(spec);
      }
      return '';
    });

    // 2) Strip SQL/KQL trace blocks from the visible prose.
    prose = prose.replace(/```(?:sql|kql|tsql)\s*[\s\S]*?```/gi, '').trim();

    return { prose: prose || text || '', charts };
  }

  private parseChartSpec(body: string, id: string): ChartSpec | null {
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
    const type = String(obj['type'] ?? 'bar').toLowerCase();
    const allowed: ReadonlyArray<string> = ['bar', 'line', 'doughnut', 'pie', 'radar'];
    const chartType = (allowed.includes(type) ? type : 'bar') as ChartType;

    const labels = Array.isArray(obj['labels']) ? (obj['labels'] as unknown[]).map(String) : [];
    const datasetsIn = Array.isArray(obj['datasets']) ? (obj['datasets'] as unknown[]) : [];
    if (labels.length === 0 || datasetsIn.length === 0) {
      return null;
    }
    const datasets = datasetsIn.slice(0, 6).map((ds, idx) => {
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
    });

    const title = typeof obj['title'] === 'string' ? (obj['title'] as string) : undefined;

    const config: ChartConfiguration = {
      type: chartType,
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: datasets.length > 1 || chartType === 'doughnut' || chartType === 'pie' },
          title: title ? { display: true, text: title, font: { size: 13 } } : { display: false }
        }
      }
    };

    return { id, type: chartType, title, config };
  }

  private renderProse(text: string): SafeHtml {
    const html = marked.parse(text ?? '', { breaks: true, gfm: true, async: false }) as string;
    const safe = DOMPurify.sanitize(html, { USE_PROFILES: { html: true } });
    return this.sanitizer.bypassSecurityTrustHtml(safe);
  }

  private renderTurnCharts(turn: ChatTurn): void {
    for (const spec of turn.charts) {
      const canvas = document.getElementById(spec.id) as HTMLCanvasElement | null;
      if (!canvas) {
        continue;
      }
      const existing = this.liveCharts.get(spec.id);
      if (existing) {
        existing.destroy();
      }
      try {
        const chart = new Chart(canvas, spec.config);
        this.liveCharts.set(spec.id, chart);
      } catch {
        // Bad spec — silently skip; prose already rendered.
      }
    }
  }

  private destroyAllCharts(): void {
    for (const chart of this.liveCharts.values()) {
      chart.destroy();
    }
    this.liveCharts.clear();
  }
}
