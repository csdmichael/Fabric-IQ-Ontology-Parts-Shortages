import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { PipelineJourneyService } from '../../services/pipeline-journey.service';

Chart.register(...registerables);

@Component({
  selector: 'app-visualization-layer-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent],
  templateUrl: './visualization-layer.page.html',
  styleUrl: './visualization-layer.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class VisualizationLayerPage implements AfterViewInit, OnDestroy {
  private readonly pipelineService: PipelineJourneyService = inject(PipelineJourneyService);

  @ViewChild('portfolioChart')
  private portfolioChartCanvas?: ElementRef<HTMLCanvasElement>;

  private portfolioChart: Chart | null = null;

  ngAfterViewInit(): void {
    if (!this.portfolioChartCanvas) {
      return;
    }

    const data = this.pipelineService.getPredictionsInsights();
    this.portfolioChart = new Chart(this.portfolioChartCanvas.nativeElement, {
      type: 'radar',
      data: {
        labels: data.map((item) => item.partNumber),
        datasets: [
          {
            label: 'Risk Profile',
            data: data.map((item) => item.risk),
            borderColor: '#167a6f',
            backgroundColor: 'rgba(22, 122, 111, 0.2)'
          },
          {
            label: 'Forecast Profile',
            data: data.map((item) => item.forecastRate),
            borderColor: '#d56f3f',
            backgroundColor: 'rgba(213, 111, 63, 0.22)'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          r: {
            min: 0,
            max: 1
          }
        }
      }
    });
  }

  ngOnDestroy(): void {
    this.portfolioChart?.destroy();
  }
}
