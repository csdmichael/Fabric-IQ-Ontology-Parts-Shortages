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
  ShortageSeverityCount
} from '../../services/integration-data.service';
import { PartSelectionService } from '../../services/part-selection.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-powerbi-dashboards-page',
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
  templateUrl: './powerbi-dashboards.page.html',
  styleUrls: ['./powerbi-dashboards.page.scss', '../powerbi-reports/powerbi-reports.page.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PowerBiDashboardsPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly partSelectionService: PartSelectionService = inject(PartSelectionService);
  private readonly configService: AppConfigService = inject(AppConfigService);
  private readonly route: ActivatedRoute = inject(ActivatedRoute);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  protected assets: ReadonlyArray<PowerBiAsset> = [];
  protected selectedPart: string | null = null;
  protected severityRows: ReadonlyArray<ShortageSeverityCount> = [];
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
      const [assets, severity, plants, actions] = await Promise.all([
        this.integrationService.getPowerBiAssets(this.selectedPart ?? undefined),
        this.integrationService.getShortageSeverity(),
        this.integrationService.getShortagesByPlant(),
        this.integrationService.getActionMixQueue()
      ]);
      this.assets = assets.filter((a) => (a.kind ?? this.inferKind(a)) === 'dashboard');
      this.severityRows = severity;
      this.plantRows = plants;
      this.actionMix = actions;
    } catch (err) {
      this.loadError = `Failed to load Power BI dashboards: ${(err as Error).message}`;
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
      case 'shortages-executive':
        return 'Inline preview: plant exposure (open vs at-risk)';
      case 'feedback-spm':
        return 'Inline preview: AI action queue throughput';
      case 'ontology':
        return 'Inline preview: ontology relationship summary';
      default:
        return 'Inline preview';
    }
  }

  protected metricChips(asset: PowerBiAsset): ReadonlyArray<{ label: string; value: string }> {
    if (asset.category === 'shortages-executive') {
      const totalSeverity = this.severityRows.reduce((acc, row) => acc + row.count, 0);
      const atRisk = this.plantRows.reduce((acc, row) => acc + row.atRisk, 0);
      return [
        { label: 'Severity buckets', value: String(this.severityRows.length) },
        { label: 'Tracked shortages', value: String(totalSeverity) },
        { label: 'At-risk parts', value: String(atRisk) }
      ];
    }
    if (asset.category === 'feedback-spm') {
      const queued = this.actionMix.reduce((acc, row) => acc + row.queued, 0);
      const approved = this.actionMix.reduce((acc, row) => acc + row.approved7d, 0);
      return [
        { label: 'Action paths', value: String(this.actionMix.length) },
        { label: 'Queued', value: String(queued) },
        { label: 'Approved 7d', value: String(approved) }
      ];
    }
    return [];
  }

  protected trackByAsset(_index: number, asset: PowerBiAsset): string {
    return asset.title;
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
    if (category === 'shortages-executive') {
      this.renderPlantBarChart(canvas);
      return;
    }
    this.renderSeverityDonut(canvas);
  }

  private renderPlantBarChart(canvas: HTMLCanvasElement): void {
    if (this.plantRows.length === 0) {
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

  private renderSeverityDonut(canvas: HTMLCanvasElement): void {
    if (this.severityRows.length === 0) {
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
        cutout: '58%',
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
