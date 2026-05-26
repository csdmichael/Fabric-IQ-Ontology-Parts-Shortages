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
import { AgentChatService } from '../../services/agent-chat.service';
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
  readonly citations: ReadonlyArray<string>;
  feedback: 'up' | 'down' | null;
  feedbackComment: string;
  feedbackOpen: boolean;
  feedbackSubmitted: boolean;
  traceOpen: boolean;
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
    return { prose: prose || text || '', sqlBlocks };
  }

  /**
   * Extract table / view names referenced in the agent's SQL so the chat UI
   * can render an "Sources" footer that justifies the answer. Catches
   * `FROM x`, `JOIN x`, `FROM schema.x`, `FROM [schema].[x]`, and the
   * lakehouse `OPENROWSET(...) AS x` pattern emitted by the Fabric Data Agent.
   */
  private extractCitations(sqlBlocks: ReadonlyArray<string>): string[] {
    if (!sqlBlocks?.length) {
      return [];
    }
    const found = new Set<string>();
    const tableRegex = /(?:\bfrom|\bjoin)\s+((?:\[[^\]]+\]|"[^"]+"|`[^`]+`|[A-Za-z_][\w$]*)(?:\.(?:\[[^\]]+\]|"[^"]+"|`[^`]+`|[A-Za-z_][\w$]*)){0,2})/gi;
    for (const block of sqlBlocks) {
      let match: RegExpExecArray | null;
      while ((match = tableRegex.exec(block)) !== null) {
        const raw = (match[1] ?? '').replace(/[\[\]`"]/g, '').trim();
        if (!raw) {
          continue;
        }
        // Skip subquery aliases like FROM ( ... ) and CTE refs we can't resolve.
        if (raw.startsWith('(') || raw.toLowerCase() === 'select') {
          continue;
        }
        found.add(raw);
      }
    }
    return Array.from(found).slice(0, 8);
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
        citations: this.extractCitations(parsed.sqlBlocks),
        feedback: null,
        feedbackComment: '',
        feedbackOpen: false,
        feedbackSubmitted: false,
        traceOpen: false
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
