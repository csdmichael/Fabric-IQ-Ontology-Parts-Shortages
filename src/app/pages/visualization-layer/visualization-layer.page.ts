import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonIcon, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import {
  ActionMixQueueRow,
  InsightPrediction,
  IntegrationDataService,
  ShortageByPlant,
  TopAtRiskPart
} from '../../services/integration-data.service';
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
  private readonly cdr: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  @ViewChild('portfolioChart')
  private portfolioChartCanvas?: ElementRef<HTMLCanvasElement>;

  @ViewChild('topRiskChart')
  private topRiskChartCanvas?: ElementRef<HTMLCanvasElement>;

  @ViewChild('actionMixChart')
  private actionMixChartCanvas?: ElementRef<HTMLCanvasElement>;

  @ViewChild('plantImpactChart')
  private plantImpactChartCanvas?: ElementRef<HTMLCanvasElement>;

  private portfolioChart: Chart | null = null;
  private topRiskChart: Chart | null = null;
  private actionMixChart: Chart | null = null;
  private plantImpactChart: Chart | null = null;

  private predictions: ReadonlyArray<InsightPrediction> = [];
  private topRiskParts: ReadonlyArray<TopAtRiskPart> = [];
  private actionMix: ReadonlyArray<ActionMixQueueRow> = [];
  private plantImpact: ReadonlyArray<ShortageByPlant> = [];

  protected isLoading = true;
  protected dataLoaded = false;

  async ngOnInit(): Promise<void> {
    const [predictions, topRiskParts, actionMix, plantImpact] = await Promise.all([
      this.safeFetch(() => this.integrationService.getPredictionsInsights(), []),
      this.safeFetch(() => this.integrationService.getTopAtRiskParts(), []),
      this.safeFetch(() => this.integrationService.getActionMixQueue(), []),
      this.safeFetch(() => this.integrationService.getShortagesByPlant(), [])
    ]);

    this.predictions = predictions;
    this.topRiskParts = topRiskParts;
    this.actionMix = actionMix;
    this.plantImpact = plantImpact;
    this.isLoading = false;
    this.dataLoaded = true;
    this.cdr.markForCheck();
    queueMicrotask(() => this.renderAll());
  }

  ngAfterViewInit(): void {
    if (this.dataLoaded) {
      this.renderAll();
    }
  }

  private async safeFetch<T>(fn: () => Promise<ReadonlyArray<T>>, fallback: ReadonlyArray<T>): Promise<ReadonlyArray<T>> {
    try {
      const value = await fn();
      return Array.isArray(value) ? value : fallback;
    } catch {
      return fallback;
    }
  }

  private renderAll(): void {
    this.renderPortfolioChart();
    this.renderTopRiskChart();
    this.renderActionMixChart();
    this.renderPlantImpactChart();
  }

  private renderPortfolioChart(): void {
    if (!this.portfolioChartCanvas || !this.predictions.length) {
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

  private renderTopRiskChart(): void {
    if (!this.topRiskChartCanvas || !this.topRiskParts.length) {
      return;
    }
    const top = [...this.topRiskParts]
      .sort((a, b) => (b.risk ?? 0) - (a.risk ?? 0))
      .slice(0, 10);

    this.topRiskChart?.destroy();
    this.topRiskChart = new Chart(this.topRiskChartCanvas.nativeElement, {
      type: 'bar',
      data: {
        labels: top.map((p) => p.partNumber),
        datasets: [
          {
            label: 'Risk Score',
            data: top.map((p) => Number((p.risk ?? 0).toFixed(3))),
            backgroundColor: 'rgba(196, 56, 56, 0.78)',
            borderColor: '#a32a2a',
            borderWidth: 1
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        indexAxis: 'y',
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              afterLabel: (ctx) => {
                const idx = ctx.dataIndex;
                const part = top[idx];
                if (!part) return '';
                return [
                  `Plant: ${part.plant}`,
                  `Supplier: ${part.supplier}`,
                  `Recommended: ${part.recommendedPath}`,
                  `Impact: $${Math.round(part.impactUsd ?? 0).toLocaleString()}`
                ];
              }
            }
          }
        },
        scales: {
          x: {
            min: 0,
            max: 1,
            title: { display: true, text: 'Risk Score (0–1)' }
          }
        }
      }
    });
  }

  private renderActionMixChart(): void {
    if (!this.actionMixChartCanvas || !this.actionMix.length) {
      return;
    }
    const palette = ['#167a6f', '#d56f3f', '#3b6db1', '#a47ec4', '#c4a738', '#5fa55a', '#c43838'];

    this.actionMixChart?.destroy();
    this.actionMixChart = new Chart(this.actionMixChartCanvas.nativeElement, {
      type: 'doughnut',
      data: {
        labels: this.actionMix.map((row) => row.path),
        datasets: [
          {
            label: 'Queued',
            data: this.actionMix.map((row) => row.queued ?? 0),
            backgroundColor: this.actionMix.map((_, i) => palette[i % palette.length]),
            borderColor: '#ffffff',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom' },
          tooltip: {
            callbacks: {
              afterLabel: (ctx) => {
                const row = this.actionMix[ctx.dataIndex];
                if (!row) return '';
                const successPct = Math.round((row.successRate ?? 0) * 100);
                return [
                  `Approved (7d): ${row.approved7d ?? 0}`,
                  `Rejected (7d): ${row.rejected7d ?? 0}`,
                  `Success rate: ${successPct}%`,
                  `Avg cycle: ${(row.avgCycleHours ?? 0).toFixed(1)}h`
                ];
              }
            }
          }
        }
      }
    });
  }

  private renderPlantImpactChart(): void {
    if (!this.plantImpactChartCanvas || !this.plantImpact.length) {
      return;
    }
    this.plantImpactChart?.destroy();
    this.plantImpactChart = new Chart(this.plantImpactChartCanvas.nativeElement, {
      type: 'bar',
      data: {
        labels: this.plantImpact.map((row) => row.plant),
        datasets: [
          {
            label: 'Open',
            data: this.plantImpact.map((row) => row.open ?? 0),
            backgroundColor: 'rgba(196, 56, 56, 0.85)'
          },
          {
            label: 'At Risk',
            data: this.plantImpact.map((row) => row.atRisk ?? 0),
            backgroundColor: 'rgba(213, 111, 63, 0.85)'
          },
          {
            label: 'Resolved (7d)',
            data: this.plantImpact.map((row) => row.resolved7d ?? 0),
            backgroundColor: 'rgba(22, 122, 111, 0.85)'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom' }
        },
        scales: {
          x: { stacked: false },
          y: { stacked: false, beginAtZero: true }
        }
      }
    });
  }

  ngOnDestroy(): void {
    this.portfolioChart?.destroy();
    this.topRiskChart?.destroy();
    this.actionMixChart?.destroy();
    this.plantImpactChart?.destroy();
  }
}
