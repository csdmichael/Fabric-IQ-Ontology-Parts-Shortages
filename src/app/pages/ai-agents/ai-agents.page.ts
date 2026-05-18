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
import { constructOutline } from 'ionicons/icons';
import { AppConfigService } from '../../services/app-config.service';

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
    IonIcon
  ],
  templateUrl: './ai-agents.page.html',
  styleUrl: './ai-agents.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AiAgentsPage {
  private readonly configService: AppConfigService = inject(AppConfigService);

  protected readonly config = this.configService.runtimeConfig;

  protected readonly rbacRoles: ReadonlyArray<{ role: string; scope: string }> = [
    {
      role: 'Cognitive Services OpenAI User',
      scope: 'Azure AI Foundry resource scope'
    },
    {
      role: 'Reader',
      scope: 'Foundry project resource group scope'
    },
    {
      role: 'Fabric Workspace Contributor',
      scope: 'Fabric workspace with lakehouse, warehouse, semantic model, and feedback dataset access'
    }
  ];

  constructor() {
    addIcons({ 'construct-outline': constructOutline });
  }
}
