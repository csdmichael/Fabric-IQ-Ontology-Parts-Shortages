import { ChangeDetectionStrategy, Component } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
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
  analyticsOutline,
  archiveOutline,
  cubeOutline,
  flaskOutline,
  layersOutline,
  logoGithub,
  logoLinkedin,
  peopleOutline,
  serverOutline,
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
    RouterOutlet,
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
      title: 'Source Data',
      items: [
        { label: 'Plant & Inventory Signals', path: '/dashboard', icon: 'server-outline' },
        { label: 'Ontology Context', path: '/dashboard', icon: 'layers-outline' }
      ]
    },
    {
      title: 'Reports & Dashboards',
      items: [
        { label: 'Shortages Cockpit', path: '/dashboard', icon: 'analytics-outline' },
        { label: 'Scenario Intelligence', path: '/dashboard', icon: 'cube-outline' }
      ]
    },
    {
      title: 'AI Agents',
      items: [
        { label: 'Data Agent Prompts', path: '/prompts', icon: 'sparkles-outline' },
        { label: 'Agent Packaging', path: '/packaging', icon: 'archive-outline' },
        { label: 'SPM Feedback Loop', path: '/dashboard', icon: 'people-outline' }
      ]
    }
  ];

  constructor() {
    addIcons({
      'analytics-outline': analyticsOutline,
      'archive-outline': archiveOutline,
      'cube-outline': cubeOutline,
      'flask-outline': flaskOutline,
      'layers-outline': layersOutline,
      'logo-github': logoGithub,
      'logo-linkedin': logoLinkedin,
      'people-outline': peopleOutline,
      'server-outline': serverOutline,
      'sparkles-outline': sparklesOutline
    });
  }
}
