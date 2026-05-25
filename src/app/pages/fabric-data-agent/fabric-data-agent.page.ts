import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import {
  IonBadge,
  IonButton,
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
import { chevronDownOutline, cloudOutline, layersOutline, searchOutline, sparklesOutline } from 'ionicons/icons';
import { AgentChatConsoleComponent } from '../../components/agent-chat-console/agent-chat-console.component';
import { AppConfigService } from '../../services/app-config.service';
import { IntegrationDataService } from '../../services/integration-data.service';

interface PlannedCapability {
  readonly title: string;
  readonly description: string;
  readonly icon: string;
}

@Component({
  selector: 'app-fabric-data-agent-page',
  standalone: true,
  imports: [
    IonContent,
    IonGrid,
    IonRow,
    IonCol,
    IonButton,
    IonCard,
    IonCardHeader,
    IonCardTitle,
    IonCardContent,
    IonBadge,
    IonIcon,
    AgentChatConsoleComponent
  ],
  templateUrl: './fabric-data-agent.page.html',
  styleUrl: './fabric-data-agent.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class FabricDataAgentPage implements OnInit {
  private readonly configService = inject(AppConfigService);
  private readonly integrationDataService = inject(IntegrationDataService);

  protected readonly fabricDataAgentDeepLink: string =
    this.configService.runtimeConfig.aiAgent.fabricDataAgentDeepLink ?? '';

  /** Chat-console quick-start prompts. Populated from the agent-chat-suggestions.json asset on init. */
  protected readonly chatSuggestions = signal<ReadonlyArray<string>>([]);

  async ngOnInit(): Promise<void> {
    const catalog = await this.integrationDataService.getAgentChatSuggestions();
    this.chatSuggestions.set(catalog.chatSuggestions['fabric-data-agent'] ?? []);
  }

  /** Track which capability card indices are expanded. All collapsed by default. */
  protected expandedCards = new Set<number>();
  protected roadmapExpanded = false;

  toggleCard(index: number): void {
    if (this.expandedCards.has(index)) {
      this.expandedCards.delete(index);
    } else {
      this.expandedCards.add(index);
    }
  }

  isCardExpanded(index: number): boolean {
    return this.expandedCards.has(index);
  }

  protected readonly plannedCapabilities: ReadonlyArray<PlannedCapability> = [
    {
      title: 'Natural Language Data Queries',
      description:
        'Query shortage, supplier, inventory, and planning data using plain business language. The assistant translates intent into structured queries against curated operations datasets.',
      icon: 'search-outline'
    },
    {
      title: 'Shortage Data Summarization',
      description:
        'Automatically summarize shortage status, at-risk parts, and supplier signals from live operations data. Surface key facts and anomalies without manual report navigation.',
      icon: 'layers-outline'
    },
    {
      title: 'Data-Driven Briefings',
      description:
        'Generate shift handover briefings, supplier review notes, and management summaries grounded in near real-time data. Output can be shared through Teams or email workflows.',
      icon: 'sparkles-outline'
    },
    {
      title: 'Relationship-Aware Context',
      description:
        'The assistant uses the business relationship model to understand links between materials, suppliers, plants, shortage events, and recommendations for more accurate answers.',
      icon: 'cloud-outline'
    }
  ];

  constructor() {
    addIcons({
      'chevron-down-outline': chevronDownOutline,
      'cloud-outline': cloudOutline,
      'layers-outline': layersOutline,
      'search-outline': searchOutline,
      'sparkles-outline': sparklesOutline
    });
  }
}
