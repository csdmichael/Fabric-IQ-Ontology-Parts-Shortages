import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject } from '@angular/core';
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
import {
  ChatAssistantExecution,
  IntegrationDataService,
  PromptCategory
} from '../../services/integration-data.service';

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
    IonInput
  ],
  templateUrl: './prompts.page.html',
  styleUrl: './prompts.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PromptsPage implements OnInit {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly configService: AppConfigService = inject(AppConfigService);

  protected categories: ReadonlyArray<PromptCategory> = [];
  protected selectedPrompt = '';
  protected sessionId = '';
  protected executing = false;
  protected lastResponse = '';
  protected executionHistory: ReadonlyArray<ChatAssistantExecution> = [];
  protected readonly providerLabel: string = this.configService.runtimeConfig.integrations.provider.toUpperCase();
  protected readonly foundryProjectEndpoint: string = this.configService.runtimeConfig.aiAgent.foundryProjectEndpoint;

  async ngOnInit(): Promise<void> {
    this.categories = await this.integrationService.getDataAgentPrompts();

    this.selectedPrompt = this.categories[0]?.prompts[0] ?? '';
  }

  protected get totalPromptCount(): number {
    return this.categories.reduce((acc, category) => acc + category.prompts.length, 0);
  }

  protected loadPrompt(prompt: string): void {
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
    const result = await this.integrationService.executeChatAssistantPrompt(this.selectedPrompt, this.sessionId || undefined);

    this.executionHistory = [result, ...this.executionHistory].slice(0, 20);
    this.lastResponse = result.response;
    this.sessionId = result.sessionId ?? this.sessionId;
    this.executing = false;
  }
}
