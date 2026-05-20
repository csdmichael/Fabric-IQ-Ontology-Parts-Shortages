import { Injectable, signal } from '@angular/core';

export type AgentTool = 'fabric-data-agent' | 'foundry-orchestrator' | 'chat-assistant';

/**
 * Floating-chat trigger payload pushed by Agent Lab and other pages so the
 * global floating chat can open and pre-fill a prompt (optionally auto-send).
 */
export interface ChatTriggerEvent {
  readonly prompt: string;
  readonly tool: AgentTool;
  readonly autoSend: boolean;
  /** Monotonic sequence so even repeated identical prompts re-trigger the effect. */
  readonly sequence: number;
  readonly source: string;
}

/**
 * Cross-component signal bus that lets any page push a prompt into the global
 * floating chat assistant in the Business Operations subsite.
 *
 * Intentionally minimal: a single writable signal of the latest trigger event.
 * Consumers read with `effect(() => this.bus.trigger())` and react.
 */
@Injectable({ providedIn: 'root' })
export class ChatBusService {
  private sequence = 0;

  private readonly _trigger = signal<ChatTriggerEvent | null>(null);
  readonly trigger = this._trigger.asReadonly();

  private readonly _open = signal(false);
  readonly open = this._open.asReadonly();

  pushPrompt(prompt: string, options: { tool?: AgentTool; autoSend?: boolean; source?: string } = {}): void {
    const event: ChatTriggerEvent = {
      prompt,
      tool: options.tool ?? 'chat-assistant',
      autoSend: options.autoSend ?? true,
      sequence: ++this.sequence,
      source: options.source ?? 'unknown'
    };
    this._trigger.set(event);
    this._open.set(true);
  }

  setOpen(open: boolean): void {
    this._open.set(open);
  }

  toggle(): void {
    this._open.set(!this._open());
  }
}
