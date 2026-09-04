import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { NavigationEnd, Router, RouterLink, RouterLinkActive } from '@angular/router';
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
  chevronDownOutline,
  chevronForwardOutline,
  closeCircleOutline,
  cloudOutline,
  constructOutline,
  cubeOutline,
  documentOutline,
  documentTextOutline,
  gitBranchOutline,
  gitNetworkOutline,
  gridOutline,
  homeOutline,
  infiniteOutline,
  informationCircleOutline,
  flaskOutline,
  layersOutline,
  pieChartOutline,
  logoGithub,
  logoLinkedin,
  logOutOutline,
  newspaperOutline,
  peopleOutline,
  personCircleOutline,
  pulseOutline,
  searchOutline,
  serverOutline,
  shieldCheckmarkOutline,
  sparklesOutline,
  funnel,
  funnelOutline
} from 'ionicons/icons';

import { AuthService } from './services/auth.service';
import { AppConfigService } from './services/app-config.service';
import { SiteSection, UserManagementService } from './services/user-management.service';
import { FloatingChatComponent } from './components/floating-chat/floating-chat.component';
import { DataAvailabilityBannerComponent } from './components/data-availability-banner/data-availability-banner.component';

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
    IonButton,
    FloatingChatComponent,
    DataAvailabilityBannerComponent
  ],
  templateUrl: './app.component.html',
  styleUrl: './app.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AppComponent {
  private readonly authService = inject(AuthService);
  private readonly appConfigService = inject(AppConfigService);
  private readonly userMgmtService = inject(UserManagementService);

  protected readonly currentUser = computed(() => this.authService.user());
  protected readonly isAuthenticated = computed(() => this.authService.isAuthenticated());
  protected readonly currentRole = computed(() => this.userMgmtService.currentRole());
  protected readonly userSections = computed<ReadonlyArray<SiteSection>>(
    () => this.userMgmtService.currentSections()
  );
  protected readonly userRoleLabel = computed(() => {
    const role = this.currentRole();
    return role ? this.userMgmtService.getRoleLabel(role.role) : '';
  });
  protected get authEnabled(): boolean {
    try {
      return this.appConfigService.runtimeConfig.auth?.enabled ?? false;
    } catch {
      return false;
    }
  }

  /**
   * Footer/identity values read from app-config.json -> branding.technicalOwner.
   * Returns safe empty strings when config has not loaded yet so the template
   * can render without throwing.
   */
  protected get technicalOwner(): {
    footerText: string;
    linkedinUrl: string;
    githubUrl: string;
    showLinkedin: boolean;
    showGithub: boolean;
  } {
    try {
      const owner = this.appConfigService.branding.technicalOwner;
      return {
        footerText: owner.footerText || owner.name || '',
        linkedinUrl: owner.linkedinUrl || '',
        githubUrl: owner.githubUrl || '',
        showLinkedin: Boolean(owner.linkedinUrl),
        showGithub: Boolean(owner.githubUrl)
      };
    } catch {
      return { footerText: '', linkedinUrl: '', githubUrl: '', showLinkedin: false, showGithub: false };
    }
  }

  private readonly _currentUrl = signal(this.router.url);
  protected readonly showAppChrome = computed(() => !this.isShelllessRoute(this._currentUrl()));
  protected readonly showFloatingChat = computed(
    () => this.showAppChrome() && this.getSiteMode(this._currentUrl()) === 'business'
  );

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
        { label: 'Daily Brief', path: '/daily-brief', icon: 'newspaper-outline' },
        { label: 'Shortages Cockpit (overview)', path: '/shortages-cockpit', icon: 'pulse-outline' },
        { label: 'Top At-Risk Parts', path: '/shortages-top-at-risk', icon: 'warning-outline' },
        { label: 'Shortages by Severity', path: '/shortages-by-severity', icon: 'layers-outline' },
        { label: 'AI Action Queue', path: '/shortages-action-queue', icon: 'flash-outline' },
        { label: 'Shortages by Plant', path: '/shortages-by-plant', icon: 'business-outline' },
        { label: 'Supplier Health', path: '/shortages-supplier-health', icon: 'people-outline' }
      ]
    },
    {
      title: 'Ontology Graph Queries',
      items: [
        { label: 'Ontology Graph Queries', path: '/ontology-graph-queries', icon: 'cube-outline' },
        { label: 'Ontology Data Queries', path: '/ontology-data-queries', icon: 'analytics-outline' }
      ]
    },
    {
      title: 'Operational Insights',
      items: [
        { label: 'Operational Reports', path: '/powerbi-reports', icon: 'pie-chart-outline' },
        { label: 'Executive Dashboards', path: '/powerbi-dashboards', icon: 'analytics-sharp' },
        { label: 'Predictions & Recommendations', path: '/powerbi-predictions', icon: 'bulb-outline' },
        { label: 'Feedback Learning', path: '/powerbi-feedback', icon: 'infinite-outline' }
      ]
    },
    {
      title: 'AI Assistants',
      items: [
        { label: 'Operations Data Assistant 🚧', path: '/fabric-data-agent', icon: 'cloud-outline' },
        { label: 'Recommendation Copilot 🚧', path: '/recommendation-copilot', icon: 'chatbubbles-outline' },
        { label: 'Operations Orchestration Assistant', path: '/ai-agents', icon: 'shield-checkmark-outline' },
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
        { label: 'Feedback & Learning', path: '/admin/feedback-learning', icon: 'infinite-outline' },
        { label: 'Users', path: '/admin/users', icon: 'people-outline' },
        { label: 'Login Audit & Site Visits', path: '/admin/login-audit', icon: 'shield-checkmark-outline' },
        { label: 'OneLake Tables', path: '/admin/onelake-tables', icon: 'layers-outline' },
        { label: 'Data Explorer', path: '/admin/data-explorer', icon: 'git-network-outline' },
        { label: 'Cosmos DB Tables', path: '/admin/cosmos-tables', icon: 'cube-outline' }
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
    let sections: ReadonlyArray<NavSection>;
    if (siteMode === 'docs') {
      sections = this.docsNavSections;
    } else if (siteMode === 'admin') {
      sections = this.adminNavSections;
    } else {
      sections = this.businessNavSections;
    }
    return this.filterNavByRole(sections);
  }

  /**
   * Hide the Portals links for sections the user has no access to. When auth
   * is disabled OR the role lookup hasn't completed yet, show everything.
   */
  private filterNavByRole(sections: ReadonlyArray<NavSection>): ReadonlyArray<NavSection> {
    if (!this.authEnabled) {
      return sections;
    }
    const userSections = this.userSections();
    if (userSections.length === 0) {
      return sections;
    }
    return sections
      .map((section) => {
        const items = section.items.filter((item) => {
          const target = AppComponent.PATH_TO_REQUIRED_SECTION[item.path];
          return target ? userSections.includes(target) : true;
        });
        return { ...section, items } as NavSection;
      })
      .filter((section) => section.items.length > 0);
  }

  private static readonly PATH_TO_REQUIRED_SECTION: Record<string, SiteSection> = {
    '/shortages-cockpit': 'business',
    '/docs/home': 'docs',
    '/admin/data-ingestion': 'admin',
    '/admin/users': 'users_admin',
    '/admin/login-audit': 'users_admin',
    '/admin/onelake-tables': 'admin',
    '/admin/data-explorer': 'admin',
    '/admin/cosmos-tables': 'cosmos_admin'
  };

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
    addIcons({
      logoLinkedin,
      logoGithub,
      personCircleOutline,
      logOutOutline,
      analyticsSharp,
      analyticsOutline,
      archiveOutline,
      barChartOutline,
      bulbOutline,
      chatbubblesOutline,
      chevronDownOutline,
      chevronForwardOutline,
      closeCircleOutline,
      cloudOutline,
      constructOutline,
      cubeOutline,
      documentOutline,
      documentTextOutline,
      flaskOutline,
      gitBranchOutline,
      gitNetworkOutline,
      gridOutline,
      homeOutline,
      infiniteOutline,
      informationCircleOutline,
      layersOutline,
      newspaperOutline,
      peopleOutline,
      pulseOutline,
      pieChartOutline,
      searchOutline,
      serverOutline,
      shieldCheckmarkOutline,
      sparklesOutline,
      funnel,
      funnelOutline
    });

    // Refresh the user's role + accessible sections whenever the auth state changes.
    effect(() => {
      const authed = this.authService.isAuthenticated();
      if (authed) {
        void this.userMgmtService.refreshCurrentRole();
      } else {
        this.userMgmtService.clearCurrentRole();
      }
    });

    // If the user lands on a section they cannot access, bounce them to one they can.
    this.router.events.subscribe((event) => {
      if (event instanceof NavigationEnd) {
        this._currentUrl.set(event.urlAfterRedirects);
        this.enforceSectionAccess(event.urlAfterRedirects);
      }
    });
  }

  private enforceSectionAccess(url: string): void {
    if (this.isShowcaseRoute(url) || !this.authEnabled || !this.authService.isAuthenticated()) {
      return;
    }
    const sections = this.userSections();
    if (sections.length === 0) {
      return; // role hasn't loaded yet — role guard will catch it lazily
    }
    const mode = this.getSiteMode(url);
    if (sections.includes(mode)) {
      return;
    }
    if (sections.includes('business')) {
      void this.router.navigateByUrl('/shortages-cockpit');
    } else if (sections.includes('docs')) {
      void this.router.navigateByUrl('/docs/home');
    } else if (sections.includes('admin')) {
      void this.router.navigateByUrl('/admin/data-ingestion');
    }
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

  private isAuthRoute(url: string): boolean {
    return url.startsWith('/login') || url.startsWith('/auth/callback');
  }

  private isShowcaseRoute(url: string): boolean {
    return url.split(/[?#]/, 1)[0] === '/showcase';
  }

  private isShelllessRoute(url: string): boolean {
    return this.isAuthRoute(url) || this.isShowcaseRoute(url);
  }
}
