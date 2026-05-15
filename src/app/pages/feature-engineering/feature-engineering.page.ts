import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { FeatureImportance, PipelineJourneyService } from '../../services/pipeline-journey.service';

Chart.register(...registerables);

@Component({
  selector: 'app-feature-engineering-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent],
  templateUrl: './feature-engineering.page.html',
  styleUrl: './feature-engineering.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class FeatureEngineeringPage implements AfterViewInit, OnDestroy {
  private readonly pipelineService: PipelineJourneyService = inject(PipelineJourneyService);

  @ViewChild('importanceChart')
  private importanceChartCanvas?: ElementRef<HTMLCanvasElement>;

  @ViewChild('coefficientChart')
  private coefficientChartCanvas?: ElementRef<HTMLCanvasElement>;

  private importanceChart: Chart | null = null;
  private coefficientChart: Chart | null = null;

  protected readonly featureImportance: ReadonlyArray<FeatureImportance> = this.pipelineService.getFeatureImportance();

  ngAfterViewInit(): void {
    const labels: string[] = [...this.featureImportance.map((item) => item.feature)];
    const values: number[] = [...this.featureImportance.map((item) => item.score)];

    if (this.importanceChartCanvas) {
      this.importanceChart = new Chart(this.importanceChartCanvas.nativeElement, {
        type: 'bar',
        data: {
          labels,
          datasets: [
            {
              label: 'Feature Importance',
              data: values,
              backgroundColor: '#0e7879'
            }
          ]
        },
        options: {
          indexAxis: 'y',
          responsive: true,
          maintainAspectRatio: false
        }
      });
    }

    const points = this.pipelineService.getCoefficientMatrix();
    if (this.coefficientChartCanvas) {
      this.coefficientChart = new Chart(this.coefficientChartCanvas.nativeElement, {
        type: 'bubble',
        data: {
          datasets: [
            {
              label: 'Coefficient Matrix Strength',
              data: points.map((point, index) => ({
                x: index + 1,
                y: point.coefficient,
                r: Math.max(5, point.coefficient * 18)
              })),
              backgroundColor: 'rgba(214, 106, 58, 0.65)',
              borderColor: '#b75d2a'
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
  }

  ngOnDestroy(): void {
    this.importanceChart?.destroy();
    this.coefficientChart?.destroy();
  }
}
