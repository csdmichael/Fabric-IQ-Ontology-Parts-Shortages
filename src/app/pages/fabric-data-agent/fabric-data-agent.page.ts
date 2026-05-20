import { ChangeDetectionStrategy, Component } from '@angular/core';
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
import { chevronDownOutline, cloudOutline, constructOutline, layersOutline, searchOutline, sparklesOutline } from 'ionicons/icons';
import { AgentChatConsoleComponent } from '../../components/agent-chat-console/agent-chat-console.component';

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
export class FabricDataAgentPage {
  protected readonly chatSuggestions: ReadonlyArray<string> = [
    'List the top 5 open shortages by impact and root cause.',
    'Which suppliers have the most at-risk parts this week?',
    'Summarize today\'s shortage queue for the morning standup.',
    'Show inventory shortfall for plant P100 vs P200 over the last 14 days.'
  ];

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
      title: 'Natural Language OneLake Queries',
      description:
        'Query shortage, supplier, inventory, and planning data from Microsoft Fabric OneLake using plain business language. The agent translates intent into structured queries against curated lakehouse tables.',
      icon: 'search-outline'
    },
    {
      title: 'Shortage Data Summarization',
      description:
        'Automatically summarize shortage status, at-risk parts, and supplier signals from live Fabric data. Surface key facts and anomalies without manual report navigation.',
      icon: 'layers-outline'
    },
    {
      title: 'Data-Driven Briefings',
      description:
        'Generate shift handover briefings, supplier review notes, and management summaries grounded in real-time OneLake data. Output can be pushed to Teams or email workflows.',
      icon: 'sparkles-outline'
    },
    {
      title: 'Ontology-Aware Context',
      description:
        'The agent uses the Fabric IQ ontology to understand relationships between materials, suppliers, plants, shortage events, and recommendations, enabling richer and more accurate answers.',
      icon: 'cloud-outline'
    }
  ];

  constructor() {
    addIcons({
      'chevron-down-outline': chevronDownOutline,
      'cloud-outline': cloudOutline,
      'construct-outline': constructOutline,
      'layers-outline': layersOutline,
      'search-outline': searchOutline,
      'sparkles-outline': sparklesOutline
    });
  }
}
