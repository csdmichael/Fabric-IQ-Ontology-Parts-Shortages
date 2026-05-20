import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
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
export class AiAgentsPage {
  private readonly configService: AppConfigService = inject(AppConfigService);

  protected readonly config = this.configService.runtimeConfig;

  protected readonly chatSuggestions: ReadonlyArray<string> = [
    'Coordinate the next 4 hours of shortage response across procurement, planning, and operations.',
    'Propose mitigation Path A vs Path B for the top supplier-driven shortage and explain trade-offs.',
    'Draft an escalation note to the supply chain VP summarizing today\'s P1 shortages and our recommended actions.',
    'Generate a 3-step recovery plan for plant P200 if part SKU-12345 misses its inbound ETA by 48 hours.'
  ];

  protected readonly rbacRoles: ReadonlyArray<{ role: string; scope: string }> = [
    {
      role: 'Cognitive Services OpenAI User',
      scope: 'Azure AI Foundry resource scope'
    },
    {
      role: 'Reader',
      scope: 'Foundry project resource group scope'
    },
    {
      role: 'Fabric Workspace Contributor',
      scope: 'Fabric workspace with lakehouse, warehouse, semantic model, and feedback dataset access'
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
}
