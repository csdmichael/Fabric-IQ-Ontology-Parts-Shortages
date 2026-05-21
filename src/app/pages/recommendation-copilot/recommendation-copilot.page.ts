import { ChangeDetectionStrategy, Component, OnInit, inject } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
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
import { AgentChatConsoleComponent } from '../../components/agent-chat-console/agent-chat-console.component';
import { bulbOutline, chatbubblesOutline, chevronDownOutline, constructOutline, gitNetworkOutline, sparklesOutline } from 'ionicons/icons';

interface PlannedCapability {
  readonly title: string;
  readonly description: string;
  readonly icon: string;
}

@Component({
  selector: 'app-recommendation-copilot-page',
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
  templateUrl: './recommendation-copilot.page.html',
  styleUrl: './recommendation-copilot.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class RecommendationCopilotPage implements OnInit {
  private readonly route: ActivatedRoute = inject(ActivatedRoute);

  protected readonly chatSuggestions: ReadonlyArray<string> = [
    'Rank Path A to D for the top 5 shortage parts and explain trade-offs.',
    'Draft a Supplier Business Manager approval package for the top critical shortage.',
    'Compare expected outcome and time-to-impact for Path A vs Path B at plant P100.',
    'Summarize which recommended paths were most successful in the last 14 days.',
    'Identify critical shortages with no approved mitigation path and propose next best action.',
    'Generate a risk-adjusted ranking for top supplier-driven shortages this week.',
    'Draft an escalation memo for the VP if Path B is delayed by 48 hours.',
    'Compare recommendation confidence versus realized outcomes by plant for the last month.',
    'Propose fallback options when Path A is blocked by supplier capacity constraints.',
    'Which recommended actions have the highest rejection rates and why?',
    'Create an SPM-ready decision pack for the 3 highest business-impact shortages.',
    'Highlight shortages where model confidence is low and human review should be prioritized.'
  ];

  protected readonly plannedCapabilities: ReadonlyArray<PlannedCapability> = [
    {
      title: 'AI-Ranked Mitigation Paths',
      description:
        'Surface the top-ranked shortage mitigation actions (Path A–D) with predicted success probability, time-to-impact, and cost fitness scores computed by the prescriptive recommendation model.',
      icon: 'bulb-outline'
    },
    {
      title: 'Conversational Approval Workflow',
      description:
        'Enable Supplier Business Managers to review, question, and approve or reject recommended actions through a guided conversational interface, with rationale captured for feedback and audit.',
      icon: 'chatbubbles-outline'
    },
    {
      title: 'Copilot-Guided Decision Packages',
      description:
        'Generate structured decision packages combining prediction confidence, feature importance, historical performance, and supplier context — ready for SPM review and downstream action execution.',
      icon: 'sparkles-outline'
    },
    {
      title: 'Feedback-Loop Integration',
      description:
        'Approved and rejected recommendations are fed back into the continuous learning pipeline, allowing the copilot to improve recommendation quality over time using SPM outcome signals.',
      icon: 'git-network-outline'
    }
  ];

  /** Track which capability card indices are expanded. All collapsed by default. */
  protected expandedCards = new Set<number>();
  protected roadmapExpanded = false;

  protected drillPart: string | null = null;
  protected drillPath: string | null = null;
  protected drillRisk: string | null = null;
  protected drillCriticality: string | null = null;
  protected drillPathReason: string | null = null;
  protected drillAgentSuggestions: ReadonlyArray<string> = [];
  protected drillAutoPrompt: string | undefined;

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

  constructor() {
    addIcons({
      'bulb-outline': bulbOutline,
      'chatbubbles-outline': chatbubblesOutline,
      'chevron-down-outline': chevronDownOutline,
      'construct-outline': constructOutline,
      'git-network-outline': gitNetworkOutline,
      'sparkles-outline': sparklesOutline
    });
  }

  ngOnInit(): void {
    const part = this.route.snapshot.queryParamMap.get('part');
    const path = this.route.snapshot.queryParamMap.get('path');
    const risk = this.route.snapshot.queryParamMap.get('risk');
    const criticality = this.route.snapshot.queryParamMap.get('criticality');
    this.drillPart = part;
    this.drillPath = path;
    this.drillRisk = risk;
    this.drillCriticality = criticality;
    this.drillPathReason = this.resolvePathReason(path);
    this.drillAgentSuggestions = this.buildDrillAgentSuggestions(part, path, risk, criticality);
    this.drillAutoPrompt = this.drillAgentSuggestions.length > 0 ? this.drillAgentSuggestions[0] : undefined;
  }

  private resolvePathReason(path: string | null): string | null {
    if (!path) {
      return null;
    }

    if (path.startsWith('Path A')) {
      return 'Path A is typically favored when launch timelines are tight and alternate sourcing can reduce immediate shortage exposure fastest.';
    }
    if (path.startsWith('Path B')) {
      return 'Path B is typically favored when materials pull-in or buffer stock can stabilize near-term demand while avoiding major schedule disruption.';
    }
    if (path.startsWith('Path C')) {
      return 'Path C is typically favored when production resequencing can protect critical builds with lower supplier intervention risk.';
    }
    if (path.startsWith('Path D')) {
      return 'Path D is typically favored when active intervention cost outweighs impact and monitored demand or supply changes are likely to self-correct.';
    }
    return 'This path is ranked highest by the recommendation model based on predicted success likelihood and expected time-to-impact.';
  }

  private buildDrillAgentSuggestions(
    part: string | null,
    path: string | null,
    risk: string | null,
    criticality: string | null
  ): ReadonlyArray<string> {
    if (!part || !path) {
      return [];
    }

    const riskText = risk ? `${risk} risk` : 'the current risk score';
    const criticalityText = criticality ? `${criticality} criticality` : 'the current criticality level';

    return [
      `For shortage ${part}, explain why ${path} is ranked first using ${riskText} and ${criticalityText}.`,
      `For shortage ${part}, provide top 3 actions to execute ${path} this week and expected resolution impact.`,
      `For shortage ${part}, compare ${path} versus the next best path and explain trade-offs in time-to-impact and likelihood.`,
      `Draft an SPM decision note for shortage ${part} recommending ${path}, including reason, assumptions, and fallback trigger.`
    ];
  }
}
