import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import {
  IonAccordion,
  IonAccordionGroup,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonContent,
  IonGrid,
  IonCol,
  IonRow,
  IonItem,
  IonLabel
} from '@ionic/angular/standalone';
import { DataflowStep, MlProblemSummary, PipelineJourneyService } from '../../services/pipeline-journey.service';

@Component({
  selector: 'app-home-page',
  standalone: true,
  imports: [
    CommonModule,
    IonContent,
    IonGrid,
    IonRow,
    IonCol,
    IonCard,
    IonCardHeader,
    IonCardTitle,
    IonCardContent,
    IonAccordionGroup,
    IonAccordion,
    IonItem,
    IonLabel
  ],
  templateUrl: './home.page.html',
  styleUrl: './home.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class HomePage {
  private readonly pipelineService: PipelineJourneyService = inject(PipelineJourneyService);

  protected readonly dataflowSteps: ReadonlyArray<DataflowStep> = this.pipelineService.getDataflowSteps();
  protected readonly mlProblems: ReadonlyArray<MlProblemSummary> = this.pipelineService.getMlProblems();
}
