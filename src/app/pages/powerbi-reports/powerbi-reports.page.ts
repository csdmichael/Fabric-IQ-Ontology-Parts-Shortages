import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject } from '@angular/core';
import { DomSanitizer, SafeResourceUrl } from '@angular/platform-browser';
import { ActivatedRoute } from '@angular/router';
import { IonButton, IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { AppConfigService } from '../../services/app-config.service';
import {
  FeedbackCyclePoint,
  IntegrationDataService,
  InsightPrediction,
  PowerBiAsset
} from '../../services/integration-data.service';
import { PartSelectionService } from '../../services/part-selection.service';

@Component({
  selector: 'app-powerbi-reports-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent, IonButton],
  templateUrl: './powerbi-reports.page.html',
  styleUrl: './powerbi-reports.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PowerBiReportsPage implements OnInit {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly partSelectionService: PartSelectionService = inject(PartSelectionService);
  private readonly configService: AppConfigService = inject(AppConfigService);
  private readonly route: ActivatedRoute = inject(ActivatedRoute);
  private readonly sanitizer: DomSanitizer = inject(DomSanitizer);

  protected assets: ReadonlyArray<PowerBiAsset> = [];
  protected selectedPart: string | null = null;
  protected predictions: ReadonlyArray<InsightPrediction> = [];
  protected feedbackPoints: ReadonlyArray<FeedbackCyclePoint> = [];

  async ngOnInit(): Promise<void> {
    const partFromRoute: string | null = this.route.snapshot.queryParamMap.get('part');
    this.selectedPart = partFromRoute || this.partSelectionService.selectedPart;

    if (this.selectedPart) {
      this.partSelectionService.setSelectedPart(this.selectedPart);
    }

    this.assets = await this.integrationService.getPowerBiAssets(this.selectedPart ?? undefined);
    this.predictions = await this.integrationService.getPredictionsInsights();
    this.feedbackPoints = await this.integrationService.getFeedbackLearning(this.selectedPart ?? undefined);
  }

  protected trustedEmbedUrl(url: string): SafeResourceUrl {
    return this.sanitizer.bypassSecurityTrustResourceUrl(this.getFilteredUrl(url));
  }

  protected openReportUrl(url: string): string {
    return this.getFilteredUrl(url);
  }

  private getFilteredUrl(url: string): string {
    const filterTable = this.configService.runtimeConfig.powerBi?.filterTable ?? 'shortages';
    const filterColumn = this.configService.runtimeConfig.powerBi?.filterColumn ?? 'partNumber';

    if (!this.selectedPart) {
      return url;
    }

    const filterExpression = `${filterTable}/${filterColumn} eq '${this.selectedPart.replace(/'/g, "''")}'`;
    const separator = url.includes('?') ? '&' : '?';
    return `${url}${separator}filter=${encodeURIComponent(filterExpression)}`;
  }
}
