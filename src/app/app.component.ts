import { ChangeDetectionStrategy, Component } from '@angular/core';
import { RouterLink, RouterLinkActive } from '@angular/router';
import {
  IonApp,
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
  mapOutline,
  peopleOutline,
  pulseOutline,
  serverOutline,
  shieldCheckmarkOutline,
  sparklesOutline
} from 'ionicons/icons';

interface NavSection {
  readonly title: string;
  readonly items: ReadonlyArray<NavItem>;
}

interface NavItem {
  readonly label: string;
  readonly path: string;
  readonly icon: string;
}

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
    IonFooter
  ],
  templateUrl: './app.component.html',
  styleUrl: './app.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AppComponent {
  protected readonly navSections: ReadonlyArray<NavSection> = [
    {
      title: 'Solution Overview',
      items: [
        { label: 'Home & Architecture', path: '/home', icon: 'home-outline' },
        { label: 'Shortages Operations Cockpit', path: '/shortages-cockpit', icon: 'pulse-outline' }
      ]
    },
    {
      title: 'End-to-End Pipeline',
      items: [
        { label: 'Data Ingestion', path: '/data-ingestion', icon: 'server-outline' },
        { label: 'Feature Engineering', path: '/feature-engineering', icon: 'bar-chart-outline' },
        { label: 'Model Training', path: '/model-training', icon: 'flask-outline' },
        { label: 'ML Performance & Efficiency', path: '/ml-performance', icon: 'analytics-outline' },
        { label: 'Predictions & Insights', path: '/predictions-insights', icon: 'bulb-outline' },
        { label: 'Agent Orchestration', path: '/agent-orchestration', icon: 'git-network-outline' },
        { label: 'Visualization Layer', path: '/visualization-layer', icon: 'grid-outline' },
        { label: 'Feedback & Learning', path: '/feedback-learning', icon: 'infinite-outline' }
      ]
    },
    {
      title: 'Reports and Dashboards',
      items: [
        { label: 'Power BI Reports', path: '/powerbi-reports', icon: 'pie-chart-outline' },
        { label: 'Power BI Dashboards', path: '/powerbi-reports', icon: 'analytics-sharp' },
        { label: 'Legacy Shortage Cockpit', path: '/dashboard', icon: 'map-outline' }
      ]
    },
    {
      title: 'Data Sources',
      items: [
        { label: 'OneLake Tables', path: '/data-sources/onelake-tables', icon: 'layers-outline' },
        { label: 'Ontology Explorer', path: '/data-sources/ontology-explorer', icon: 'cube-outline' }
      ]
    },
    {
      title: 'AI Agents',
      items: [
        { label: 'Foundry Agent Layer', path: '/ai-agents', icon: 'shield-checkmark-outline' },
        { label: 'Agent Prompt Lab (50)', path: '/prompts', icon: 'sparkles-outline' },
        { label: 'Agent Packaging', path: '/packaging', icon: 'archive-outline' }
      ]
    }
  ];

  constructor() {
    addIcons({
      'analytics-sharp': analyticsSharp,
      'analytics-outline': analyticsOutline,
      'archive-outline': archiveOutline,
      'bar-chart-outline': barChartOutline,
      'bulb-outline': bulbOutline,
      'cube-outline': cubeOutline,
      'flask-outline': flaskOutline,
      'git-network-outline': gitNetworkOutline,
      'grid-outline': gridOutline,
      'home-outline': homeOutline,
      'infinite-outline': infiniteOutline,
      'layers-outline': layersOutline,
      'logo-github': logoGithub,
      'logo-linkedin': logoLinkedin,
      'map-outline': mapOutline,
      'people-outline': peopleOutline,
      'pulse-outline': pulseOutline,
      'pie-chart-outline': pieChartOutline,
      'server-outline': serverOutline,
      'shield-checkmark-outline': shieldCheckmarkOutline,
      'sparkles-outline': sparklesOutline
    });
  }
}
