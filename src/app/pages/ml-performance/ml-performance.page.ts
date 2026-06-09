import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChildren, QueryList, inject } from '@angular/core';
import {
  IonBadge,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonCol,
  IonContent,
  IonGrid,
  IonRow,
  IonSegment,
  IonSegmentButton,
  IonLabel
} from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import {
  ConfusionMatrix,
  IntegrationDataService,
  MetricScore,
  MlProblemEfficiency,
  MlProblemPerformance
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';

Chart.register(...registerables);

interface CombinedProblemView {
  readonly problem: string;
  readonly performance: MlProblemPerformance;
  readonly efficiency?: MlProblemEfficiency;
}

@Component({
  selector: 'app-ml-performance-page',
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
    IonRow,
    IonSegment,
    IonSegmentButton,
    IonLabel,
    LoadingPanelComponent
  ],
  templateUrl: './ml-performance.page.html',
  styleUrl: './ml-performance.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class MlPerformancePage implements OnInit, AfterViewInit, OnDestroy {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);

  @ViewChildren('performanceCanvas') private performanceCanvases?: QueryList<ElementRef<HTMLCanvasElement>>;
  @ViewChildren('secondaryCanvas') private secondaryCanvases?: QueryList<ElementRef<HTMLCanvasElement>>;
  @ViewChildren('efficiencyCanvas') private efficiencyCanvases?: QueryList<ElementRef<HTMLCanvasElement>>;

  protected views: ReadonlyArray<CombinedProblemView> = [];
  protected selectedProblem: string | null = null;
  protected isLoading = true;

  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    try {
      const [performance, efficiency] = await Promise.all([
        this.integrationService.getMlPerformance(),
        this.integrationService.getMlEfficiency()
      ]);

      const efficiencyByProblem = new Map<string, MlProblemEfficiency>();
      for (const item of efficiency) {
        efficiencyByProblem.set(item.problem, item);
      }

      this.views = performance.map((perf) => ({
        problem: perf.problem,
        performance: perf,
        efficiency: efficiencyByProblem.get(perf.problem)
      }));

      if (this.views.length > 0 && !this.selectedProblem) {
        this.selectedProblem = this.views[0].problem;
      }
    } finally {
      this.isLoading = false;
      this.changeDetectorRef.markForCheck();

      // Defer chart creation until the segment-driven views project into the DOM.
      setTimeout(() => this.renderActiveCharts(), 0);
    }
  }

  ngAfterViewInit(): void {
    this.performanceCanvases?.changes.subscribe(() => this.renderActiveCharts());
    this.secondaryCanvases?.changes.subscribe(() => this.renderActiveCharts());
    this.efficiencyCanvases?.changes.subscribe(() => this.renderActiveCharts());
    this.renderActiveCharts();
  }

  ngOnDestroy(): void {
    this.destroyAllCharts();
  }

  protected selectProblem(event: CustomEvent): void {
    const value = (event.detail as { value?: string }).value;
    if (!value || value === this.selectedProblem) {
      return;
    }
    this.selectedProblem = value;
    this.changeDetectorRef.markForCheck();
    setTimeout(() => this.renderActiveCharts(), 0);
  }

  protected isMetricMet(metric: MetricScore): boolean {
    return metric.lowerIsBetter ? metric.value <= metric.target : metric.value >= metric.target;
  }

  protected metricDelta(metric: MetricScore): string {
    const diff = metric.lowerIsBetter ? metric.target - metric.value : metric.value - metric.target;
    const sign = diff >= 0 ? '+' : '';
    return `${sign}${diff.toFixed(3)}`;
  }

  protected formatLatency(ms: number): string {
    if (ms < 10) {
      return `${ms.toFixed(1)} ms`;
    }
    return `${Math.round(ms)} ms`;
  }

  protected formatNumber(value: number): string {
    return new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 }).format(value);
  }

  protected formatTrainedAt(iso: string): string {
    try {
      return new Date(iso).toLocaleString();
    } catch {
      return iso;
    }
  }

  protected trackByProblem(_index: number, view: CombinedProblemView): string {
    return view.problem;
  }

  protected confusionDiagonal(matrix: ConfusionMatrix): number {
    let total = 0;
    let diagonal = 0;
    for (let row = 0; row < matrix.matrix.length; row += 1) {
      for (let column = 0; column < matrix.matrix[row].length; column += 1) {
        total += matrix.matrix[row][column];
        if (row === column) {
          diagonal += matrix.matrix[row][column];
        }
      }
    }
    return total === 0 ? 0 : diagonal / total;
  }

  protected confusionCellOpacity(matrix: ConfusionMatrix, value: number): number {
    let max = 1;
    for (const row of matrix.matrix) {
      for (const v of row) {
        if (v > max) {
          max = v;
        }
      }
    }
    return Math.min(0.95, Math.max(0.08, value / max));
  }

  private destroyAllCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
  }

  private renderActiveCharts(): void {
    if (!this.selectedProblem) {
      return;
    }
    const view = this.views.find((v) => v.problem === this.selectedProblem);
    if (!view) {
      return;
    }

    this.destroyAllCharts();
    this.renderPerformanceChart(view.performance);
    this.renderSecondaryChart(view.performance);
    if (view.efficiency) {
      this.renderEfficiencyChart(view.efficiency);
    }
  }

  private getCanvas(query: QueryList<ElementRef<HTMLCanvasElement>> | undefined): HTMLCanvasElement | null {
    if (!query) {
      return null;
    }
    const first = query.first;
    return first?.nativeElement ?? null;
  }

  private renderPerformanceChart(performance: MlProblemPerformance): void {
    const canvas = this.getCanvas(this.performanceCanvases);
    if (!canvas) {
      return;
    }

    if (performance.taskType === 'regression' && performance.actualVsPredicted) {
      const chart = new Chart(canvas, {
        type: 'scatter',
        data: {
          datasets: [
            {
              label: 'Actual vs Predicted',
              data: performance.actualVsPredicted.map((point) => ({ x: point.x, y: point.y })),
              backgroundColor: '#0e7879',
              pointRadius: 5
            },
            {
              type: 'line',
              label: 'Ideal y = x',
              data: [
                { x: 0, y: 0 },
                { x: 1, y: 1 }
              ],
              borderColor: 'rgba(0,0,0,0.4)',
              borderDash: [6, 4],
              backgroundColor: 'transparent',
              pointRadius: 0
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            tooltip: {
              callbacks: {
                label: (ctx) => {
                  const point = ctx.raw as { x: number; y: number };
                  return ` actual=${point.x.toFixed(2)} predicted=${point.y.toFixed(2)}`;
                }
              }
            }
          },
          scales: {
            x: { title: { display: true, text: 'Actual shortage rate' }, min: 0, max: 1 },
            y: { title: { display: true, text: 'Predicted shortage rate' }, min: 0, max: 1 }
          }
        }
      });
      this.chartRegistry.push(chart);
      return;
    }

    if (performance.taskType === 'classification' && performance.rocCurve) {
      const chart = new Chart(canvas, {
        type: 'line',
        data: {
          datasets: [
            {
              label: 'ROC curve',
              data: performance.rocCurve.map((point) => ({ x: point.fpr, y: point.tpr })),
              borderColor: '#0e7879',
              backgroundColor: 'rgba(14, 120, 121, 0.12)',
              fill: true,
              tension: 0.25,
              pointRadius: 3
            },
            {
              label: 'Random (AUC=0.5)',
              data: [
                { x: 0, y: 0 },
                { x: 1, y: 1 }
              ],
              borderColor: 'rgba(0,0,0,0.4)',
              borderDash: [6, 4],
              backgroundColor: 'transparent',
              pointRadius: 0
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            x: { title: { display: true, text: 'False positive rate' }, min: 0, max: 1 },
            y: { title: { display: true, text: 'True positive rate' }, min: 0, max: 1 }
          }
        }
      });
      this.chartRegistry.push(chart);
      return;
    }

    if (performance.taskType === 'ranking' && performance.topKAccuracy) {
      const chart = new Chart(canvas, {
        type: 'bar',
        data: {
          labels: performance.topKAccuracy.map((point) => `Top-${point.k}`),
          datasets: [
            {
              label: 'Accuracy',
              data: performance.topKAccuracy.map((point) => point.value),
              backgroundColor: '#0e7879',
              borderRadius: 4
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            y: { min: 0, max: 1, title: { display: true, text: 'Accuracy' } }
          }
        }
      });
      this.chartRegistry.push(chart);
    }
  }

  private renderSecondaryChart(performance: MlProblemPerformance): void {
    const canvas = this.getCanvas(this.secondaryCanvases);
    if (!canvas) {
      return;
    }

    if (performance.taskType === 'regression' && performance.residualHistogram) {
      const chart = new Chart(canvas, {
        type: 'bar',
        data: {
          labels: performance.residualHistogram.map((bin) => bin.bin),
          datasets: [
            {
              label: 'Residual count',
              data: performance.residualHistogram.map((bin) => bin.count),
              backgroundColor: '#b75d2a',
              borderRadius: 3
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            x: { title: { display: true, text: 'Residual (predicted - actual)' } },
            y: { title: { display: true, text: 'Sample count' }, beginAtZero: true }
          }
        }
      });
      this.chartRegistry.push(chart);
      return;
    }

    if (performance.taskType === 'ranking' && performance.pathDistribution) {
      const chart = new Chart(canvas, {
        type: 'bar',
        data: {
          labels: performance.pathDistribution.map((row) => row.path),
          datasets: [
            {
              label: 'Recommended share',
              data: performance.pathDistribution.map((row) => row.share),
              backgroundColor: '#0e7879',
              borderRadius: 3
            },
            {
              label: 'Approved share',
              data: performance.pathDistribution.map((row) => row.approvedShare),
              backgroundColor: '#b75d2a',
              borderRadius: 3
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            y: { beginAtZero: true, max: 1, title: { display: true, text: 'Share of decisions' } }
          }
        }
      });
      this.chartRegistry.push(chart);
    }
  }

  private renderEfficiencyChart(efficiency: MlProblemEfficiency): void {
    const canvas = this.getCanvas(this.efficiencyCanvases);
    if (!canvas) {
      return;
    }

    // Only chart metrics with a real source value. ml.ml_efficiency does not
    // currently carry trainingTimeSec / modelSizeMb so those would always be
    // zero and confuse the chart — keep them as KPI tiles instead.
    const labels: string[] = [];
    const data: number[] = [];
    const colors: string[] = [];

    if (efficiency.inferenceLatencyMsP50 > 0) {
      labels.push('Latency p50 (ms)');
      data.push(efficiency.inferenceLatencyMsP50);
      colors.push('#0e7879');
    }
    if (efficiency.inferenceLatencyMsP95 > 0) {
      labels.push('Latency p95 (ms)');
      data.push(efficiency.inferenceLatencyMsP95);
      colors.push('#13989a');
    }
    if (efficiency.throughputPredPerSec > 0) {
      labels.push('Throughput (pred/sec)');
      data.push(efficiency.throughputPredPerSec);
      colors.push('#5e6e9b');
    }
    if (efficiency.trainingTimeSec > 0) {
      labels.push('Training time (s)');
      data.push(efficiency.trainingTimeSec);
      colors.push('#b75d2a');
    }
    if (efficiency.modelSizeMb > 0) {
      labels.push('Model size (MB)');
      data.push(efficiency.modelSizeMb);
      colors.push('#a05c8c');
    }

    if (!data.length) {
      return;
    }

    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          {
            label: efficiency.title,
            data,
            backgroundColor: colors,
            borderRadius: 4
          }
        ]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { beginAtZero: true, title: { display: true, text: 'Magnitude (mixed units)' } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }
}
