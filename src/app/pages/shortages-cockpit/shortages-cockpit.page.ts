import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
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
import { Chart, registerables } from 'chart.js';
import {
  IntegrationDataService,
  ShortageKpi,
  ShortageSeverityCount,
  ShortageTrendPoint
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-shortages-cockpit-page',
  standalone: true,
  imports: [
    CommonModule,
    RouterLink,
    IonBadge,
    IonCard,
    IonCardContent,
    IonCardHeader,
    IonCardTitle,
    IonCol,
    IonContent,
    IonGrid,
    IonIcon,
    IonRow,
    LoadingPanelComponent
  ],
  templateUrl: './shortages-cockpit.page.html',
  styleUrls: ['./shortages-cockpit.page.scss', '../_shared/shortages-shared.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ShortagesCockpitPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  protected kpis: ReadonlyArray<ShortageKpi> = [];
  protected severityRows: ReadonlyArray<ShortageSeverityCount> = [];
  protected trendRows: ReadonlyArray<ShortageTrendPoint> = [];
  protected loadError: string | null = null;
  protected isLoading = true;
  protected readonly lastRefresh: string = new Date().toLocaleString();
  protected descExpanded = false;

  @ViewChild('severityCanvas') private severityCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('trendCanvas') private trendCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    try {
      const [kpis, severity, trend] = await Promise.all([
        this.integrationService.getShortageKpis(),
        this.integrationService.getShortageSeverity(),
        this.integrationService.getShortageTrend()
      ]);
      this.kpis = kpis;
      this.severityRows = severity;
      this.trendRows = trend;
    } catch (err) {
      this.loadError = `Failed to load cockpit overview: ${(err as Error).message}`;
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

  protected formatKpi(value: ShortageKpi): string {
    switch (value.format) {
      case 'percent':
        return `${(value.value * 100).toFixed(1)}%`;
      case 'currency':
        return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(value.value);
      case 'decimal':
        return value.value.toFixed(1);
      case 'integer':
      default:
        return new Intl.NumberFormat('en-US').format(value.value);
    }
  }

  protected formatDelta(value: ShortageKpi): string {
    const sign = value.delta >= 0 ? '+' : '';
    if (value.format === 'percent') {
      return `${sign}${(value.delta * 100).toFixed(1)} pts`;
    }
    if (value.format === 'currency') {
      return `${sign}${new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(value.delta)}`;
    }
    if (value.format === 'decimal') {
      return `${sign}${value.delta.toFixed(1)}`;
    }
    return `${sign}${value.delta}`;
  }

  protected deltaTone(value: ShortageKpi): 'success' | 'danger' | 'medium' {
    if (value.delta === 0) {
      return 'medium';
    }
    const goingUp = value.delta > 0;
    if (value.polarity === 'good') {
      return goingUp ? 'success' : 'danger';
    }
    if (value.polarity === 'bad') {
      return goingUp ? 'danger' : 'success';
    }
    return 'medium';
  }

  protected percent(value: number): string {
    return `${(value * 100).toFixed(1)}%`;
  }

  protected currency(value: number): string {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(value);
  }

  protected trackByKpi(_index: number, value: ShortageKpi): string {
    return value.id;
  }

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];

    this.renderSeverityDonut();
    this.renderTrendChart();
  }

  private renderSeverityDonut(): void {
    const canvas = this.severityCanvas?.nativeElement;
    if (!canvas || this.severityRows.length === 0) {
      return;
    }
    const chart = new Chart(canvas, {
      type: 'doughnut',
      data: {
        labels: this.severityRows.map((row) => row.severity),
        datasets: [
          {
            data: this.severityRows.map((row) => row.count),
            backgroundColor: this.severityRows.map((row) => row.color),
            borderColor: '#ffffff',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '62%',
        plugins: {
          legend: { position: 'bottom', labels: { font: { size: 11 } } },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const row = this.severityRows[ctx.dataIndex];
                return ` ${row.severity}: ${row.count} (SLA ${row.slaHours}h)`;
              }
            }
          }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderTrendChart(): void {
    const canvas = this.trendCanvas?.nativeElement;
    if (!canvas || this.trendRows.length === 0) {
      return;
    }
    const labels = this.trendRows.map((row) => row.period);
    const chart = new Chart(canvas, {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'Open shortages',
            data: this.trendRows.map((row) => row.openShortages),
            borderColor: '#0e7879',
            backgroundColor: 'rgba(14, 120, 121, 0.18)',
            fill: true,
            tension: 0.3,
            pointRadius: 3
          },
          {
            label: 'At-risk (next 24h)',
            data: this.trendRows.map((row) => row.atRisk),
            borderColor: '#b75d2a',
            backgroundColor: 'transparent',
            tension: 0.3,
            pointRadius: 3
          },
          {
            label: 'Forecast (next period)',
            data: this.trendRows.map((row) => row.forecast),
            borderColor: '#5e6e9b',
            borderDash: [6, 4],
            backgroundColor: 'transparent',
            tension: 0.3,
            pointRadius: 0
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom' } },
        scales: {
          y: { beginAtZero: false, title: { display: true, text: 'Parts' } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }
}
