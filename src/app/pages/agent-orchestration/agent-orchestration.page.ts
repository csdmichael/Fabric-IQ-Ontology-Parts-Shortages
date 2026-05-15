import { CommonModule } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
import { IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import { AgentStage, IntegrationDataService } from '../../services/integration-data.service';

Chart.register(...registerables);

@Component({
  selector: 'app-agent-orchestration-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent],
  templateUrl: './agent-orchestration.page.html',
  styleUrl: './agent-orchestration.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AgentOrchestrationPage implements OnInit, AfterViewInit, OnDestroy {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);

  @ViewChild('latencyChart')
  private latencyChartCanvas?: ElementRef<HTMLCanvasElement>;

  private latencyChart: Chart | null = null;

  protected stages: ReadonlyArray<AgentStage> = [];

  async ngOnInit(): Promise<void> {
    this.stages = await this.integrationService.getAgentStages();
    this.renderChart();
  }

  ngAfterViewInit(): void {
    this.renderChart();
  }

  private renderChart(): void {
    if (!this.latencyChartCanvas) {
      return;
    }

    if (!this.stages.length) {
      return;
    }

    this.latencyChart?.destroy();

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
