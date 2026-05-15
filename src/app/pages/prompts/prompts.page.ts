import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject } from '@angular/core';
import {
  IonBadge,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardSubtitle,
  IonCardTitle,
  IonContent,
  IonGrid,
  IonRow,
  IonCol,
  IonTextarea
} from '@ionic/angular/standalone';
import { AppConfigService } from '../../services/app-config.service';
import { IntegrationDataService, PromptCategory } from '../../services/integration-data.service';

@Component({
  selector: 'app-prompts-page',
  standalone: true,
  imports: [
    CommonModule,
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
    IonTextarea
  ],
  templateUrl: './prompts.page.html',
  styleUrl: './prompts.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PromptsPage implements OnInit {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly configService: AppConfigService = inject(AppConfigService);

  protected categories: ReadonlyArray<PromptCategory> = [];
  protected selectedPrompt: string = '';
  protected readonly providerLabel: string = this.configService.runtimeConfig.integrations.provider.toUpperCase();

  async ngOnInit(): Promise<void> {
    this.categories = await this.integrationService.getDataAgentPrompts();

    this.selectedPrompt = this.categories[0]?.prompts[0] ?? '';
  }

  protected async copyPrompt(prompt: string): Promise<void> {
    await navigator.clipboard.writeText(prompt);
    this.selectedPrompt = prompt;
  }

  protected executePrompt(prompt: string): void {
    this.selectedPrompt = prompt;
  }
}
