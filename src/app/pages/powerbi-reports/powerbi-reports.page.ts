import { CommonModule } from '@angular/common';
import {
  AfterViewInit,
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  ElementRef,
  OnDestroy,
  OnInit,
  QueryList,
  ViewChildren,
  inject
} from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import {
  IonBadge,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardSubtitle,
  IonCardTitle,
  IonChip,
  IonContent,
  IonGrid,
  IonCol,
  IonRow
} from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { AppConfigService } from '../../services/app-config.service';
import {
  ActionMixQueueRow,
  FeedbackCyclePoint,
  IntegrationDataService,
  InsightPrediction,
  PowerBiAsset,
  ShortageByPlant,
  ShortageSeverityCount,
  ShortageTrendPoint
} from '../../services/integration-data.service';
import { PartSelectionService } from '../../services/part-selection.service';

Chart.register(...registerables);

interface AssetGroup {
  readonly label: string;
  readonly kind: 'report' | 'dashboard';
  readonly assets: ReadonlyArray<PowerBiAsset>;
}

@Component({
  selector: 'app-powerbi-reports-page',
  standalone: true,
  imports: [
    CommonModule,
    IonBadge,
    IonButton,
    IonCard,
    IonCardContent,
    IonCardHeader,
    IonCardSubtitle,
    IonCardTitle,
    IonChip,
    IonContent,
    IonGrid,
    IonRow,
    IonCol
  ],
  templateUrl: './powerbi-reports.page.html',
  styleUrl: './powerbi-reports.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PowerBiReportsPage implements OnInit, AfterViewInit, OnDestroy {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly partSelectionService: PartSelectionService = inject(PartSelectionService);
  private readonly configService: AppConfigService = inject(AppConfigService);
  private readonly route: ActivatedRoute = inject(ActivatedRoute);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);

  protected assets: ReadonlyArray<PowerBiAsset> = [];
  protected assetGroups: ReadonlyArray<AssetGroup> = [];
  protected selectedPart: string | null = null;
  protected predictions: ReadonlyArray<InsightPrediction> = [];
  protected feedbackPoints: ReadonlyArray<FeedbackCyclePoint> = [];
  protected severityRows: ReadonlyArray<ShortageSeverityCount> = [];
  protected plantRows: ReadonlyArray<ShortageByPlant> = [];
  protected trendRows: ReadonlyArray<ShortageTrendPoint> = [];
  protected actionMix: ReadonlyArray<ActionMixQueueRow> = [];
  protected loadError: string | null = null;
  protected readonly lastRefresh: string = new Date().toLocaleString();

  @ViewChildren('assetCanvas') private canvases?: QueryList<ElementRef<HTMLCanvasElement>>;
  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    const partFromRoute: string | null = this.route.snapshot.queryParamMap.get('part');
    this.selectedPart = partFromRoute || this.partSelectionService.selectedPart;
    if (this.selectedPart) {
      this.partSelectionService.setSelectedPart(this.selectedPart);
    }

    try {
      const [assets, predictions, feedback, severity, plants, trend, actions] = await Promise.all([
        this.integrationService.getPowerBiAssets(this.selectedPart ?? undefined),
        this.integrationService.getPredictionsInsights(),
        this.integrationService.getFeedbackLearning(this.selectedPart ?? undefined),
        this.integrationService.getShortageSeverity(),
        this.integrationService.getShortagesByPlant(),
        this.integrationService.getShortageTrend(),
        this.integrationService.getActionMixQueue()
      ]);
      this.assets = assets;
      this.predictions = predictions;
      this.feedbackPoints = feedback;
      this.severityRows = severity;
      this.plantRows = plants;
      this.trendRows = trend;
      this.actionMix = actions;
      this.assetGroups = this.groupAssets(assets);
    } catch (err) {
      this.loadError = `Failed to load Power BI catalog: ${(err as Error).message}`;
    } finally {
      this.changeDetectorRef.markForCheck();
      setTimeout(() => this.renderAllCharts(), 0);
    }
  }

  ngAfterViewInit(): void {
    this.canvases?.changes.subscribe(() => {
      setTimeout(() => this.renderAllCharts(), 0);
    });
  }

  ngOnDestroy(): void {
    this.destroyCharts();
  }

  protected openReportUrl(asset: PowerBiAsset): string {
    return this.getFilteredUrl(asset.embedUrl || 'https://app.powerbi.com/');
  }

  protected canvasId(asset: PowerBiAsset, index: number): string {
    return `pbi-preview-${index}`;
  }

  protected previewTitle(asset: PowerBiAsset): string {
    switch (asset.category) {
      case 'shortages-executive':
        return 'Inline preview: shortage trend, plant exposure, severity split';
      case 'feedback-spm':
        return 'Inline preview: feedback precision/recall + action mix outcomes';
      case 'ontology':
        return 'Inline preview: relationship graph summary';
      default:
        return 'Inline preview';
    }
  }

  protected metricChips(asset: PowerBiAsset): ReadonlyArray<{ label: string; value: string }> {
    if (asset.category === 'shortages-executive') {
      const open = this.trendRows.length > 0 ? this.trendRows[this.trendRows.length - 1].openShortages : 0;
      const atRisk = this.plantRows.reduce((acc, row) => acc + row.atRisk, 0);
      return [
        { label: 'Open shortages', value: String(open) },
        { label: 'At-risk parts', value: String(atRisk) },
        { label: 'Plants in scope', value: String(this.plantRows.length) }
      ];
    }
    if (asset.category === 'feedback-spm') {
      const latest = this.feedbackPoints.length > 0 ? this.feedbackPoints[this.feedbackPoints.length - 1] : null;
      const queued = this.actionMix.reduce((acc, row) => acc + row.queued, 0);
      return [
        { label: 'Precision', value: latest ? `${Math.round(latest.precision * 100)}%` : 'n/a' },
        { label: 'Recall', value: latest ? `${Math.round(latest.recall * 100)}%` : 'n/a' },
        { label: 'Queued actions', value: String(queued) }
      ];
    }
    if (asset.category === 'ontology') {
      const distinctSubjects = new Set<string>();
      return [
        { label: 'Predictions tracked', value: String(this.predictions.length) },
        { label: 'Feedback cycles', value: String(this.feedbackPoints.length) },
        { label: 'Subjects', value: String(distinctSubjects.size || this.predictions.length) }
      ];
    }
    return [];
  }

  private groupAssets(assets: ReadonlyArray<PowerBiAsset>): ReadonlyArray<AssetGroup> {
    const reports: PowerBiAsset[] = [];
    const dashboards: PowerBiAsset[] = [];
    for (const asset of assets) {
      if ((asset.kind ?? this.inferKind(asset)) === 'dashboard') {
        dashboards.push(asset);
      } else {
        reports.push(asset);
      }
    }
    const groups: AssetGroup[] = [];
    if (reports.length > 0) {
      groups.push({ label: 'Fabric Reports', kind: 'report', assets: reports });
    }
    if (dashboards.length > 0) {
      groups.push({ label: 'Fabric Dashboards', kind: 'dashboard', assets: dashboards });
    }
    return groups;
  }

  private inferKind(asset: PowerBiAsset): 'report' | 'dashboard' {
    return asset.title.toLowerCase().startsWith('dashboard') ? 'dashboard' : 'report';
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

  private destroyCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
  }

  private renderAllCharts(): void {
    this.destroyCharts();
    if (!this.canvases) {
      return;
    }
    const canvasList = this.canvases.toArray();
    let cursor = 0;
    for (const group of this.assetGroups) {
      for (const asset of group.assets) {
        const ref = canvasList[cursor];
        cursor += 1;
        if (!ref) {
          continue;
        }
        this.renderAssetChart(ref.nativeElement, asset);
      }
    }
  }

  private renderAssetChart(canvas: HTMLCanvasElement, asset: PowerBiAsset): void {
    const category = asset.category ?? 'shortages-executive';
    if (category === 'shortages-executive') {
      if (asset.kind === 'dashboard') {
        this.renderPlantBarChart(canvas);
      } else {
        this.renderTrendLineChart(canvas);
      }
      return;
    }
    if (category === 'feedback-spm') {
      if (asset.kind === 'dashboard') {
        this.renderActionMixChart(canvas);
      } else {
        this.renderFeedbackLineChart(canvas);
      }
      return;
    }
    if (category === 'ontology') {
      this.renderOntologyMixChart(canvas);
      return;
    }
    this.renderTrendLineChart(canvas);
  }

  private renderTrendLineChart(canvas: HTMLCanvasElement): void {
    if (this.trendRows.length === 0) {
      this.renderEmpty(canvas, 'Trend data not loaded');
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
            backgroundColor: 'rgba(14, 120, 121, 0.2)',
            fill: true,
            tension: 0.35,
            pointRadius: 3
          },
          {
            label: 'At-risk',
            data: this.trendRows.map((row) => row.atRisk),
            borderColor: '#f59e0b',
            backgroundColor: 'rgba(245, 158, 11, 0.15)',
            fill: false,
            tension: 0.35,
            pointRadius: 3
          },
          {
            label: 'Resolved',
            data: this.trendRows.map((row) => row.resolved),
            borderColor: '#10b981',
            backgroundColor: 'rgba(16, 185, 129, 0.15)',
            fill: false,
            tension: 0.35,
            pointRadius: 3
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { font: { size: 10 } } } },
        scales: {
          x: { ticks: { font: { size: 10 } } },
          y: { beginAtZero: true, ticks: { font: { size: 10 } } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderPlantBarChart(canvas: HTMLCanvasElement): void {
    if (this.plantRows.length === 0) {
      this.renderEmpty(canvas, 'Plant data not loaded');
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
            backgroundColor: 'rgba(14, 120, 121, 0.8)'
          },
          {
            label: 'At-risk',
            data: this.plantRows.map((row) => row.atRisk),
            backgroundColor: 'rgba(245, 158, 11, 0.8)'
          },
          {
            label: 'Resolved 7d',
            data: this.plantRows.map((row) => row.resolved7d),
            backgroundColor: 'rgba(16, 185, 129, 0.8)'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { font: { size: 10 } } } },
        scales: {
          x: { stacked: false, ticks: { font: { size: 10 } } },
          y: { beginAtZero: true, ticks: { font: { size: 10 } } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderFeedbackLineChart(canvas: HTMLCanvasElement): void {
    if (this.feedbackPoints.length === 0) {
      this.renderEmpty(canvas, 'Feedback data not loaded');
      return;
    }
    const chart = new Chart(canvas, {
      type: 'line',
      data: {
        labels: this.feedbackPoints.map((row) => row.week),
        datasets: [
          {
            label: 'Precision',
            data: this.feedbackPoints.map((row) => Number((row.precision * 100).toFixed(1))),
            borderColor: '#0e7879',
            backgroundColor: 'rgba(14, 120, 121, 0.18)',
            fill: true,
            tension: 0.3
          },
          {
            label: 'Recall',
            data: this.feedbackPoints.map((row) => Number((row.recall * 100).toFixed(1))),
            borderColor: '#7c3aed',
            backgroundColor: 'rgba(124, 58, 237, 0.15)',
            fill: false,
            tension: 0.3
          },
          {
            label: 'Approved %',
            data: this.feedbackPoints.map((row) => Number((row.approvedRate * 100).toFixed(1))),
            borderColor: '#f59e0b',
            backgroundColor: 'rgba(245, 158, 11, 0.15)',
            fill: false,
            tension: 0.3
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { font: { size: 10 } } } },
        scales: {
          x: { ticks: { font: { size: 10 } } },
          y: { beginAtZero: true, max: 100, ticks: { font: { size: 10 } } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderActionMixChart(canvas: HTMLCanvasElement): void {
    if (this.actionMix.length === 0) {
      this.renderEmpty(canvas, 'Action mix not loaded');
      return;
    }
    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: this.actionMix.map((row) => row.path),
        datasets: [
          {
            label: 'Queued',
            data: this.actionMix.map((row) => row.queued),
            backgroundColor: 'rgba(245, 158, 11, 0.8)'
          },
          {
            label: 'Approved 7d',
            data: this.actionMix.map((row) => row.approved7d),
            backgroundColor: 'rgba(16, 185, 129, 0.8)'
          },
          {
            label: 'Rejected 7d',
            data: this.actionMix.map((row) => row.rejected7d),
            backgroundColor: 'rgba(220, 38, 38, 0.7)'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { font: { size: 10 } } } },
        scales: {
          x: { ticks: { font: { size: 10 } } },
          y: { beginAtZero: true, ticks: { font: { size: 10 } } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderOntologyMixChart(canvas: HTMLCanvasElement): void {
    if (this.severityRows.length === 0) {
      this.renderEmpty(canvas, 'Severity mix not loaded');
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
        cutout: '60%',
        plugins: { legend: { position: 'bottom', labels: { font: { size: 10 } } } }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderEmpty(canvas: HTMLCanvasElement, message: string): void {
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      return;
    }
    const width = canvas.clientWidth || 300;
    const height = canvas.clientHeight || 180;
    canvas.width = width;
    canvas.height = height;
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = '#6b7280';
    ctx.font = '12px sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(message, width / 2, height / 2);
  }
}
