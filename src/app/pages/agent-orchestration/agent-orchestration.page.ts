import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { AgentStage, PipelineJourneyService } from '../../services/pipeline-journey.service';

Chart.register(...registerables);

@Component({
  selector: 'app-agent-orchestration-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent],
  templateUrl: './agent-orchestration.page.html',
  styleUrl: './agent-orchestration.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AgentOrchestrationPage implements AfterViewInit, OnDestroy {
  private readonly pipelineService: PipelineJourneyService = inject(PipelineJourneyService);

  @ViewChild('latencyChart')
  private latencyChartCanvas?: ElementRef<HTMLCanvasElement>;

  private latencyChart: Chart | null = null;

  protected readonly stages: ReadonlyArray<AgentStage> = this.pipelineService.getAgentStages();

  ngAfterViewInit(): void {
    if (!this.latencyChartCanvas) {
      return;
    }

    this.latencyChart = new Chart(this.latencyChartCanvas.nativeElement, {
      type: 'line',
      data: {
        labels: this.stages.map((stage) => stage.stage),
        datasets: [
          {
            label: 'Agent Stage Latency (ms)',
            data: this.stages.map((stage) => stage.latencyMs),
            borderColor: '#0f7470',
            backgroundColor: 'rgba(15, 116, 112, 0.18)',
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

  ngOnDestroy(): void {
    this.latencyChart?.destroy();
  }
}
