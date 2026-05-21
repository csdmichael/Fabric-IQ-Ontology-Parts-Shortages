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
    'Stellaris: coordinate the next 4 hours of shortage response across procurement, planning, and operations for BRICKRED/BLACK shortages at plants USFR, USOR, MYJB, DEMU.',
    'Stellaris: propose Path A (expedite supplier allocation via VOR-100) vs Path B (pull regional buffer from USFR) for the top supplier-driven shortage on CHM-1000 and explain trade-offs.',
    'Stellaris: draft an escalation note to the supply chain VP summarizing today\'s P1 shortages (BRICKRED+BLACK) and our recommended AI Action Queue paths.',
    'Stellaris: generate a 3-step recovery plan for plant DEMU if material MTL-1008 misses its ZPH-220 (Zephyr Metalworks) inbound ETA by 48 hours.'
  ];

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
}
