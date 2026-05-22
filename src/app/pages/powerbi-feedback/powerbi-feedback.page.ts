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
  FeedbackCyclePoint,
  IntegrationDataService
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-powerbi-feedback-page',
  standalone: true,
  imports: [
    CommonModule,
    RouterLink,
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
  templateUrl: './powerbi-feedback.page.html',
  styleUrls: ['./powerbi-feedback.page.scss', '../_shared/shortages-shared.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PowerBiFeedbackPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  protected cycles: ReadonlyArray<FeedbackCyclePoint> = [];
  protected loadError: string | null = null;
  protected isLoading = true;
  protected readonly lastRefresh: string = new Date().toLocaleString();
  protected descExpanded = false;
  @ViewChild('feedbackCanvas') private feedbackCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    try {
      this.cycles = await this.integrationService.getFeedbackLearning();
    } catch (err) {
      this.loadError = `Failed to load feedback learning: ${(err as Error).message}`;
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

  protected get latestPrecision(): number {
    return this.cycles.length === 0 ? 0 : this.cycles[this.cycles.length - 1].precision;
  }

  protected get latestRecall(): number {
    return this.cycles.length === 0 ? 0 : this.cycles[this.cycles.length - 1].recall;
  }

  protected get latestApproved(): number {
    return this.cycles.length === 0 ? 0 : this.cycles[this.cycles.length - 1].approvedRate;
  }

  protected get precisionTrend(): string {
    if (this.cycles.length < 2) {
      return 'flat';
    }
    const last = this.cycles[this.cycles.length - 1].precision;
    const prev = this.cycles[this.cycles.length - 2].precision;
    if (last > prev) {
      return 'up';
    }
    if (last < prev) {
      return 'down';
    }
    return 'flat';
  }

  protected trackByWeek(_index: number, value: FeedbackCyclePoint): string {
    return value.week;
  }

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
    this.renderFeedbackLine();
  }

  private renderFeedbackLine(): void {
    const canvas = this.feedbackCanvas?.nativeElement;
    if (!canvas || this.cycles.length === 0) {
      return;
    }
    const chart = new Chart(canvas, {
      type: 'line',
      data: {
        labels: this.cycles.map((c) => c.week),
        datasets: [
          {
            label: 'Precision',
            data: this.cycles.map((c) => Math.round(c.precision * 1000) / 10),
            borderColor: '#0e7879',
            backgroundColor: 'rgba(14, 120, 121, 0.18)',
            fill: true,
            tension: 0.3,
            pointRadius: 3
          },
          {
            label: 'Recall',
            data: this.cycles.map((c) => Math.round(c.recall * 1000) / 10),
            borderColor: '#b75d2a',
            backgroundColor: 'transparent',
            tension: 0.3,
            pointRadius: 3
          },
          {
            label: 'Approved %',
            data: this.cycles.map((c) => Math.round(c.approvedRate * 1000) / 10),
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
        scales: { y: { beginAtZero: false, suggestedMin: 60, suggestedMax: 100, title: { display: true, text: '% ' } } }
      }
    });
    this.chartRegistry.push(chart);
  }
}
