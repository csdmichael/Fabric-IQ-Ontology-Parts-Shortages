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
  ActionMixQueueRow,
  IntegrationDataService
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-shortages-action-queue-page',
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
  templateUrl: './shortages-action-queue.page.html',
  styleUrls: ['./shortages-action-queue.page.scss', '../_shared/shortages-shared.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ShortagesActionQueuePage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  protected actionMix: ReadonlyArray<ActionMixQueueRow> = [];
  protected loadError: string | null = null;
  protected isLoading = true;
  protected readonly lastRefresh: string = new Date().toLocaleString();
  protected descExpanded = false;
  @ViewChild('actionCanvas') private actionCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('throughputCanvas') private throughputCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    try {
      this.actionMix = await this.integrationService.getActionMixQueue();
    } catch (err) {
      this.loadError = `Failed to load action queue mix: ${(err as Error).message}`;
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

  protected get totalQueued(): number {
    return this.actionMix.reduce((acc, r) => acc + r.queued, 0);
  }

  protected get totalApproved7d(): number {
    return this.actionMix.reduce((acc, r) => acc + r.approved7d, 0);
  }

  protected get totalRejected7d(): number {
    return this.actionMix.reduce((acc, r) => acc + r.rejected7d, 0);
  }

  protected get avgSuccessRate(): number {
    if (this.actionMix.length === 0) {
      return 0;
    }
    return this.actionMix.reduce((acc, r) => acc + r.successRate, 0) / this.actionMix.length;
  }

  protected get avgCycleHours(): number {
    if (this.actionMix.length === 0) {
      return 0;
    }
    return this.actionMix.reduce((acc, r) => acc + r.avgCycleHours, 0) / this.actionMix.length;
  }

  protected successTone(rate: number): 'success' | 'warning' | 'danger' {
    if (rate >= 0.8) {
      return 'success';
    }
    if (rate >= 0.6) {
      return 'warning';
    }
    return 'danger';
  }

  protected trackByAction(_index: number, value: ActionMixQueueRow): string {
    return value.path;
  }

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
    this.renderMixDonut();
    this.renderThroughputBar();
  }

  private renderMixDonut(): void {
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
            backgroundColor: ['#0e7879', '#b75d2a', '#5e6e9b', '#d6a824', '#7c3aed', '#10b981'],
            borderColor: '#ffffff',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '58%',
        plugins: {
          legend: { position: 'bottom', labels: { font: { size: 11 } } },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const row = this.actionMix[ctx.dataIndex];
                return ` ${row.path}: queued=${row.queued}, success=${this.percent(row.successRate)}`;
              }
            }
          }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderThroughputBar(): void {
    const canvas = this.throughputCanvas?.nativeElement;
    if (!canvas || this.actionMix.length === 0) {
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
            backgroundColor: 'rgba(245, 158, 11, 0.85)'
          },
          {
            label: 'Approved 7d',
            data: this.actionMix.map((row) => row.approved7d),
            backgroundColor: 'rgba(16, 185, 129, 0.85)'
          },
          {
            label: 'Rejected 7d',
            data: this.actionMix.map((row) => row.rejected7d),
            backgroundColor: 'rgba(183, 50, 46, 0.75)'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { font: { size: 11 } } } },
        scales: {
          x: { ticks: { font: { size: 10 } } },
          y: { beginAtZero: true, ticks: { font: { size: 10 } } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }
}
