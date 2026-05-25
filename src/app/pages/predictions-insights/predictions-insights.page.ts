import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import { Router } from '@angular/router';
import { IonButton, IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonIcon, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { InsightPrediction, IntegrationDataService } from '../../services/integration-data.service';
import { PartSelectionService } from '../../services/part-selection.service';
import { ShortageInsightsService } from '../../services/shortage-insights.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-predictions-insights-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent, IonButton, IonIcon, LoadingPanelComponent],
  templateUrl: './predictions-insights.page.html',
  styleUrl: './predictions-insights.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PredictionsInsightsPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly shortageInsightsService: ShortageInsightsService = inject(ShortageInsightsService);
  private readonly partSelectionService: PartSelectionService = inject(PartSelectionService);
  private readonly router: Router = inject(Router);
  private readonly cdr: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  @ViewChild('predictionChart')
  private predictionChartCanvas?: ElementRef<HTMLCanvasElement>;

  private predictionChart: Chart | null = null;

  protected predictions: ReadonlyArray<InsightPrediction> = [];
  protected selectedPart: string | null = null;
  protected isLoading = true;

  async ngOnInit(): Promise<void> {
    try {
      const fromLakehouse: ReadonlyArray<InsightPrediction> = await this.integrationService.getPredictionsInsights();

      if (fromLakehouse.length > 0) {
        this.predictions = fromLakehouse;
      } else {
        const liveSignals = await this.integrationService.getShortageSignals();
        if (liveSignals.length > 0) {
          const evaluated = this.shortageInsightsService.evaluateSignals(liveSignals);
          this.predictions = evaluated.map((item) => ({
            partNumber: item.partNumber,
            risk: item.shortageProbability,
            forecastRate: Number((item.shortageProbability * 0.92).toFixed(2)),
            recommendation: item.recommendedPaths[0] ?? item.recommendedActions[0] ?? 'Review by planner',
            impactDays: Math.max(1, Math.round(item.shortageProbability * 14))
          }));
        }
      }

      this.selectedPart = this.predictions[0]?.partNumber ?? null;
      this.partSelectionService.setSelectedPart(this.selectedPart);
    } catch {
      // Service already reports availability errors; ensure UI exits loading state.
      this.predictions = [];
      this.selectedPart = null;
    } finally {
      this.isLoading = false;
      this.cdr.markForCheck();
      this.renderChart();
    }
  }

  ngAfterViewInit(): void {
    this.renderChart();
  }

  private renderChart(): void {
    if (!this.predictionChartCanvas) {
      return;
    }

    if (!this.predictions.length) {
      return;
    }

    this.predictionChart?.destroy();

    this.predictionChart = new Chart(this.predictionChartCanvas.nativeElement, {
      type: 'bar',
      data: {
        labels: this.predictions.map((item) => item.partNumber),
        datasets: [
          {
            label: 'Risk Probability',
            data: this.predictions.map((item) => item.risk),
            backgroundColor: '#c75a2d'
          },
          {
            label: 'Forecast Shortage Rate',
            data: this.predictions.map((item) => item.forecastRate),
            backgroundColor: '#17756f'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          y: {
            min: 0,
            max: 1
          }
        }
      }
    });
  }

  protected selectPart(partNumber: string): void {
    this.selectedPart = partNumber;
    this.partSelectionService.setSelectedPart(partNumber);
  }

  protected async openFeedback(partNumber: string): Promise<void> {
    this.selectPart(partNumber);
    await this.router.navigate(['/feedback-learning'], {
      queryParams: { part: partNumber }
    });
  }

  protected async openPowerBi(partNumber: string): Promise<void> {
    this.selectPart(partNumber);
    await this.router.navigate(['/powerbi-reports'], {
      queryParams: { part: partNumber }
    });
  }

  ngOnDestroy(): void {
    this.predictionChart?.destroy();
  }
}
