import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, Input, OnChanges, SimpleChanges, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  IonBadge,
  IonButton,
  IonChip,
  IonIcon,
  IonLabel,
  IonTextarea
} from '@ionic/angular/standalone';
import { AgentChatService } from '../../services/agent-chat.service';
import { AgentTool } from '../../services/chat-bus.service';
import { registerAgentChatIcons } from '../agent-chat-icons';

interface ConsoleTurn {
  readonly id: string;
  readonly prompt: string;
  readonly response: string;
  readonly timestamp: string;
  readonly source: 'api' | 'fallback';
  readonly sessionId?: string;
  readonly traceId?: string;
  feedback: 'up' | 'down' | null;
  feedbackComment: string;
  feedbackOpen: boolean;
  feedbackSubmitted: boolean;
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
    IonTextarea
  ],
  templateUrl: './agent-chat-console.component.html',
  styleUrl: './agent-chat-console.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AgentChatConsoleComponent implements OnChanges {
  private readonly chatService = inject(AgentChatService);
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

  protected onDraftChange(value: string | number | null | undefined): void {
    this.draft.set(String(value ?? ''));
  }

  protected onCommentChange(turn: ConsoleTurn, value: string | number | null | undefined): void {
    turn.feedbackComment = String(value ?? '');
  }

  protected useSuggestion(prompt: string): void {
    this.draft.set(prompt);
  }

  protected clearHistory(): void {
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
      const turn: ConsoleTurn = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        prompt,
        response: result.response,
        timestamp: result.timestamp,
        source: result.source,
        sessionId: result.sessionId,
        traceId: result.traceId,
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
