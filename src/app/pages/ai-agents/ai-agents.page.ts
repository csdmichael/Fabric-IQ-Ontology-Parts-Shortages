import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import {
  IonBadge,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonCol,
  IonContent,
  IonGrid,
  IonIcon,
  IonRow
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import { chevronDownOutline, constructOutline, sparklesOutline } from 'ionicons/icons';
import { AppConfigService } from '../../services/app-config.service';
import { IntegrationDataService } from '../../services/integration-data.service';
import { AgentChatConsoleComponent } from '../../components/agent-chat-console/agent-chat-console.component';

@Component({
  selector: 'app-ai-agents-page',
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
    IonCardContent,
    IonBadge,
    IonIcon,
    AgentChatConsoleComponent
  ],
  templateUrl: './ai-agents.page.html',
  styleUrl: './ai-agents.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AiAgentsPage implements OnInit {
  private readonly configService: AppConfigService = inject(AppConfigService);

  protected readonly config = this.configService.runtimeConfig;
  private readonly integrationDataService = inject(IntegrationDataService);

  /** Chat-console quick-start prompts. Populated from the agent-chat-suggestions.json asset on init. */
  protected readonly chatSuggestions = signal<ReadonlyArray<string>>([]);

  protected readonly rbacRoles: ReadonlyArray<{ role: string; scope: string }> = [
    {
      role: 'AI Service User',
      scope: 'Enterprise AI service scope'
    },
    {
      role: 'Reader',
      scope: 'AI project resource scope'
    },
    {
      role: 'Operations Data Contributor',
      scope: 'Operational data workspace with shortage, semantic, and feedback datasets'
    }
  ];

  /** Expand/collapse state for the secondary explanatory cards. Collapsed by default. */
  protected networkingExpanded = false;
  protected rbacExpanded = false;

  constructor() {
    addIcons({
      'chevron-down-outline': chevronDownOutline,
      'construct-outline': constructOutline,
      'sparkles-outline': sparklesOutline
    });
  }

  async ngOnInit(): Promise<void> {
    const catalog = await this.integrationDataService.getAgentChatSuggestions();
    this.chatSuggestions.set(catalog.chatSuggestions['foundry-orchestrator'] ?? []);
  }
}
