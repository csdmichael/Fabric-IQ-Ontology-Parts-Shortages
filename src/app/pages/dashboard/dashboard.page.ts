import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  IonBadge,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardSubtitle,
  IonCardTitle,
  IonContent,
  IonGrid,
  IonInput,
  IonItem,
  IonLabel,
  IonList,
  IonRow,
  IonCol,
  IonSelect,
  IonSelectOption,
  IonTextarea
} from '@ionic/angular/standalone';
import {
  PartShortageSignal,
  ShortageInsightsService,
  ShortagePrediction,
  ShortageSeverity,
  SpmFeedback
} from '../../services/shortage-insights.service';
import { AppConfigService } from '../../services/app-config.service';
import { IntegrationDataService } from '../../services/integration-data.service';

@Component({
  selector: 'app-dashboard-page',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IonContent,
    IonGrid,
    IonRow,
    IonCol,
    IonCard,
    IonCardHeader,
    IonCardTitle,
    IonCardSubtitle,
    IonCardContent,
    IonList,
    IonItem,
    IonLabel,
    IonBadge,
    IonButton,
    IonInput,
    IonSelect,
    IonSelectOption,
    IonTextarea
  ],
  templateUrl: './dashboard.page.html',
  styleUrl: './dashboard.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class DashboardPage implements OnInit {
  private readonly shortageService: ShortageInsightsService = inject(ShortageInsightsService);
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly appConfig: AppConfigService = inject(AppConfigService);

  protected predictions: ReadonlyArray<ShortagePrediction> = [];
  protected recentFeedback: ReadonlyArray<SpmFeedback> = [];

  protected selectedPart: string | null = null;
  protected selectedPath: string | null = null;
  protected approvedBy: string = 'Supplier Business Manager';
  protected comments: string = '';

  protected readonly severityCount: Record<ShortageSeverity, number> = {
    critical: 0,
    high: 0,
    medium: 0,
    low: 0
  };

  protected readonly targetAccuracy: string = `${Math.round(this.appConfig.runtimeConfig.aiAgent.confidenceTarget * 100)}%`;
  protected readonly dataProvider: string = this.appConfig.runtimeConfig.integrations.provider.toUpperCase();

  async ngOnInit(): Promise<void> {
    const signals: ReadonlyArray<PartShortageSignal> = await this.integrationService.getShortageSignals();
    this.predictions = this.shortageService.evaluateSignals(signals);
    this.recentFeedback = this.shortageService.getFeedback();

    this.severityCount.critical = this.predictions.filter((item) => item.severity === 'critical').length;
    this.severityCount.high = this.predictions.filter((item) => item.severity === 'high').length;
    this.severityCount.medium = this.predictions.filter((item) => item.severity === 'medium').length;
    this.severityCount.low = this.predictions.filter((item) => item.severity === 'low').length;

    if (this.predictions.length > 0) {
      this.selectedPart = this.predictions[0].partNumber;
      this.selectedPath = this.predictions[0].recommendedPaths[0] ?? null;
    }
  }

  protected async saveFeedback(): Promise<void> {
    if (!this.selectedPart || !this.selectedPath) {
      return;
    }

    const feedback: SpmFeedback = {
      partNumber: this.selectedPart,
      approvedPath: this.selectedPath,
      comments: this.comments,
      approvedBy: this.approvedBy,
      approvedAtUtc: new Date().toISOString()
    };

    const submittedToApi: boolean = await this.integrationService.submitSpmFeedback(feedback);
    if (!submittedToApi) {
      this.shortageService.storeFeedback(feedback);
    }

    this.recentFeedback = this.shortageService.getFeedback();
    this.comments = '';
  }

  protected getBadgeColor(severity: ShortageSeverity): string {
    switch (severity) {
      case 'critical':
        return 'danger';
      case 'high':
        return 'warning';
      case 'medium':
        return 'primary';
      default:
        return 'success';
    }
  }

  protected getCurrentPaths(): ReadonlyArray<string> {
    const found: ShortagePrediction | undefined = this.predictions.find(
      (prediction) => prediction.partNumber === this.selectedPart
    );
    return found?.recommendedPaths ?? [];
  }
}
