import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { InsightPrediction, PipelineJourneyService } from '../../services/pipeline-journey.service';

Chart.register(...registerables);

@Component({
  selector: 'app-predictions-insights-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent],
  templateUrl: './predictions-insights.page.html',
  styleUrl: './predictions-insights.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PredictionsInsightsPage implements AfterViewInit, OnDestroy {
  private readonly pipelineService: PipelineJourneyService = inject(PipelineJourneyService);

  @ViewChild('predictionChart')
  private predictionChartCanvas?: ElementRef<HTMLCanvasElement>;

  private predictionChart: Chart | null = null;

  protected readonly predictions: ReadonlyArray<InsightPrediction> = this.pipelineService.getPredictionsInsights();

  ngAfterViewInit(): void {
    if (!this.predictionChartCanvas) {
      return;
    }

    this.predictionChart = new Chart(this.predictionChartCanvas.nativeElement, {
      type: 'bar',
      data: {
        labels: this.predictions.map((item) => item.partNumber),
        datasets: [
          {
            label: 'Risk Probability',
            data: this.predictions.map((item) => item.risk),
            backgroundColor: '#c75a2d'
          },
          {
            label: 'Forecast Shortage Rate',
            data: this.predictions.map((item) => item.forecastRate),
            backgroundColor: '#17756f'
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
    this.predictionChart?.destroy();
  }
}
