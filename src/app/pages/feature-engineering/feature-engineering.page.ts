import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import { IonBadge, IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { CoefficientPoint, FeatureImportance, IntegrationDataService, SelectedFeature } from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';

Chart.register(...registerables);

interface HeatmapCell {
  readonly xFeature: string;
  readonly yFeature: string;
  readonly coefficient: number;
  readonly background: string;
  readonly textColor: string;
}

interface TaskSummary {
  readonly task: string;
  readonly label: string;
  readonly color: string;
  readonly modelVersionId: string;
  readonly featureCount: number;
}

const TASK_LABELS: Record<string, string> = {
  demand_forecast: 'Demand Forecast',
  risk_classifier: 'Shortage Risk',
  action_recommender: 'Action Recommender'
};

const TASK_COLORS: Record<string, string> = {
  demand_forecast: '#0e7879',
  risk_classifier: '#b75d2a',
  action_recommender: '#5e6e9b'
};

const DEFAULT_TASK_COLOR = '#7b8a99';

@Component({
  selector: 'app-feature-engineering-page',
  standalone: true,
  imports: [
    CommonModule,
    IonBadge,
    IonContent,
    IonGrid,
    IonRow,
    IonCol,
    IonCard,
    IonCardHeader,
    IonCardTitle,
    IonCardContent,
    LoadingPanelComponent
  ],
  templateUrl: './feature-engineering.page.html',
  styleUrl: './feature-engineering.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class FeatureEngineeringPage implements OnInit, AfterViewInit, OnDestroy {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);

  @ViewChild('importanceChart')
  private importanceChartCanvas?: ElementRef<HTMLCanvasElement>;

  private importanceChart: Chart | null = null;

  protected featureImportance: ReadonlyArray<FeatureImportance> = [];
  private coefficientPoints: ReadonlyArray<CoefficientPoint> = [];
  protected selectedFeatures: ReadonlyArray<SelectedFeature> = [];
  protected isLoading = true;

  protected heatmapFeatures: ReadonlyArray<string> = [];
  protected heatmapColumns: ReadonlyArray<string> = [];
  protected heatmapRows: ReadonlyArray<ReadonlyArray<HeatmapCell | null>> = [];
  protected taskSummaries: ReadonlyArray<TaskSummary> = [];

  async ngOnInit(): Promise<void> {
    try {
      const [importance, coefficients, selected] = await Promise.all([
        this.integrationService.getFeatureImportance(),
        this.integrationService.getCoefficientMatrix(),
        this.integrationService.getSelectedFeatures()
      ]);

      this.featureImportance = importance;
      this.coefficientPoints = coefficients;
      this.selectedFeatures = selected;

      this.heatmapFeatures = this.collectAxis(coefficients, 'x');
      this.heatmapColumns = this.collectAxis(coefficients, 'y');
      this.heatmapRows = this.buildHeatmapRows(this.heatmapFeatures, this.heatmapColumns, coefficients);
      this.taskSummaries = this.buildTaskSummaries(importance, selected);
    } finally {
      this.isLoading = false;
      this.changeDetectorRef.markForCheck();
      this.renderImportanceChart();
    }
  }

  ngAfterViewInit(): void {
    this.renderImportanceChart();
  }

  ngOnDestroy(): void {
    this.importanceChart?.destroy();
  }

  protected retainedFeatureCount(): number {
    return this.selectedFeatures.filter((feature) => feature.retained).length;
  }

  protected droppedFeatureCount(): number {
    return this.selectedFeatures.filter((feature) => !feature.retained).length;
  }

  protected trackByFeatureName(_index: number, feature: SelectedFeature): string {
    return `${feature.task ?? feature.model ?? ''}|${feature.name}`;
  }

  protected taskLabel(task: string | undefined): string {
    if (!task) {
      return '';
    }
    return TASK_LABELS[task] ?? task;
  }

  protected taskColor(task: string | undefined): string {
    if (!task) {
      return DEFAULT_TASK_COLOR;
    }
    return TASK_COLORS[task] ?? DEFAULT_TASK_COLOR;
  }

  protected trackByTask(_index: number, summary: TaskSummary): string {
    return summary.task;
  }

  private renderImportanceChart(): void {
    if (!this.featureImportance.length || !this.importanceChartCanvas) {
      return;
    }

    const labels: string[] = this.featureImportance.map((item) =>
      item.task ? `${this.taskLabel(item.task)} · ${item.feature}` : item.feature
    );
    const values: number[] = [...this.featureImportance.map((item) => item.score)];
    const colors: string[] = this.featureImportance.map((item) => this.taskColor(item.task));

    this.importanceChart?.destroy();
    this.importanceChart = new Chart(this.importanceChartCanvas.nativeElement, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          {
            label: 'Feature Importance',
            data: values,
            backgroundColor: colors,
            borderRadius: 4
          }
        ]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (ctx) => ` importance: ${(ctx.parsed.x ?? 0).toFixed(3)}`,
              afterLabel: (ctx) => {
                const item = this.featureImportance[ctx.dataIndex];
                if (!item) return '';
                const parts: string[] = [];
                if (item.task) parts.push(`task: ${this.taskLabel(item.task)}`);
                if (item.rank !== undefined && item.rank > 0) parts.push(`rank: ${item.rank}`);
                if (item.modelVersionId) parts.push(`version: ${item.modelVersionId}`);
                return parts.join('\n');
              }
            }
          }
        },
        scales: {
          x: {
            beginAtZero: true,
            title: { display: true, text: 'Importance (gain)' }
          }
        }
      }
    });
  }

  private buildTaskSummaries(
    importance: ReadonlyArray<FeatureImportance>,
    selected: ReadonlyArray<SelectedFeature>
  ): ReadonlyArray<TaskSummary> {
    const versions = new Map<string, string>();
    const counts = new Map<string, number>();
    for (const f of importance) {
      const task = f.task ?? '';
      if (!task) continue;
      if (f.modelVersionId && !versions.has(task)) {
        versions.set(task, f.modelVersionId);
      }
    }
    for (const sf of selected) {
      const task = sf.task ?? sf.model ?? '';
      if (!task) continue;
      counts.set(task, (counts.get(task) ?? 0) + (sf.retained ? 1 : 0));
      if (sf.modelVersionId && !versions.has(task)) {
        versions.set(task, sf.modelVersionId);
      }
    }
    const allTasks = new Set<string>([...versions.keys(), ...counts.keys()]);
    return Array.from(allTasks)
      .sort()
      .map((task) => ({
        task,
        label: this.taskLabel(task),
        color: this.taskColor(task),
        modelVersionId: versions.get(task) ?? '',
        featureCount: counts.get(task) ?? 0
      }));
  }

  private collectAxis(
    points: ReadonlyArray<CoefficientPoint>,
    axis: 'x' | 'y'
  ): ReadonlyArray<string> {
    const set = new Set<string>();
    for (const point of points) {
      const value = axis === 'x' ? point.xFeature : point.yFeature;
      if (value) {
        set.add(value);
      }
    }
    return Array.from(set).sort();
  }

  private buildHeatmapRows(
    features: ReadonlyArray<string>,
    columns: ReadonlyArray<string>,
    points: ReadonlyArray<CoefficientPoint>
  ): ReadonlyArray<ReadonlyArray<HeatmapCell | null>> {
    const lookup = new Map<string, number>();
    for (const point of points) {
      lookup.set(`${point.xFeature}|${point.yFeature}`, point.coefficient);
    }

    return features.map((rowFeature) =>
      columns.map((columnFeature) => {
        const coefficient = lookup.get(`${rowFeature}|${columnFeature}`);
        if (coefficient === undefined) {
          return null;
        }
        return {
          xFeature: rowFeature,
          yFeature: columnFeature,
          coefficient,
          background: this.coefficientToBackground(coefficient),
          textColor: Math.abs(coefficient) > 0.5 ? '#ffffff' : '#1c2e2c'
        };
      })
    );
  }

  private coefficientToBackground(coefficient: number): string {
    // Diverging red-to-teal palette: -1 red, 0 white, +1 teal.
    const clamped = Math.max(-1, Math.min(1, coefficient));
    if (clamped >= 0) {
      const intensity = Math.round(clamped * 100);
      return `rgba(14, 120, 121, ${0.15 + (intensity / 100) * 0.7})`;
    }
    const intensity = Math.round(Math.abs(clamped) * 100);
    return `rgba(183, 93, 42, ${0.15 + (intensity / 100) * 0.7})`;
  }
}
