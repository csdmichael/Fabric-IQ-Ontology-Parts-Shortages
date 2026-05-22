import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  IonBadge,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardSubtitle,
  IonCardTitle,
  IonChip,
  IonContent,
  IonGrid,
  IonRow,
  IonCol,
  IonInput,
  IonItem,
  IonLabel,
  IonList,
  IonTextarea
} from '@ionic/angular/standalone';
import { AppConfigService } from '../../services/app-config.service';
import { ChatBusService } from '../../services/chat-bus.service';
import {
  ChatAssistantExecution,
  IntegrationDataService,
  PromptCategory
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';

@Component({
  selector: 'app-prompts-page',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IonContent,
    IonGrid,
    IonRow,
    IonCol,
    IonCard,
    IonCardHeader,
    IonCardTitle,
    IonCardSubtitle,
    IonCardContent,
    IonButton,
    IonBadge,
    IonTextarea,
    IonList,
    IonItem,
    IonLabel,
    IonChip,
    IonInput,
    LoadingPanelComponent
  ],
  templateUrl: './prompts.page.html',
  styleUrl: './prompts.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PromptsPage implements OnInit {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly configService: AppConfigService = inject(AppConfigService);
  private readonly chatBus: ChatBusService = inject(ChatBusService);
  private readonly cdr: ChangeDetectorRef = inject(ChangeDetectorRef);

  protected categories: ReadonlyArray<PromptCategory> = [];
  protected selectedPrompt = '';
  protected sessionId = '';
  protected executing = false;
  protected isLoading = true;
  protected lastResponse = '';
  protected executionHistory: ReadonlyArray<ChatAssistantExecution> = [];
  protected readonly providerLabel: string = this.configService.runtimeConfig.integrations.provider.toUpperCase();
  protected readonly foundryProjectEndpoint: string = this.configService.runtimeConfig.aiAgent.foundryProjectEndpoint;

  async ngOnInit(): Promise<void> {
    try {
      this.categories = await this.integrationService.getDataAgentPrompts();
    } finally {
      this.isLoading = false;
      this.selectedPrompt = this.categories[0]?.prompts[0] ?? '';
      // OnPush components don't auto-detect plain-field mutations made after
      // an `await` boundary, so the loading panel previously hung forever
      // even though the data had loaded. Force a CD pass.
      this.cdr.markForCheck();
    }
  }

  protected get totalPromptCount(): number {
    return this.categories.reduce((acc, category) => acc + category.prompts.length, 0);
  }

  protected async copyPrompt(prompt: string): Promise<void> {
    if (!prompt.trim()) {
      return;
    }
    try {
      await navigator.clipboard.writeText(prompt);
    } catch {
      // ignore clipboard errors
    }
  }

  protected runInChat(prompt: string): void {
    if (!prompt.trim()) {
      return;
    }
    // Open the floating Shortage Assistant and paste the prompt into its draft.
    // User reviews/edits then hits send manually (no auto-send).
    this.chatBus.pushPrompt(prompt, {
      tool: 'chat-assistant',
      autoSend: false,
      source: 'agent-lab'
    });
    // Mirror into the local workspace textarea so the lab UI stays in sync.
    this.selectedPrompt = prompt;
  }

  protected async copySelectedPrompt(): Promise<void> {
    if (!this.selectedPrompt.trim()) {
      return;
    }
    await navigator.clipboard.writeText(this.selectedPrompt);
  }

  protected async executeSelectedPrompt(): Promise<void> {
    if (!this.selectedPrompt.trim()) {
      return;
    }

    this.executing = true;
    this.cdr.markForCheck();
    try {
      const result = await this.integrationService.executeChatAssistantPrompt(this.selectedPrompt, this.sessionId || undefined);

      this.executionHistory = [result, ...this.executionHistory].slice(0, 20);
      this.lastResponse = result.response;
      this.sessionId = result.sessionId ?? this.sessionId;
    } finally {
      this.executing = false;
      this.cdr.markForCheck();
    }
  }
}
