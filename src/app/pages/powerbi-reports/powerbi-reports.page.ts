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
import { ActivatedRoute, RouterLink } from '@angular/router';
import {
  IonBadge,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardSubtitle,
  IonCardTitle,
  IonChip,
  IonIcon,
  IonContent,
  IonGrid,
  IonCol,
  IonRow
} from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { AppConfigService } from '../../services/app-config.service';
import {
  ActionMixQueueRow,
  IntegrationDataService,
  PowerBiAsset,
  ShortageByPlant,
  ShortageTrendPoint
} from '../../services/integration-data.service';
import { PartSelectionService } from '../../services/part-selection.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';
import {
  ExportTable,
  exportTableToExcel,
  exportTableToPdf,
  exportTableToWord
} from '../_shared/asset-export.util';

Chart.register(...registerables);

@Component({
  selector: 'app-powerbi-reports-page',
  standalone: true,
  imports: [
    CommonModule,
    RouterLink,
    IonBadge,
    IonButton,
    IonCard,
    IonCardContent,
    IonCardHeader,
    IonCardSubtitle,
    IonCardTitle,
    IonChip,
    IonIcon,
    IonContent,
    IonGrid,
    IonRow,
    IonCol,
    LoadingPanelComponent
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
  private readonly _exportIcons = registerExportChipIcons();

  protected assets: ReadonlyArray<PowerBiAsset> = [];
  protected criticalityRows: ReadonlyArray<{ partNumber: string; criticality: string; risk: number; recommendedPath: string }> = [];
  protected selectedPart: string | null = null;
  protected trendRows: ReadonlyArray<ShortageTrendPoint> = [];
  protected plantRows: ReadonlyArray<ShortageByPlant> = [];
  protected actionMix: ReadonlyArray<ActionMixQueueRow> = [];
  protected loadError: string | null = null;
  protected isLoading = true;
  protected readonly lastRefresh: string = new Date().toLocaleString();
  protected descExpanded = false;

  @ViewChildren('assetCanvas') private canvases?: QueryList<ElementRef<HTMLCanvasElement>>;
  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    const partFromRoute: string | null = this.route.snapshot.queryParamMap.get('part');
    this.selectedPart = partFromRoute || this.partSelectionService.selectedPart;
    if (this.selectedPart) {
      this.partSelectionService.setSelectedPart(this.selectedPart);
    }
    try {
      const [assets, trend, plants, actions] = await Promise.all([
        this.integrationService.getPowerBiAssets(this.selectedPart ?? undefined),
        this.integrationService.getShortageTrend(),
        this.integrationService.getShortagesByPlant(),
        this.integrationService.getActionMixQueue()
      ]);
      this.assets = assets.filter((a) => (a.kind ?? this.inferKind(a)) === 'report');
      this.trendRows = trend;
      this.plantRows = plants;
      this.actionMix = actions;
      const predictions = await this.integrationService.getPredictionsInsights();
      this.criticalityRows = predictions
        .map((row) => ({
          partNumber: row.partNumber,
          risk: row.risk,
          criticality: this.criticalityBand(row.risk),
          recommendedPath: row.recommendation
        }))
        .sort((a, b) => b.risk - a.risk)
        .slice(0, 15);
    } catch (err) {
      this.loadError = `Failed to load Power BI reports: ${(err as Error).message}`;
    } finally {
      this.isLoading = false;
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

  protected previewTitle(asset: PowerBiAsset): string {
    switch (asset.category) {
      case 'shortages-criticality':
        return 'Inline preview: shortages by criticality with drill-through paths';
      case 'shortages-executive':
        return 'Inline preview: shortage trend (open vs at-risk)';
      case 'feedback-spm':
        return 'Inline preview: action queue mix';
      case 'ontology':
        return 'Inline preview: relationship summary';
      default:
        return 'Inline preview';
    }
  }

  protected metricChips(asset: PowerBiAsset): ReadonlyArray<{ label: string; value: string }> {
    if (asset.category === 'shortages-criticality') {
      const critical = this.criticalityRows.filter((row) => row.criticality === 'Critical').length;
      const high = this.criticalityRows.filter((row) => row.criticality === 'High').length;
      return [
        { label: 'Rows', value: String(this.criticalityRows.length) },
        { label: 'Critical', value: String(critical) },
        { label: 'High', value: String(high) }
      ];
    }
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
      const queued = this.actionMix.reduce((acc, row) => acc + row.queued, 0);
      return [
        { label: 'Action paths', value: String(this.actionMix.length) },
        { label: 'Queued actions', value: String(queued) }
      ];
    }
    return [];
  }

  protected trackByAsset(_index: number, asset: PowerBiAsset): string {
    return asset.title;
  }

  protected trackByCriticality(_index: number, row: { partNumber: string }): string {
    return row.partNumber;
  }

  protected shouldShowCriticalityDrill(asset: PowerBiAsset): boolean {
    return asset.category === 'shortages-criticality';
  }

  protected exportAsset(asset: PowerBiAsset, format: 'excel' | 'pdf' | 'word'): void {
    const table = this.buildExportTable(asset);
    switch (format) {
      case 'excel':
        exportTableToExcel(table);
        break;
      case 'word':
        exportTableToWord(table);
        break;
      case 'pdf':
        exportTableToPdf(table);
        break;
    }
  }

  private buildExportTable(asset: PowerBiAsset): ExportTable {
    const subtitle = `${asset.title} · generated ${new Date().toLocaleString()}${this.selectedPart ? ` · filtered to ${this.selectedPart}` : ''}`;
    if (asset.category === 'shortages-criticality') {
      return {
        title: asset.title,
        subtitle,
        headers: ['Part number', 'Criticality', 'Risk', 'Recommended path'],
        rows: this.criticalityRows.map((row) => [
          row.partNumber,
          row.criticality,
          this.riskPercent(row.risk),
          row.recommendedPath
        ])
      };
    }
    if (asset.category === 'shortages-executive') {
      return {
        title: asset.title,
        subtitle,
        headers: ['Period', 'Open shortages', 'At-risk'],
        rows: this.trendRows.map((row) => [row.period, row.openShortages, row.atRisk])
      };
    }
    if (asset.category === 'feedback-spm') {
      return {
        title: asset.title,
        subtitle,
        headers: ['Action path', 'Queued', 'Approved (7d)'],
        rows: this.actionMix.map((row) => [row.path, row.queued, row.approved7d])
      };
    }
    // Fallback: dump metric chips for asset categories without a primary table.
    return {
      title: asset.title,
      subtitle,
      headers: ['Metric', 'Value'],
      rows: this.metricChips(asset).map((chip) => [chip.label, chip.value])
    };
  }

  protected riskPercent(risk: number): string {
    return `${(risk * 100).toFixed(1)}%`;
  }

  private criticalityBand(risk: number): string {
    if (risk >= 0.85) {
      return 'Critical';
    }
    if (risk >= 0.7) {
      return 'High';
    }
    if (risk >= 0.5) {
      return 'Medium';
    }
    return 'Low';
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
    for (let i = 0; i < this.assets.length && i < canvasList.length; i++) {
      this.renderAssetChart(canvasList[i].nativeElement, this.assets[i]);
    }
  }

  private renderAssetChart(canvas: HTMLCanvasElement, asset: PowerBiAsset): void {
    const category = asset.category ?? 'shortages-executive';
    if (category === 'feedback-spm') {
      this.renderActionMixChart(canvas);
      return;
    }
    this.renderTrendLineChart(canvas);
  }

  private renderTrendLineChart(canvas: HTMLCanvasElement): void {
    if (this.trendRows.length === 0) {
      return;
    }
    const chart = new Chart(canvas, {
      type: 'line',
      data: {
        labels: this.trendRows.map((row) => row.period),
        datasets: [
          {
            label: 'Open shortages',
            data: this.trendRows.map((row) => row.openShortages),
            borderColor: '#0e7879',
            backgroundColor: 'rgba(14, 120, 121, 0.2)',
            fill: true,
            tension: 0.35
          },
          {
            label: 'At-risk',
            data: this.trendRows.map((row) => row.atRisk),
            borderColor: '#f59e0b',
            tension: 0.35
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { font: { size: 10 } } } }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderActionMixChart(canvas: HTMLCanvasElement): void {
    if (this.actionMix.length === 0) {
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
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { font: { size: 10 } } } },
        scales: { y: { beginAtZero: true, ticks: { font: { size: 10 } } } }
      }
    });
    this.chartRegistry.push(chart);
  }
}
