import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, ViewChild, inject } from '@angular/core';
import { IonBadge, IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { PipelineJourneyService, TrainingMetric } from '../../services/pipeline-journey.service';

Chart.register(...registerables);

@Component({
  selector: 'app-model-training-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent, IonBadge],
  templateUrl: './model-training.page.html',
  styleUrl: './model-training.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ModelTrainingPage implements AfterViewInit, OnDestroy {
  private readonly pipelineService: PipelineJourneyService = inject(PipelineJourneyService);

  @ViewChild('trainingChart')
  private trainingChartCanvas?: ElementRef<HTMLCanvasElement>;

  private trainingChart: Chart | null = null;

  protected readonly metrics: ReadonlyArray<TrainingMetric> = this.pipelineService.getTrainingMetrics();

  ngAfterViewInit(): void {
    if (!this.trainingChartCanvas) {
      return;
    }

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
