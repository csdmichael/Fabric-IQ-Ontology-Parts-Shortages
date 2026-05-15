import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { FeedbackCyclePoint, PipelineJourneyService } from '../../services/pipeline-journey.service';

Chart.register(...registerables);

@Component({
  selector: 'app-feedback-learning-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent],
  templateUrl: './feedback-learning.page.html',
  styleUrl: './feedback-learning.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class FeedbackLearningPage implements AfterViewInit, OnDestroy {
  private readonly pipelineService: PipelineJourneyService = inject(PipelineJourneyService);

  @ViewChild('learningChart')
  private learningChartCanvas?: ElementRef<HTMLCanvasElement>;

  private learningChart: Chart | null = null;

  protected readonly cycleData: ReadonlyArray<FeedbackCyclePoint> = this.pipelineService.getFeedbackCycle();

  ngAfterViewInit(): void {
    if (!this.learningChartCanvas) {
      return;
    }

    this.learningChart = new Chart(this.learningChartCanvas.nativeElement, {
      type: 'line',
      data: {
        labels: this.cycleData.map((item) => item.week),
        datasets: [
          {
            label: 'Precision',
            data: this.cycleData.map((item) => item.precision),
            borderColor: '#0f7571',
            tension: 0.3
          },
          {
            label: 'Recall',
            data: this.cycleData.map((item) => item.recall),
            borderColor: '#d46b3e',
            tension: 0.3
          },
          {
            label: 'Approval Rate',
            data: this.cycleData.map((item) => item.approvedRate),
            borderColor: '#365f84',
            tension: 0.3
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          y: {
            min: 0.6,
            max: 1
          }
        }
      }
    });
  }

  ngOnDestroy(): void {
    this.learningChart?.destroy();
  }
}
