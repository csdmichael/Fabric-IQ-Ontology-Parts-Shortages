import { CommonModule } from '@angular/common';
import {
  AfterViewInit,
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  ElementRef,
  OnDestroy,
  OnInit,
  ViewChild,
  inject
} from '@angular/core';
import { RouterLink } from '@angular/router';
import {
  IonBadge,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonIcon,
  IonCol,
  IonContent,
  IonGrid,
  IonRow
} from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import {
  InsightPrediction,
  IntegrationDataService
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-powerbi-predictions-page',
  standalone: true,
  imports: [
    CommonModule,
    RouterLink,
    IonBadge,
    IonCard,
    IonCardContent,
    IonCardHeader,
    IonCardTitle,
    IonIcon,
    IonCol,
    IonContent,
    IonGrid,
    IonRow,
    LoadingPanelComponent
  ],
  templateUrl: './powerbi-predictions.page.html',
  styleUrls: ['./powerbi-predictions.page.scss', '../_shared/shortages-shared.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PowerBiPredictionsPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  protected predictions: ReadonlyArray<InsightPrediction> = [];
  protected loadError: string | null = null;
  protected isLoading = true;
  protected readonly lastRefresh: string = new Date().toLocaleString();
  protected descExpanded = false;
  @ViewChild('impactCanvas') private impactCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('recCanvas') private recCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    try {
      this.predictions = await this.integrationService.getPredictionsInsights();
    } catch (err) {
      this.loadError = `Failed to load predictions feed: ${(err as Error).message}`;
    } finally {
      this.isLoading = false;
      this.changeDetectorRef.markForCheck();
      setTimeout(() => this.renderCharts(), 0);
    }
  }

  ngAfterViewInit(): void {
    this.renderCharts();
  }

  ngOnDestroy(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
  }

  protected percent(value: number): string {
    return `${(value * 100).toFixed(1)}%`;
  }

  protected get highRiskCount(): number {
    return this.predictions.filter((p) => p.risk >= 0.8).length;
  }

  protected get avgImpactDays(): number {
    if (this.predictions.length === 0) {
      return 0;
    }
    return this.predictions.reduce((acc, p) => acc + p.impactDays, 0) / this.predictions.length;
  }

  protected get distinctRecommendations(): number {
    return new Set(this.predictions.map((p) => p.recommendation)).size;
  }

  protected riskTone(risk: number): 'success' | 'warning' | 'danger' {
    if (risk >= 0.8) {
      return 'danger';
    }
    if (risk >= 0.6) {
      return 'warning';
    }
    return 'success';
  }

  protected trackByPrediction(_index: number, value: InsightPrediction): string {
    return value.partNumber;
  }

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
    this.renderImpactBar();
    this.renderRecommendationDonut();
  }

  private renderImpactBar(): void {
    const canvas = this.impactCanvas?.nativeElement;
    if (!canvas || this.predictions.length === 0) {
      return;
    }
    const top = [...this.predictions].sort((a, b) => b.impactDays - a.impactDays).slice(0, 10);
    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: top.map((p) => p.partNumber),
        datasets: [
          {
            label: 'Impact (days)',
            data: top.map((p) => p.impactDays),
            backgroundColor: top.map((p) =>
              p.risk >= 0.8 ? '#b6322e' : p.risk >= 0.6 ? '#d6a824' : '#179a8c'
            ),
            borderRadius: 4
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
              label: (ctx) => {
                const p = top[ctx.dataIndex];
                return ` risk ${this.percent(p.risk)} · ${p.impactDays}d impact · ${p.recommendation}`;
              }
            }
          }
        },
        scales: { x: { beginAtZero: true, title: { display: true, text: 'Days at risk' } } }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderRecommendationDonut(): void {
    const canvas = this.recCanvas?.nativeElement;
    if (!canvas || this.predictions.length === 0) {
      return;
    }
    const map = new Map<string, number>();
    for (const p of this.predictions) {
      map.set(p.recommendation, (map.get(p.recommendation) ?? 0) + 1);
    }
    const labels = [...map.keys()];
    const data = [...map.values()];
    const palette = ['#0e7879', '#b75d2a', '#5e6e9b', '#d6a824', '#7c3aed', '#10b981', '#6366f1'];
    const chart = new Chart(canvas, {
      type: 'doughnut',
      data: {
        labels,
        datasets: [
          {
            data,
            backgroundColor: labels.map((_, i) => palette[i % palette.length]),
            borderColor: '#ffffff',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '58%',
        plugins: { legend: { position: 'bottom', labels: { font: { size: 11 } } } }
      }
    });
    this.chartRegistry.push(chart);
  }
}
