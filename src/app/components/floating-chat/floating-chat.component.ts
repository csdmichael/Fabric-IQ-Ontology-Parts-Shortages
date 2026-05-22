import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, effect, inject, signal } from '@angular/core';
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
import { AgentTool, ChatBusService } from '../../services/chat-bus.service';
import { registerAgentChatIcons } from '../agent-chat-icons';

interface ChatTurn {
  readonly id: string;
  readonly prompt: string;
  readonly response: string;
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
export class FloatingChatComponent implements OnInit {
  private readonly chatService = inject(AgentChatService);
  protected readonly bus = inject(ChatBusService);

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
      const turn: ChatTurn = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        prompt,
        response: result.response,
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
}
