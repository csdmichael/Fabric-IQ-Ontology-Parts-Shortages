import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { PipelineJourneyService } from '../../services/pipeline-journey.service';

Chart.register(...registerables);

@Component({
  selector: 'app-data-ingestion-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent],
  templateUrl: './data-ingestion.page.html',
  styleUrl: './data-ingestion.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class DataIngestionPage implements AfterViewInit, OnDestroy {
  private readonly pipelineService: PipelineJourneyService = inject(PipelineJourneyService);

  @ViewChild('volumeChart')
  private volumeChartCanvas?: ElementRef<HTMLCanvasElement>;

  @ViewChild('qualityChart')
  private qualityChartCanvas?: ElementRef<HTMLCanvasElement>;

  private volumeChart: Chart | null = null;
  private qualityChart: Chart | null = null;

  protected readonly ingestionNotes: ReadonlyArray<string> = this.pipelineService
    .getDataflowSteps()
    .find((step) => step.id === 'ingest')?.details ?? [];

  ngAfterViewInit(): void {
    if (this.volumeChartCanvas) {
      this.volumeChart = new Chart(this.volumeChartCanvas.nativeElement, {
        type: 'line',
        data: {
          labels: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
          datasets: [
            {
              label: 'Rows Ingested (K)',
              data: [98, 112, 125, 109, 134, 118, 127],
              borderColor: '#0b7a75',
              backgroundColor: 'rgba(11, 122, 117, 0.2)',
              fill: true,
              tension: 0.35
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false
        }
      });
    }

    if (this.qualityChartCanvas) {
      this.qualityChart = new Chart(this.qualityChartCanvas.nativeElement, {
        type: 'bar',
        data: {
          labels: ['ERP', 'Supplier ASN', 'Quality Holds', 'Logistics Events'],
          datasets: [
            {
              label: 'Freshness SLA Met %',
              data: [99, 96, 94, 97],
              borderWidth: 1,
              backgroundColor: ['#0d7c78', '#217f6b', '#d46f2f', '#49778f']
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            y: {
              min: 80,
              max: 100
            }
          }
        }
      });
    }
  }

  ngOnDestroy(): void {
    this.volumeChart?.destroy();
    this.qualityChart?.destroy();
  }
}
