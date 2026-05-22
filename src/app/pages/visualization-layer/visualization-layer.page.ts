import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonIcon, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { InsightPrediction, IntegrationDataService } from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-visualization-layer-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent, IonIcon, LoadingPanelComponent],
  templateUrl: './visualization-layer.page.html',
  styleUrl: './visualization-layer.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class VisualizationLayerPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly _exportIcons = registerExportChipIcons();

  @ViewChild('portfolioChart')
  private portfolioChartCanvas?: ElementRef<HTMLCanvasElement>;

  private portfolioChart: Chart | null = null;

  private predictions: ReadonlyArray<InsightPrediction> = [];
  protected isLoading = true;

  async ngOnInit(): Promise<void> {
    try {
      this.predictions = await this.integrationService.getPredictionsInsights();
    } finally {
      this.isLoading = false;
      this.renderChart();
    }
  }

  ngAfterViewInit(): void {
    this.renderChart();
  }

  private renderChart(): void {
    if (!this.portfolioChartCanvas) {
      return;
    }

    if (!this.predictions.length) {
      return;
    }

    this.portfolioChart?.destroy();
    this.portfolioChart = new Chart(this.portfolioChartCanvas.nativeElement, {
      type: 'radar',
      data: {
        labels: this.predictions.map((item) => item.partNumber),
        datasets: [
          {
            label: 'Risk Profile',
            data: this.predictions.map((item) => item.risk),
            borderColor: '#167a6f',
            backgroundColor: 'rgba(22, 122, 111, 0.2)'
          },
          {
            label: 'Forecast Profile',
            data: this.predictions.map((item) => item.forecastRate),
            borderColor: '#d56f3f',
            backgroundColor: 'rgba(213, 111, 63, 0.22)'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          r: {
            min: 0,
            max: 1
          }
        }
      }
    });
  }

  ngOnDestroy(): void {
    this.portfolioChart?.destroy();
  }
}
