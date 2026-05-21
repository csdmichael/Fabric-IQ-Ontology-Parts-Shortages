import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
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
export class FabricDataAgentPage {
  private readonly configService = inject(AppConfigService);

  protected readonly fabricDataAgentDeepLink: string =
    this.configService.runtimeConfig.aiAgent.fabricDataAgentDeepLink ?? '';

  protected readonly chatSuggestions: ReadonlyArray<string> = [
    'Stellaris: list the top 5 open shortages in ecc.zspm_shortages by severity (BRICKRED/BLACK first) and root cause.',
    'Stellaris: which suppliers have the most at-risk parts this week? Start with VOR-100, AXM-450, AMR-090.',
    'Stellaris: summarize today\'s shortage queue across plants USFR, USOR, MYJB, DEMU for the morning standup.',
    'Stellaris: show inventory shortfall for plant USFR vs USOR over the last 14 days from ecc.marc and ecc.zspm_shortages.',
    'Stellaris: pull the 10 highest-risk shortages from dbo.pred_shortage_risk and include their latest plifz (lead-time) trend.',
    'Stellaris: which shortage parts are linked to single-source suppliers this month (one lifnr in mdm.supplier)?',
    'Stellaris: draft a one-page data-grounded shortage briefing for tomorrow\'s exec call covering Helix Memory Systems and Cygnus Microsystems.',
    'Stellaris: compare open shortages this week versus last week by plant (USFR/USOR/MYJB/DEMU) and supplier.',
    'Stellaris: show shortage parts where ecc.marc on-hand cover (eisbe+minbe)/shrt_qty < 1.0 and no approved action.',
    'Stellaris: list shortages in ecc.zspm_shortages where demand jumped in ecc.mdtb but inbound supply (ecc.ekko) slipped this week.',
    'Stellaris: generate SQL to inspect top shortage drivers in lh_part_shortages joining ecc.zspm_shortages and mdm.supplier.',
    'Stellaris: identify materials with recurring shortages across the last 8 weeks (e.g., MTL-1008, PMP-1027, CHM-1000).'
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
