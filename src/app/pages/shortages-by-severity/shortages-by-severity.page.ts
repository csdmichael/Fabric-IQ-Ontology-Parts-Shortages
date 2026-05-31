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
  IonChip,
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
  ShortageBySeverityRow
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { DateRangePickerComponent, DateRangeValue } from '../_shared/date-range-picker.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

type SeverityFilter = 'all' | 'Critical' | 'High' | 'Medium' | 'Low';

interface SeverityBucket {
  readonly severity: string;
  readonly color: string;
  readonly count: number;
  readonly impactUsd: number;
}

@Component({
  selector: 'app-shortages-by-severity-page',
  standalone: true,
  imports: [
    CommonModule,
    RouterLink,
    IonBadge,
    IonCard,
    IonCardContent,
    IonCardHeader,
    IonCardTitle,
    IonChip,
    IonCol,
    IonContent,
    IonGrid,
    IonIcon,
    IonRow,
    LoadingPanelComponent,
    DateRangePickerComponent
  ],
  templateUrl: './shortages-by-severity.page.html',
  styleUrls: ['./shortages-by-severity.page.scss', '../_shared/shortages-shared.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ShortagesBySeverityPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  protected shortages: ReadonlyArray<ShortageBySeverityRow> = [];
  protected loadError: string | null = null;
  protected isLoading = true;
  protected lastRefresh: string = new Date().toLocaleString();
  protected descExpanded = false;
  protected severityFilter: SeverityFilter = 'all';
  protected selectedShortage: ShortageBySeverityRow | null = null;

  /** Current date window for the shortages list. ``null`` means no filter
   *  — the API returns the full TOP-500 across all history. Defaults to
   *  the last 30 days so the first load against a 30M-row table doesn't
   *  time out at the gateway. */
  protected activeRange: LakehouseDateRange | null = null;

  @ViewChild('severityChartCanvas') private severityChartCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  // Severity ordering for the table groupings — most-severe first
  private static readonly SEVERITY_ORDER: ReadonlyArray<string> = ['Critical', 'High', 'Medium', 'Low'];

  async ngOnInit(): Promise<void> {
    // Default to a 30-day lookback so the first paint of a 30M-row
    // shortages table stays under the gateway timeout. The picker surfaces
    // both bounds and lets the user widen or clear the window.
    const today = new Date();
    const past = new Date(today.getTime() - 30 * 24 * 60 * 60 * 1000);
    this.activeRange = {
      dateFrom: ShortagesBySeverityPage.toYyyymmdd(past),
      dateTo: ShortagesBySeverityPage.toYyyymmdd(today)
    };
    await this.loadShortages();
  }

  private async loadShortages(): Promise<void> {
    this.isLoading = true;
    this.loadError = null;
    this.changeDetectorRef.markForCheck();
    try {
      const range = this.activeRange ?? undefined;
      this.shortages = await this.integrationService.getShortagesBySeverity(range);
      // Auto-select the first row so the drill-through panel has content on load
      this.selectedShortage = this.shortages.length > 0 ? this.shortages[0] : null;
      this.lastRefresh = new Date().toLocaleString();
    } catch (err) {
      this.loadError = `Failed to load shortages by severity: ${(err as Error).message}`;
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
    await this.loadShortages();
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

  protected currency(value: number): string {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: 'USD',
      maximumFractionDigits: 0
    }).format(value);
  }

  protected percent(value: number): string {
    return `${(value * 100).toFixed(1)}%`;
  }

  protected severityTone(severity: string): 'danger' | 'warning' | 'medium' | 'success' {
    switch (severity) {
      case 'Critical':
        return 'danger';
      case 'High':
        return 'warning';
      case 'Medium':
        return 'medium';
      default:
        return 'success';
    }
  }

  protected urgencyLabel(daysUntilNeeded: number): string {
    if (daysUntilNeeded < 0) {
      return `Overdue ${Math.abs(daysUntilNeeded)}d`;
    }
    if (daysUntilNeeded === 0) {
      return 'Due today';
    }
    return `Due in ${daysUntilNeeded}d`;
  }

  protected urgencyTone(daysUntilNeeded: number): 'danger' | 'warning' | 'medium' | 'success' {
    if (daysUntilNeeded <= 0) {
      return 'danger';
    }
    if (daysUntilNeeded <= 7) {
      return 'warning';
    }
    if (daysUntilNeeded <= 21) {
      return 'medium';
    }
    return 'success';
  }

  protected get totalCount(): number {
    return this.shortages.length;
  }

  protected get openCount(): number {
    return this.shortages.filter((s) => s.isOpen).length;
  }

  protected get totalImpactUsd(): number {
    return this.shortages.reduce((acc, s) => acc + s.expectedImpactUsd, 0);
  }

  protected get severityBuckets(): ReadonlyArray<SeverityBucket> {
    const map = new Map<string, { count: number; impactUsd: number; color: string }>();
    for (const row of this.shortages) {
      const existing = map.get(row.severity);
      if (existing) {
        existing.count += 1;
        existing.impactUsd += row.expectedImpactUsd;
      } else {
        map.set(row.severity, {
          count: 1,
          impactUsd: row.expectedImpactUsd,
          color: row.severityColor
        });
      }
    }
    return ShortagesBySeverityPage.SEVERITY_ORDER.filter((s) => map.has(s)).map((severity) => {
      const v = map.get(severity)!;
      return {
        severity,
        color: v.color,
        count: v.count,
        impactUsd: v.impactUsd
      };
    });
  }

  protected countFor(severity: string): number {
    return this.shortages.filter((s) => s.severity === severity).length;
  }

  protected get filteredShortages(): ReadonlyArray<ShortageBySeverityRow> {
    if (this.severityFilter === 'all') {
      return this.shortages;
    }
    return this.shortages.filter((s) => s.severity === this.severityFilter);
  }

  protected setSeverityFilter(filter: SeverityFilter): void {
    this.severityFilter = filter;
    // Keep selectedShortage in view; if it isn't in the filtered set, pick the first
    if (
      this.selectedShortage &&
      this.severityFilter !== 'all' &&
      this.selectedShortage.severity !== this.severityFilter
    ) {
      const next = this.filteredShortages[0] ?? null;
      this.selectedShortage = next;
    }
    this.changeDetectorRef.markForCheck();
  }

  protected selectShortage(row: ShortageBySeverityRow): void {
    this.selectedShortage = row;
    this.changeDetectorRef.markForCheck();
  }

  protected isSelected(row: ShortageBySeverityRow): boolean {
    return this.selectedShortage?.shortageId === row.shortageId;
  }

  protected trackByShortage(_index: number, value: ShortageBySeverityRow): string {
    return value.shortageId;
  }

  protected recommendationSourceLabel(source: string): string {
    return source === 'ml' ? 'ML-derived' : 'Heuristic';
  }

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
    this.renderSeverityChart();
  }

  private renderSeverityChart(): void {
    const canvas = this.severityChartCanvas?.nativeElement;
    if (!canvas || this.shortages.length === 0) {
      return;
    }
    const buckets = this.severityBuckets;
    const chart = new Chart(canvas, {
      type: 'doughnut',
      data: {
        labels: buckets.map((b) => `${b.severity} (${b.count})`),
        datasets: [
          {
            data: buckets.map((b) => b.count),
            backgroundColor: buckets.map((b) => b.color),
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
                const bucket = buckets[ctx.dataIndex];
                return ` ${bucket.severity}: ${bucket.count} · ${this.currency(bucket.impactUsd)}`;
              }
            }
          }
        }
      }
    });
    this.chartRegistry.push(chart);
  }
}
