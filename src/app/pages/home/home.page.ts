import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject } from '@angular/core';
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
import { DataflowStep, IntegrationDataService, MlProblemSummary } from '../../services/integration-data.service';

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
export class HomePage implements OnInit {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);

  protected dataflowSteps: ReadonlyArray<DataflowStep> = [];
  protected mlProblems: ReadonlyArray<MlProblemSummary> = [];

  async ngOnInit(): Promise<void> {
    this.dataflowSteps = await this.integrationService.getDataflowSteps();
    this.mlProblems = await this.integrationService.getMlProblems();
  }
}
