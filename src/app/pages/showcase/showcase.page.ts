import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, ElementRef, ViewChild, computed, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { IonContent, IonIcon } from '@ionic/angular/standalone';

import { registerShowcaseIcons } from './showcase-icons';

type ShowcaseTab = 'videos' | 'value' | 'features' | 'architecture' | 'try-it';
type ValueScenarioId = 'conservative' | 'mvp-target' | 'stretch';

interface ShowcaseTabItem {
  readonly id: ShowcaseTab;
  readonly label: string;
  readonly icon: string;
}

interface VideoItem {
  readonly sequence: string;
  readonly title: string;
  readonly description: string;
  readonly category: string;
  readonly src: string;
  readonly mediaPath: string;
  readonly poster: string;
}

interface ConnectorItem {
  readonly label: string;
  readonly icon: string;
}

interface FeatureItem {
  readonly icon: string;
  readonly title: string;
  readonly description: string;
  readonly connectors?: ReadonlyArray<ConnectorItem>;
}

interface ArchitectureDiagram {
  readonly title: string;
  readonly description: string;
  readonly src: string;
  readonly alt: string;
}

interface IntelligenceRow {
  readonly capability: string;
  readonly grounding: string;
  readonly output: string;
  readonly operationalUse: string;
}

interface ValueScenario {
  readonly id: ValueScenarioId;
  readonly label: string;
  readonly selectorLabel: string;
  readonly description: string;
  readonly annualSavings: string;
  readonly shortageReduction: string;
  readonly residualShortages: string;
  readonly laborSavings: string;
  readonly expediteSavings: string;
  readonly revenueTiming: string;
  readonly relativeSavings: number;
  readonly isDefault?: boolean;
}

interface ValueAssumption {
  readonly label: string;
  readonly value: string;
  readonly detail: string;
}

const SHOWCASE_ASSETS = 'assets/showcase';

@Component({
  selector: 'app-showcase',
  standalone: true,
  imports: [CommonModule, RouterLink, IonContent, IonIcon],
  templateUrl: './showcase.page.html',
  styleUrl: './showcase.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ShowcasePage {
  @ViewChild('videoFrame') private videoFrame?: ElementRef<HTMLElement>;

  readonly activeTab = signal<ShowcaseTab>('videos');
  readonly selectedVideoIndex = signal(0);
  readonly selectedVideo = computed(() => this.videos[this.selectedVideoIndex()]);
  readonly videoStarted = signal(false);
  readonly videoPlaybackFailed = signal(false);

  readonly docsUrl = 'https://github.com/csdmichael/Fabric-IQ-Ontology-Parts-Shortages';
  readonly overviewPdfUrl = `${SHOWCASE_ASSETS}/Fabric-IQ-Ontology-Part-Shortages-AI-Intelligence.pdf`;
  readonly businessValueUrl = `${this.docsUrl}/blob/main/docs/BUSINESS_VALUE.md`;
  readonly liveUiUrl = 'https://fabriciq-shortages-ui-b3.azurewebsites.net/shortages-cockpit';
  readonly accessRequestUrl =
    'mailto:myaacoub@microsoft.com?subject=Access%20request%20-%20Fabric%20IQ%20Parts%20Shortages&body=Hello%20Michael%2C%0D%0A%0D%0AI%20would%20like%20to%20request%20access%20to%20the%20Fabric%20IQ%20Parts%20Shortages%20solution.%0D%0A%0D%0AName%3A%0D%0AOrganization%3A%0D%0AUse%20case%3A%0D%0A';

  readonly tabs: ReadonlyArray<ShowcaseTabItem> = [
    { id: 'videos', label: 'Video series', icon: 'play-circle-outline' },
    { id: 'value', label: 'Business value', icon: 'trending-up-outline' },
    { id: 'features', label: 'Capabilities', icon: 'sparkles-outline' },
    { id: 'architecture', label: 'Architecture', icon: 'layers-outline' },
    { id: 'try-it', label: 'Try it', icon: 'open-outline' }
  ];

  readonly selectedValueScenarioId = signal<ValueScenarioId>('mvp-target');
  readonly valueScenarios: ReadonlyArray<ValueScenario> = [
    {
      id: 'conservative',
      label: 'Conservative Case',
      selectorLabel: '25% reduction',
      description: 'A measured first-stage outcome that removes one quarter of residual week-1 shortages.',
      annualSavings: '$10.2M',
      shortageReduction: '25%',
      residualShortages: '~375',
      laborSavings: '$5.8M',
      expediteSavings: '$3.6M',
      revenueTiming: '$0.8M',
      relativeSavings: 34
    },
    {
      id: 'mvp-target',
      label: 'MVP Target',
      selectorLabel: '50% reduction',
      description: 'The stated MVP goal: cut current week-1 shortages in half through earlier, grounded action.',
      annualSavings: '$20.3M',
      shortageReduction: '50%',
      residualShortages: '~250',
      laborSavings: '$11.6M',
      expediteSavings: '$7.1M',
      revenueTiming: '$1.6M',
      relativeSavings: 67,
      isDefault: true
    },
    {
      id: 'stretch',
      label: 'Stretch Case',
      selectorLabel: '75% reduction',
      description: 'A mature operating outcome after adoption, feedback, and model performance are established.',
      annualSavings: '$30.4M',
      shortageReduction: '75%',
      residualShortages: '~125',
      laborSavings: '$17.4M',
      expediteSavings: '$10.6M',
      revenueTiming: '$2.4M',
      relativeSavings: 100
    }
  ];
  readonly selectedValueScenario = computed(
    () =>
      this.valueScenarios.find((scenario) => scenario.id === this.selectedValueScenarioId()) ??
      this.valueScenarios[1]
  );

  readonly valueAssumptions: ReadonlyArray<ValueAssumption> = [
    {
      label: 'Cycle baseline',
      value: '~90,000 shortages',
      detail: 'Open shortages at week 8 before launch-cycle triage begins.'
    },
    {
      label: 'Annual workload',
      value: '~540,000 events',
      detail: 'Six overlapping launch cycles modeled per year.'
    },
    {
      label: 'Manual effort',
      value: '175,500 hr / year',
      detail: 'HTL meetings, supplier outreach, MAST triage, and parallel reviews.'
    },
    {
      label: 'Loaded labor rate',
      value: '$110 / hour',
      detail: 'Illustrative fully loaded supply-chain engineering cost.'
    },
    {
      label: 'Expedite exposure',
      value: '15% of shortages',
      detail: 'Expedite freight, consignment draw-down, or premium spot buys.'
    },
    {
      label: 'Current week-1 state',
      value: '~500 residual',
      detail: 'About 180 are modeled as past due and require urgent resolution.'
    }
  ];

  readonly videos: ReadonlyArray<VideoItem> = [
    {
      sequence: '01',
      title: 'Business Problem Overview',
      description:
        'See the eight-week shortage wave, the current high-touch operating process, and the outcome targeted by the solution.',
      category: 'Business case',
      src: 'https://1drv.ms/v/c/4673b287399127d4/IQCfxQCkWM6sRIao0V0GmvgcAZo30myNJH4qXYodI0OjS9U?e=YVzQHC',
      mediaPath: '/showcase-media/business-problem',
      poster: `${SHOWCASE_ASSETS}/business-problem.png`
    },
    {
      sequence: '02',
      title: 'Solution Architecture',
      description:
        'Walk through OneLake, Lakehouses, Fabric notebooks, the Fabric IQ Ontology, predictive models, Foundry agents, and the application.',
      category: 'Architecture',
      src: 'https://1drv.ms/v/c/4673b287399127d4/IQA4wuZ1X8G4T5TVD6xOMXh3AXnXwaDwD0zKlSOM6zXS3lY?e=uIOJry',
      mediaPath: '/showcase-media/solution-architecture',
      poster: `${SHOWCASE_ASSETS}/architecture.png`
    },
    {
      sequence: '03',
      title: 'Fabric IQ Ontology',
      description:
        'Explore the governed semantic model connecting parts, plants, suppliers, machine configurations, demand, and shortage events.',
      category: 'Ontology',
      src: 'https://1drv.ms/v/c/4673b287399127d4/IQDdRsI2DMAAR7c93slkDaq3ATl-gir-r_6HTpdtNzdMHtY?e=u1tZsM',
      mediaPath: '/showcase-media/fabric-iq-ontology',
      poster: `${SHOWCASE_ASSETS}/ontology-overview.png`
    },
    {
      sequence: '04',
      title: 'ML Algorithms Deep Dive',
      description:
        'Review demand forecasting, shortage-risk classification, and action recommendation with Fabric Spark and SynapseML LightGBM.',
      category: 'Machine learning',
      src: 'https://1drv.ms/v/c/4673b287399127d4/IQAqnV510hZFSIfadk20E9nUAcarb-BvMMudFbONGwM5_FM?e=DdzESB',
      mediaPath: '/showcase-media/ml-algorithms',
      poster: `${SHOWCASE_ASSETS}/ml-algorithms.png`
    },
    {
      sequence: '05',
      title: 'Business Operations Dashboards and Reports',
      description:
        'Tour the executive cockpit, at-risk parts, severity and plant views, supplier health, predictions, and the feedback cycle.',
      category: 'Operations',
      src: 'https://1drv.ms/v/c/4673b287399127d4/IQC9c-Sd95JwQ5aGxGO59RNuAXNRLlVvdjEi8k2PGcSv5GY?e=5C9hds',
      mediaPath: '/showcase-media/business-operations',
      poster: `${SHOWCASE_ASSETS}/operations-dashboard.png`
    },
    {
      sequence: '06',
      title: 'Business Operations AI Assistants',
      description:
        'See grounded data questions, recommendation explanations, orchestration, reusable prompts, response charts, and feedback.',
      category: 'AI assistants',
      src: 'https://1drv.ms/v/c/4673b287399127d4/IQBvYxrYreY8QrXqWod_Il1TARzApnoJakz_fat9K4zvSm4?e=O1d4Gj',
      mediaPath: '/showcase-media/ai-assistants',
      poster: `${SHOWCASE_ASSETS}/ai-assistants.png`
    },
    {
      sequence: '07',
      title: 'Admin and IT Operations',
      description:
        'Inspect ingestion, feature engineering, model training, performance, drift, prediction outputs, and platform controls.',
      category: 'Administration',
      src: 'https://1drv.ms/v/c/4673b287399127d4/IQBZ6S17GP8HQ5vW3PWkLwFXAQuwbKL1GoCAPt6NtoCIk3g?e=iDK3NZ',
      mediaPath: '/showcase-media/admin-operations',
      poster: `${SHOWCASE_ASSETS}/admin-operations.png`
    },
    {
      sequence: '08',
      title: 'System Design and Documentation',
      description:
        'Browse the in-app architecture, dataflow, model catalog, OneLake tables, deployment URLs, and ontology explorer.',
      category: 'Documentation',
      src: 'https://1drv.ms/v/c/4673b287399127d4/IQD11R0OHtP0Rqt378p3wPFzATjISyvAAFFNcJzePjdhjhw?e=K6G1qC',
      mediaPath: '/showcase-media/system-documentation',
      poster: `${SHOWCASE_ASSETS}/system-design.png`
    },
    {
      sequence: '09',
      title: 'Fabric Data Agent and Operations Agent',
      description:
        'Follow the always-on agent from governed signals to daily briefs, Teams adaptive cards, email, API actions, and human feedback.',
      category: 'Agentic operations',
      src: 'https://1drv.ms/v/c/4673b287399127d4/IQBXC3jSVzxYT4mpnFYTWHDMART05_6OONsDzGR_1Og0giw?e=hPYqv5',
      mediaPath: '/showcase-media/fabric-agents',
      poster: `${SHOWCASE_ASSETS}/operations-agent.png`
    }
  ];

  readonly features: ReadonlyArray<FeatureItem> = [
    {
      icon: 'layers-outline',
      title: 'Unified Fabric data foundation',
      description: 'OneLake, Lakehouses, pipelines, and Spark notebooks keep operational data, features, and model outputs together.'
    },
    {
      icon: 'cube-outline',
      title: 'Fabric IQ Ontology',
      description: 'Business entities and relationships give people and agents a governed supply-chain vocabulary.'
    },
    {
      icon: 'analytics-outline',
      title: 'Shortage risk classification',
      description: 'A calibrated classifier prioritizes each open shortage with an at-risk probability and operating band.'
    },
    {
      icon: 'bar-chart-outline',
      title: 'Demand forecasting',
      description: 'Plant-level forecasts combine rolling demand, cover, lead-time variance, and lagged shortage signals.'
    },
    {
      icon: 'bulb-outline',
      title: 'Action recommendation',
      description: 'A prescriptive model ranks four mitigation paths with confidence, rationale, and expected impact.'
    },
    {
      icon: 'pulse-outline',
      title: 'Operations cockpit',
      description: 'Leadership and planners scan shortage trends, severity, plants, suppliers, at-risk parts, and action queues.'
    },
    {
      icon: 'chatbubbles-outline',
      title: 'Grounded AI assistants',
      description: 'Fabric Data Agent and Foundry assistants answer questions and explain recommendations from governed data.'
    },
    {
      icon: 'sparkles-outline',
      title: 'Always-on Operations Agent',
      description: 'Twelve operational rules evaluate live predictions on a five-minute cadence and route the right response.'
    },
    {
      icon: 'git-network-outline',
      title: 'Connected action surface',
      description: 'Signals can reach the teams and systems already used to clear shortages.',
      connectors: [
        { label: 'Microsoft Fabric', icon: 'layers-outline' },
        { label: 'Azure AI Foundry', icon: 'sparkles-outline' },
        { label: 'Microsoft Teams', icon: 'people-outline' },
        { label: 'Email', icon: 'mail-outline' },
        { label: 'Planning systems', icon: 'git-network-outline' },
        { label: 'ERP systems', icon: 'server-outline' },
        { label: 'HTTP APIs', icon: 'cloud-outline' }
      ]
    },
    {
      icon: 'refresh-outline',
      title: 'Human feedback loop',
      description: 'Planner approvals, rejections, and comments flow back into evaluation and future model redesign.'
    },
    {
      icon: 'shield-checkmark-outline',
      title: 'Identity and governance',
      description: 'Entra ID, section-aware access, audit data, and grounded agent tools preserve operational accountability.'
    },
    {
      icon: 'server-outline',
      title: 'Admin and MLOps controls',
      description: 'Operators monitor ingestion, feature selection, training, model metrics, drift, and prediction health.'
    }
  ];

  readonly architectureDiagrams: ReadonlyArray<ArchitectureDiagram> = [
    {
      title: 'End-to-end solution architecture',
      description:
        'Operational source data lands in Fabric, becomes a governed semantic and predictive layer, and reaches planners through reports, agents, and the web application.',
      src: `${SHOWCASE_ASSETS}/architecture.png`,
      alt: 'End-to-end Fabric IQ Parts Shortages solution architecture'
    },
    {
      title: 'Fabric IQ Ontology',
      description:
        'Parts, suppliers, plants, demand, purchase orders, configurations, predictions, and shortage events become connected business objects for grounded reasoning.',
      src: `${SHOWCASE_ASSETS}/ontology-overview.png`,
      alt: 'Fabric IQ Parts Shortages ontology entities and relationships'
    },
    {
      title: 'Eight-week shortage wave',
      description:
        'The operating challenge begins with roughly 90,000 shortages and compresses into a small but urgent past-due tail through repeated manual intervention.',
      src: `${SHOWCASE_ASSETS}/business-problem.png`,
      alt: 'Parts shortage business problem over the eight weeks before launch'
    },
    {
      title: 'Planner-facing operations cockpit',
      description:
        'Business users move from executive KPIs to severity, supplier, plant, prediction, and recommended-action details without leaving one operating surface.',
      src: `${SHOWCASE_ASSETS}/operations-dashboard.png`,
      alt: 'Fabric IQ Parts Shortages business operations dashboard'
    },
    {
      title: 'Closed-loop agentic operations',
      description:
        'The Operations Agent detects conditions, routes Teams, email, and API actions, captures a human decision, and feeds the outcome back into learning.',
      src: `${SHOWCASE_ASSETS}/operations-agent.png`,
      alt: 'Fabric Operations Agent configured for parts shortage actions'
    }
  ];

  readonly intelligenceRows: ReadonlyArray<IntelligenceRow> = [
    {
      capability: 'Fabric IQ Ontology',
      grounding: 'OneLake supply-chain data',
      output: 'Governed entities and relationships',
      operationalUse: 'Shared business meaning for people and agents'
    },
    {
      capability: 'Demand Forecaster',
      grounding: 'Demand, cover, lead time, and lagged signals',
      output: 'Forward shortage-rate forecast',
      operationalUse: 'Early warning before production impact'
    },
    {
      capability: 'Risk Classifier',
      grounding: 'Open shortage and supplier context',
      output: 'At-risk probability and severity band',
      operationalUse: 'Prioritized daily triage'
    },
    {
      capability: 'Action Recommender',
      grounding: 'Part, plant, supplier, and shortage context',
      output: 'Path A-D, confidence, and expected impact',
      operationalUse: 'Ranked action queue with rationale'
    },
    {
      capability: 'Fabric Data Agent',
      grounding: 'Ontology-bound governed data',
      output: 'Natural-language answers and evidence',
      operationalUse: 'Planner investigation and drill-through'
    },
    {
      capability: 'Operations Agent',
      grounding: 'Predictions, ontology, and 12 operating rules',
      output: 'Teams, email, and API actions',
      operationalUse: 'Always-on detection and routing'
    }
  ];

  constructor() {
    registerShowcaseIcons();
  }

  setTab(tab: ShowcaseTab): void {
    this.activeTab.set(tab);
  }

  setValueScenario(scenarioId: ValueScenarioId): void {
    if (this.valueScenarios.some((scenario) => scenario.id === scenarioId)) {
      this.selectedValueScenarioId.set(scenarioId);
    }
  }

  selectVideo(index: number): void {
    if (index < 0 || index >= this.videos.length) {
      return;
    }
    this.selectedVideoIndex.set(index);
    this.videoStarted.set(false);
    this.videoPlaybackFailed.set(false);
  }

  playSelectedVideo(): void {
    this.videoPlaybackFailed.set(false);
    this.videoStarted.set(true);
  }

  handleVideoPlaybackError(): void {
    this.videoPlaybackFailed.set(true);
  }

  async enterFullscreen(): Promise<void> {
    await this.videoFrame?.nativeElement.requestFullscreen?.();
  }
}