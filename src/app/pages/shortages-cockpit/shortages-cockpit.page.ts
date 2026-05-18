import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import {
  IonBadge,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonCol,
  IonContent,
  IonGrid,
  IonRow
} from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import {
  ActionMixQueueRow,
  IntegrationDataService,
  PipelineHealthRow,
  ShortageByPlant,
  ShortageKpi,
  ShortageSeverityCount,
  ShortageTrendPoint,
  SupplierHealthRow,
  TopAtRiskPart
} from '../../services/integration-data.service';

Chart.register(...registerables);

@Component({
  selector: 'app-shortages-cockpit-page',
  standalone: true,
  imports: [
    CommonModule,
    IonBadge,
    IonCard,
    IonCardContent,
    IonCardHeader,
    IonCardTitle,
    IonCol,
    IonContent,
    IonGrid,
    IonRow
  ],
  templateUrl: './shortages-cockpit.page.html',
  styleUrl: './shortages-cockpit.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ShortagesCockpitPage implements OnInit, AfterViewInit, OnDestroy {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);

  protected kpis: ReadonlyArray<ShortageKpi> = [];
  protected severityRows: ReadonlyArray<ShortageSeverityCount> = [];
  protected plantRows: ReadonlyArray<ShortageByPlant> = [];
  protected trendRows: ReadonlyArray<ShortageTrendPoint> = [];
  protected topAtRisk: ReadonlyArray<TopAtRiskPart> = [];
  protected suppliers: ReadonlyArray<SupplierHealthRow> = [];
  protected actionMix: ReadonlyArray<ActionMixQueueRow> = [];
  protected pipeline: ReadonlyArray<PipelineHealthRow> = [];
  protected loadError: string | null = null;
  protected readonly lastRefresh: string = new Date().toLocaleString();

  @ViewChild('severityCanvas') private severityCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('trendCanvas') private trendCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('plantCanvas') private plantCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('actionCanvas') private actionCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('supplierCanvas') private supplierCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    try {
      const [kpis, severity, plants, trend, topAtRisk, suppliers, actionMix, pipeline] = await Promise.all([
        this.integrationService.getShortageKpis(),
        this.integrationService.getShortageSeverity(),
        this.integrationService.getShortagesByPlant(),
        this.integrationService.getShortageTrend(),
        this.integrationService.getTopAtRiskParts(),
        this.integrationService.getSupplierHealth(),
        this.integrationService.getActionMixQueue(),
        this.integrationService.getPipelineHealth()
      ]);

      this.kpis = kpis;
      this.severityRows = severity;
      this.plantRows = plants;
      this.trendRows = trend;
      this.topAtRisk = topAtRisk;
      this.suppliers = suppliers;
      this.actionMix = actionMix;
      this.pipeline = pipeline;
    } catch (err) {
      this.loadError = `Failed to load operations cockpit data: ${(err as Error).message}`;
    } finally {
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

  protected riskBandTone(band: string): 'success' | 'warning' | 'danger' | 'medium' {
    switch (band) {
      case 'healthy':
        return 'success';
      case 'watch':
        return 'warning';
      case 'critical':
        return 'danger';
      default:
        return 'medium';
    }
  }

  protected pipelineTone(status: string): 'success' | 'warning' | 'danger' | 'medium' {
    switch (status) {
      case 'healthy':
        return 'success';
      case 'degraded':
        return 'warning';
      case 'failed':
        return 'danger';
      default:
        return 'medium';
    }
  }

  protected riskTone(risk: number): 'danger' | 'warning' | 'medium' {
    if (risk >= 0.8) {
      return 'danger';
    }
    if (risk >= 0.6) {
      return 'warning';
    }
    return 'medium';
  }

  protected trackByKpi(_index: number, value: ShortageKpi): string {
    return value.id;
  }

  protected trackByPlant(_index: number, value: ShortageByPlant): string {
    return value.plant;
  }

  protected trackBySupplier(_index: number, value: SupplierHealthRow): string {
    return value.supplier;
  }

  protected trackByPart(_index: number, value: TopAtRiskPart): string {
    return value.partNumber;
  }

  protected trackByAction(_index: number, value: ActionMixQueueRow): string {
    return value.path;
  }

  protected trackByPipeline(_index: number, value: PipelineHealthRow): string {
    return value.stage;
  }

  protected formatTime(iso: string): string {
    try {
      return new Date(iso).toLocaleString();
    } catch {
      return iso;
    }
  }

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];

    this.renderSeverityDonut();
    this.renderTrendChart();
    this.renderPlantChart();
    this.renderActionChart();
    this.renderSupplierChart();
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

  private renderPlantChart(): void {
    const canvas = this.plantCanvas?.nativeElement;
    if (!canvas || this.plantRows.length === 0) {
      return;
    }
    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: this.plantRows.map((row) => row.plant),
        datasets: [
          {
            label: 'Open',
            data: this.plantRows.map((row) => row.open),
            backgroundColor: '#0e7879',
            stack: 'shortages'
          },
          {
            label: 'At-risk',
            data: this.plantRows.map((row) => row.atRisk),
            backgroundColor: '#b75d2a',
            stack: 'shortages'
          },
          {
            label: 'Resolved (7d)',
            data: this.plantRows.map((row) => row.resolved7d),
            backgroundColor: '#5e6e9b',
            stack: 'resolution'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        indexAxis: 'y',
        plugins: { legend: { position: 'bottom' } },
        scales: {
          x: { beginAtZero: true, title: { display: true, text: 'Parts' }, stacked: false },
          y: { stacked: false }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderActionChart(): void {
    const canvas = this.actionCanvas?.nativeElement;
    if (!canvas || this.actionMix.length === 0) {
      return;
    }
    const chart = new Chart(canvas, {
      type: 'doughnut',
      data: {
        labels: this.actionMix.map((row) => row.path),
        datasets: [
          {
            data: this.actionMix.map((row) => row.queued),
            backgroundColor: ['#0e7879', '#b75d2a', '#5e6e9b', '#d6a824'],
            borderColor: '#ffffff',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '55%',
        plugins: {
          legend: { position: 'bottom', labels: { font: { size: 11 } } },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const row = this.actionMix[ctx.dataIndex];
                return ` ${row.path}: queued=${row.queued}, success=${(row.successRate * 100).toFixed(0)}%`;
              }
            }
          }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderSupplierChart(): void {
    const canvas = this.supplierCanvas?.nativeElement;
    if (!canvas || this.suppliers.length === 0) {
      return;
    }
    const sorted = [...this.suppliers].sort((a, b) => b.openShortages - a.openShortages);
    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: sorted.map((row) => row.supplier),
        datasets: [
          {
            label: 'OTD %',
            data: sorted.map((row) => Math.round(row.otd * 1000) / 10),
            backgroundColor: sorted.map((row) =>
              row.riskBand === 'critical' ? '#b6322e' : row.riskBand === 'watch' ? '#d6a824' : '#179a8c'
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
                const row = sorted[ctx.dataIndex];
                return ` OTD ${(row.otd * 100).toFixed(1)}% · Quality ${(row.qualityScore * 100).toFixed(0)}% · ${row.openShortages} open · ${row.leadTimeDays}d lead`;
              }
            }
          }
        },
        scales: {
          x: { min: 80, max: 100, title: { display: true, text: 'OTD %' } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }
}
