import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import { IonBadge, IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { IntegrationDataService, TrainingMetric } from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';

Chart.register(...registerables);

@Component({
  selector: 'app-model-training-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent, IonBadge, LoadingPanelComponent],
  templateUrl: './model-training.page.html',
  styleUrl: './model-training.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ModelTrainingPage implements OnInit, AfterViewInit, OnDestroy {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);

  @ViewChild('trainingChart')
  private trainingChartCanvas?: ElementRef<HTMLCanvasElement>;

  private trainingChart: Chart | null = null;

  protected metrics: ReadonlyArray<TrainingMetric> = [];
  protected isLoading = true;

  async ngOnInit(): Promise<void> {
    try {
      this.metrics = await this.integrationService.getTrainingMetrics();
    } finally {
      this.isLoading = false;
      this.changeDetectorRef.markForCheck();
      this.renderChart();
    }
  }

  ngAfterViewInit(): void {
    this.renderChart();
  }

  private renderChart(): void {
    if (!this.trainingChartCanvas) {
      return;
    }

    if (!this.metrics.length) {
      return;
    }

    this.trainingChart?.destroy();

    this.trainingChart = new Chart(this.trainingChartCanvas.nativeElement, {
      type: 'bar',
      data: {
        labels: this.metrics.map((metric) => `${metric.model} ${metric.metric}`),
        datasets: [
          {
            label: 'Observed',
            data: this.metrics.map((metric) => metric.value),
            backgroundColor: '#106f73'
          },
          {
            label: 'Target',
            data: this.metrics.map((metric) => metric.target ?? metric.value),
            backgroundColor: '#db6d3f'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          y: {
            min: 0,
            max: 1
          }
        }
      }
    });
  }

  ngOnDestroy(): void {
    this.trainingChart?.destroy();
  }

  protected isMeetingTarget(metric: TrainingMetric): boolean {
    if (metric.target === undefined) {
      return true;
    }
    return metric.value >= metric.target;
  }
}
