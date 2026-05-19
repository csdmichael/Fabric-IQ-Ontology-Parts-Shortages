import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { Router, RouterLink, RouterLinkActive } from '@angular/router';
import {
  IonApp,
  IonButton,
  IonChip,
  IonContent,
  IonFooter,
  IonHeader,
  IonIcon,
  IonItem,
  IonLabel,
  IonList,
  IonMenu,
  IonMenuButton,
  IonRouterOutlet,
  IonTitle,
  IonToolbar
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import {
  analyticsSharp,
  analyticsOutline,
  archiveOutline,
  barChartOutline,
  bulbOutline,
  chatbubblesOutline,
  cloudOutline,
  cubeOutline,
  gitNetworkOutline,
  gridOutline,
  homeOutline,
  infiniteOutline,
  flaskOutline,
  layersOutline,
  pieChartOutline,
  logoGithub,
  logoLinkedin,
  logOutOutline,
  peopleOutline,
  personCircleOutline,
  pulseOutline,
  serverOutline,
  shieldCheckmarkOutline,
  sparklesOutline
} from 'ionicons/icons';

import { AuthService } from './services/auth.service';
import { AppConfigService } from './services/app-config.service';

interface NavSection {
  readonly title: string;
  readonly items: ReadonlyArray<NavItem>;
}

interface NavItem {
  readonly label: string;
  readonly path: string;
  readonly icon: string;
}

type SiteMode = 'business' | 'docs' | 'admin';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [
    RouterLink,
    RouterLinkActive,
    IonApp,
    IonMenu,
    IonHeader,
    IonToolbar,
    IonTitle,
    IonContent,
    IonList,
    IonItem,
    IonLabel,
    IonIcon,
    IonRouterOutlet,
    IonMenuButton,
    IonFooter,
    IonChip,
    IonButton
  ],
  templateUrl: './app.component.html',
  styleUrl: './app.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AppComponent {
  private readonly authService = inject(AuthService);
  private readonly appConfigService = inject(AppConfigService);

  protected readonly currentUser = computed(() => this.authService.user());
  protected readonly isAuthenticated = computed(() => this.authService.isAuthenticated());
  protected get authEnabled(): boolean {
    try {
      return this.appConfigService.runtimeConfig.auth?.enabled ?? false;
    } catch {
      return false;
    }
  }

  protected onLogout(): void {
    this.authService.logout();
  }

  protected onLogin(): void {
    void this.router.navigate(['/login']);
  }

  private readonly businessNavSections: ReadonlyArray<NavSection> = [
    {
      title: 'Business & Operations',
      items: [
        { label: 'Shortages Cockpit', path: '/shortages-cockpit', icon: 'pulse-outline' },
        { label: 'Power BI Reports', path: '/powerbi-reports', icon: 'pie-chart-outline' },
        { label: 'Power BI Dashboards', path: '/powerbi-reports', icon: 'analytics-sharp' }
      ]
    },
    {
      title: 'AI Agents',
      items: [
        { label: 'Fabric Data Agent 🚧', path: '/fabric-data-agent', icon: 'cloud-outline' },
        { label: 'Recommendation Copilot 🚧', path: '/recommendation-copilot', icon: 'chatbubbles-outline' },
        { label: 'Foundry Orchestration Agent', path: '/ai-agents', icon: 'shield-checkmark-outline' },
        { label: 'Agent Prompt Lab (50)', path: '/prompts', icon: 'sparkles-outline' }
      ]
    },
    {
      title: 'Portals',
      items: [
        { label: 'System Design & Documentation', path: '/docs/home', icon: 'cube-outline' },
        { label: 'Admin Operations', path: '/admin/data-ingestion', icon: 'server-outline' }
      ]
    }
  ];

  private readonly docsNavSections: ReadonlyArray<NavSection> = [
    {
      title: 'System Design & Documentation',
      items: [
        { label: 'Home & Architecture', path: '/docs/home', icon: 'home-outline' },
        { label: 'OneLake Tables', path: '/docs/data-sources/onelake-tables', icon: 'layers-outline' },
        { label: 'Ontology Explorer', path: '/docs/data-sources/ontology-explorer', icon: 'cube-outline' }
      ]
    },
    {
      title: 'Portals',
      items: [
        { label: 'Business & Operations', path: '/shortages-cockpit', icon: 'pulse-outline' },
        { label: 'Admin Operations', path: '/admin/data-ingestion', icon: 'server-outline' }
      ]
    }
  ];

  private readonly adminNavSections: ReadonlyArray<NavSection> = [
    {
      title: 'Admin Operations',
      items: [
        { label: 'Data Ingestion', path: '/admin/data-ingestion', icon: 'server-outline' },
        { label: 'Feature Engineering', path: '/admin/feature-engineering', icon: 'bar-chart-outline' },
        { label: 'Model Training', path: '/admin/model-training', icon: 'flask-outline' },
        { label: 'ML Performance & Drift', path: '/admin/ml-performance', icon: 'analytics-outline' },
        { label: 'Predictions & Insights', path: '/admin/predictions-insights', icon: 'bulb-outline' },
        { label: 'Agent Orchestration', path: '/admin/agent-orchestration', icon: 'git-network-outline' },
        { label: 'Agent Packaging', path: '/admin/packaging', icon: 'archive-outline' },
        { label: 'Visualization Layer', path: '/admin/visualization-layer', icon: 'grid-outline' },
        { label: 'Feedback & Learning', path: '/admin/feedback-learning', icon: 'infinite-outline' }
      ]
    },
    {
      title: 'Portals',
      items: [
        { label: 'Business & Operations', path: '/shortages-cockpit', icon: 'pulse-outline' },
        { label: 'System Design & Documentation', path: '/docs/home', icon: 'cube-outline' }
      ]
    }
  ];

  protected get navSections(): ReadonlyArray<NavSection> {
    const siteMode = this.getSiteMode(this.router.url);
    if (siteMode === 'docs') {
      return this.docsNavSections;
    }
    if (siteMode === 'admin') {
      return this.adminNavSections;
    }
    return this.businessNavSections;
  }

  protected get portalTitle(): string {
    const siteMode = this.getSiteMode(this.router.url);
    if (siteMode === 'docs') {
      return 'System Design & Documentation';
    }
    if (siteMode === 'admin') {
      return 'Admin Operations';
    }
    return 'Operations IQ - Parts Shortage';
  }

  protected get portalSubtitle(): string {
    const siteMode = this.getSiteMode(this.router.url);
    if (siteMode === 'docs') {
      return 'Architecture, ontology, and machine learning design';
    }
    if (siteMode === 'admin') {
      return 'Model operations, pipeline runs, and reliability controls';
    }
    return 'Business Operations + Agentic Intelligence';
  }

  protected get topHeaderTitle(): string {
    const siteMode = this.getSiteMode(this.router.url);
    if (siteMode === 'docs') {
      return 'System Design & Documentation';
    }
    if (siteMode === 'admin') {
      return 'Admin Operations';
    }
    return 'Operations Shortage Intelligence';
  }

  constructor(private readonly router: Router) {
    addIcons({logoLinkedin,logoGithub,personCircleOutline,logOutOutline,'analyticsSharp':analyticsSharp,'analyticsOutline':analyticsOutline,'archiveOutline':archiveOutline,'barChartOutline':barChartOutline,'bulbOutline':bulbOutline,'chatbubblesOutline':chatbubblesOutline,'cloudOutline':cloudOutline,'cubeOutline':cubeOutline,'flaskOutline':flaskOutline,'gitNetworkOutline':gitNetworkOutline,'gridOutline':gridOutline,'homeOutline':homeOutline,'infiniteOutline':infiniteOutline,'layersOutline':layersOutline,'logoGithub':logoGithub,'logoLinkedin':logoLinkedin,'logOutOutline':logOutOutline,'peopleOutline':peopleOutline,'personCircleOutline':personCircleOutline,'pulseOutline':pulseOutline,'pieChartOutline':pieChartOutline,'serverOutline':serverOutline,'shieldCheckmarkOutline':shieldCheckmarkOutline,'sparklesOutline':sparklesOutline});
  }

  private getSiteMode(url: string): SiteMode {
    if (url.startsWith('/docs')) {
      return 'docs';
    }
    if (url.startsWith('/admin')) {
      return 'admin';
    }
    return 'business';
  }
}
