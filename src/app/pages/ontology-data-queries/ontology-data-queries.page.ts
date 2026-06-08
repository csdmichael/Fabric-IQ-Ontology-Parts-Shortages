import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, ChangeDetectorRef, Component, inject } from '@angular/core';
import {
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardSubtitle,
  IonCardTitle,
  IonChip,
  IonCol,
  IonContent,
  IonGrid,
  IonIcon,
  IonRow,
  IonSpinner
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import { analyticsOutline, sparklesOutline, chevronForwardOutline } from 'ionicons/icons';

import { OntologyGraphQueryService } from '../../services/ontology-graph-query.service';

@Component({
  selector: 'app-ontology-data-queries-page',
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
    IonCardSubtitle,
    IonCardContent,
    IonButton,
    IonChip,
    IonIcon,
    IonSpinner
  ],
  templateUrl: './ontology-data-queries.page.html',
  styleUrl: './ontology-data-queries.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class OntologyDataQueriesPage {
  private readonly ontologyGraphQueryService = inject(OntologyGraphQueryService);
  private readonly changeDetectorRef = inject(ChangeDetectorRef);

  protected readonly sampleQueries = [
    'Break down shortages by plant from the ontology-backed data tables.',
    'Show the shortage distribution by severity from the ontology-backed data tables.',
    'List the top at-risk parts from the ontology-backed shortage model data.',
    'What are the latest shortage trend values from the ontology-backed data source?',
    'How healthy are suppliers according to the ontology-backed shortage data?',
    'What prediction and recommendation insights are available from the ontology-backed tables?',
    'Break down shortages by plant and severity using ontology-linked data.',
    'Which parts are most at risk this week according to the ontology-backed model output?',
    'Show the recent shortage trend by date from the ontology data path.',
    'Which suppliers need attention based on the ontology-backed supplier health view?',
    'What does the ontology-backed data say about shortage severity across the business?',
    'List the most critical shortage signals by plant from live ontology data.',
    'Which parts have the strongest prediction signals in the ontology-backed output?',
    'Show the shortage model insights that support recommendation planning.',
    'How do the ontology-backed tables describe shortage severity and plant exposure?',
    'Which supplier health records are most relevant to shortage recovery?',
    'What live prediction data is available for current shortage risk?',
    'Show the main shortage trend and top at-risk parts from ontology-backed data.',
    'Which ontology-backed rows explain the shortage severity mix?',
    'What data from the lakehouse tables supports shortage and prediction analysis?'
  ];

  protected selectedQuestion = this.sampleQueries[0];
  protected isRunning = false;
  protected answer = '';
  protected supportCount = 0;
  protected dataRows: ReadonlyArray<Record<string, unknown>> = [];
  protected errorMessage: string | null = null;

  constructor() {
    addIcons({ analyticsOutline, sparklesOutline, chevronForwardOutline });
  }

  protected async runSample(question: string): Promise<void> {
    this.selectedQuestion = question;
    this.isRunning = true;
    this.errorMessage = null;
    this.answer = '';
    this.supportCount = 0;
    this.dataRows = [];
    this.changeDetectorRef.markForCheck();

    try {
      const response = await this.ontologyGraphQueryService.askData(question);
      this.answer = `${response.answer} (topic: ${response.topic}, rows: ${response.rowCount})`;
      this.supportCount = response.rowCount;
      this.dataRows = response.rows;
    } catch (error) {
      this.errorMessage = error instanceof Error ? error.message : 'The ontology graph endpoint is unavailable.';
    } finally {
      this.isRunning = false;
      this.changeDetectorRef.markForCheck();
    }
  }
}
