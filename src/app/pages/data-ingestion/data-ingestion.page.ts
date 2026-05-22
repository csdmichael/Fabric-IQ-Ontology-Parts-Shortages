import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { DataflowStep, IngestionQualityPoint, IngestionVolumePoint, IntegrationDataService } from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';

Chart.register(...registerables);

@Component({
  selector: 'app-data-ingestion-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent, LoadingPanelComponent],
  templateUrl: './data-ingestion.page.html',
  styleUrl: './data-ingestion.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class DataIngestionPage implements OnInit, AfterViewInit, OnDestroy {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);

  @ViewChild('volumeChart')
  private volumeChartCanvas?: ElementRef<HTMLCanvasElement>;

  @ViewChild('qualityChart')
  private qualityChartCanvas?: ElementRef<HTMLCanvasElement>;

  private volumeChart: Chart | null = null;
  private qualityChart: Chart | null = null;

  protected ingestionNotes: ReadonlyArray<string> = [];
  protected isLoading = true;
  private volumeData: ReadonlyArray<IngestionVolumePoint> = [];
  private qualityData: ReadonlyArray<IngestionQualityPoint> = [];

  async ngOnInit(): Promise<void> {
    try {
      this.volumeData = await this.integrationService.getIngestionVolume();
      this.qualityData = await this.integrationService.getIngestionQuality();
      const steps: ReadonlyArray<DataflowStep> = await this.integrationService.getDataflowSteps();
      this.ingestionNotes = steps.find((step) => step.id === 'ingest')?.details ?? [];
    } finally {
      this.isLoading = false;
      this.changeDetectorRef.markForCheck();
      this.renderCharts();
    }
  }

  ngAfterViewInit(): void {
    this.renderCharts();
  }

  private renderCharts(): void {
    if (this.volumeData.length === 0 || this.qualityData.length === 0) {
      return;
    }

    if (this.volumeChartCanvas) {
      this.volumeChart?.destroy();
      this.volumeChart = new Chart(this.volumeChartCanvas.nativeElement, {
        type: 'line',
        data: {
          labels: this.volumeData.map((point) => point.label),
          datasets: [
            {
              label: 'Rows Ingested (K)',
              data: this.volumeData.map((point) => point.value),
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
      this.qualityChart?.destroy();
      this.qualityChart = new Chart(this.qualityChartCanvas.nativeElement, {
        type: 'bar',
        data: {
          labels: this.qualityData.map((point) => point.source),
          datasets: [
            {
              label: 'Freshness SLA Met %',
              data: this.qualityData.map((point) => point.sla),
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
