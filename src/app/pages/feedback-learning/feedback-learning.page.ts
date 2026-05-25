import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { FeedbackCyclePoint, IntegrationDataService } from '../../services/integration-data.service';
import { PartSelectionService } from '../../services/part-selection.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';

Chart.register(...registerables);

@Component({
  selector: 'app-feedback-learning-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent, LoadingPanelComponent],
  templateUrl: './feedback-learning.page.html',
  styleUrl: './feedback-learning.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class FeedbackLearningPage implements OnInit, AfterViewInit, OnDestroy {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly partSelectionService: PartSelectionService = inject(PartSelectionService);
  private readonly route: ActivatedRoute = inject(ActivatedRoute);
  private readonly cdr: ChangeDetectorRef = inject(ChangeDetectorRef);

  @ViewChild('learningChart')
  private learningChartCanvas?: ElementRef<HTMLCanvasElement>;

  private learningChart: Chart | null = null;

  protected cycleData: ReadonlyArray<FeedbackCyclePoint> = [];
  protected selectedPart: string | null = null;
  protected isLoading = true;

  async ngOnInit(): Promise<void> {
    const partFromRoute: string | null = this.route.snapshot.queryParamMap.get('part');
    this.selectedPart = partFromRoute || this.partSelectionService.selectedPart;

    if (this.selectedPart) {
      this.partSelectionService.setSelectedPart(this.selectedPart);
    }

    try {
      this.cycleData = await this.integrationService.getFeedbackLearning(this.selectedPart ?? undefined);
    } catch {
      // Service already reports availability errors; ensure UI exits loading state.
      this.cycleData = [];
    } finally {
      this.isLoading = false;
      this.cdr.markForCheck();
      this.renderChart();
    }
  }

  ngAfterViewInit(): void {
    this.renderChart();
  }

  private renderChart(): void {
    if (!this.learningChartCanvas) {
      return;
    }

    if (!this.cycleData.length) {
      return;
    }

    this.learningChart?.destroy();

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
