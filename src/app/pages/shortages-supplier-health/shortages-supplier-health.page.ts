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
  IonCol,
  IonContent,
  IonGrid,
  IonIcon,
  IonRow
} from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import {
  IntegrationDataService,
  LakehouseDateRange,
  SupplierHealthRow
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { DateRangePickerComponent, DateRangeValue } from '../_shared/date-range-picker.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-shortages-supplier-health-page',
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
    LoadingPanelComponent,
    DateRangePickerComponent
  ],
  templateUrl: './shortages-supplier-health.page.html',
  styleUrls: ['./shortages-supplier-health.page.scss', '../_shared/shortages-shared.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ShortagesSupplierHealthPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  protected suppliers: ReadonlyArray<SupplierHealthRow> = [];
  protected loadError: string | null = null;
  protected isLoading = true;
  protected lastRefresh: string = new Date().toLocaleString();
  protected descExpanded = false;
  /** Current date window for the 4-subquery supplier-health aggregation.
   *  ``null`` means no filter — the API runs against full history. Defaults
   *  to the last 30 days to keep the join cost bounded at 30M-row scale. */
  protected activeRange: LakehouseDateRange | null = null;
  @ViewChild('supplierCanvas') private supplierCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('riskMixCanvas') private riskMixCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    // Default to a 30-day lookback so the first paint of the supplier-health
    // page (which joins 4 sub-queries against the shortages table) stays
    // under the gateway timeout at production scale.
    const today = new Date();
    const past = new Date(today.getTime() - 30 * 24 * 60 * 60 * 1000);
    this.activeRange = {
      dateFrom: ShortagesSupplierHealthPage.toYyyymmdd(past),
      dateTo: ShortagesSupplierHealthPage.toYyyymmdd(today)
    };
    await this.loadSuppliers();
  }

  private async loadSuppliers(): Promise<void> {
    this.isLoading = true;
    this.loadError = null;
    this.changeDetectorRef.markForCheck();
    try {
      const range = this.activeRange ?? undefined;
      this.suppliers = await this.integrationService.getSupplierHealth(range);
      this.lastRefresh = new Date().toLocaleString();
    } catch (err) {
      this.loadError = `Failed to load supplier health: ${(err as Error).message}`;
    } finally {
      this.isLoading = false;
      this.changeDetectorRef.markForCheck();
      setTimeout(() => this.renderCharts(), 0);
    }
  }

  protected async onDateRangeApplied(value: DateRangeValue | null): Promise<void> {
    this.activeRange = value
      ? { dateFrom: value.dateFrom, dateTo: value.dateTo, dateColumn: 'shortdate' }
      : null;
    await this.loadSuppliers();
  }

  private static toYyyymmdd(d: Date): string {
    const y = d.getUTCFullYear();
    const m = String(d.getUTCMonth() + 1).padStart(2, '0');
    const day = String(d.getUTCDate()).padStart(2, '0');
    return `${y}${m}${day}`;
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

  protected get criticalCount(): number {
    return this.suppliers.filter((s) => s.riskBand === 'critical').length;
  }

  protected get watchCount(): number {
    return this.suppliers.filter((s) => s.riskBand === 'watch').length;
  }

  protected get healthyCount(): number {
    return this.suppliers.filter((s) => s.riskBand === 'healthy').length;
  }

  protected get avgOtd(): number {
    if (this.suppliers.length === 0) {
      return 0;
    }
    return this.suppliers.reduce((acc, s) => acc + s.otd, 0) / this.suppliers.length;
  }

  protected get totalOpenShortages(): number {
    return this.suppliers.reduce((acc, s) => acc + s.openShortages, 0);
  }

  protected trackBySupplier(_index: number, value: SupplierHealthRow): string {
    return value.supplier;
  }

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
    this.renderOtdBar();
    this.renderRiskMixDonut();
  }

  private renderOtdBar(): void {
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
                const sample = row.otdSampleSize ? ` (over ${row.otdSampleSize} PO lines)` : '';
                const codes = row.supplierCodesCount && row.supplierCodesCount > 1
                  ? ` · ${row.supplierCodesCount} supplier codes`
                  : '';
                return ` OTD ${(row.otd * 100).toFixed(1)}%${sample} · Quality ${(row.qualityScore * 100).toFixed(0)}% · ${row.openShortages} open · ${row.leadTimeDays}d lead${codes}`;
              }
            }
          }
        },
        scales: {
          x: { min: 0, max: 100, title: { display: true, text: 'OTD %' } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderRiskMixDonut(): void {
    const canvas = this.riskMixCanvas?.nativeElement;
    if (!canvas || this.suppliers.length === 0) {
      return;
    }
    const data = [
      { label: 'Healthy', count: this.healthyCount, color: '#179a8c' },
      { label: 'Watch', count: this.watchCount, color: '#d6a824' },
      { label: 'Critical', count: this.criticalCount, color: '#b6322e' }
    ];
    const chart = new Chart(canvas, {
      type: 'doughnut',
      data: {
        labels: data.map((d) => d.label),
        datasets: [
          {
            data: data.map((d) => d.count),
            backgroundColor: data.map((d) => d.color),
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
