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
    return feature.name;
  }

  private renderImportanceChart(): void {
    if (!this.featureImportance.length || !this.importanceChartCanvas) {
      return;
    }

    const labels: string[] = [...this.featureImportance.map((item) => item.feature)];
    const values: number[] = [...this.featureImportance.map((item) => item.score)];

    this.importanceChart?.destroy();
    this.importanceChart = new Chart(this.importanceChartCanvas.nativeElement, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          {
            label: 'Feature Importance',
            data: values,
            backgroundColor: '#0e7879',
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
              label: (ctx) => ` importance: ${(ctx.parsed.x ?? 0).toFixed(3)}`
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
