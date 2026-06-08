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
import { bulbOutline, sparklesOutline, chevronForwardOutline } from 'ionicons/icons';

import { OntologyGraphQueryService } from '../../services/ontology-graph-query.service';

@Component({
  selector: 'app-ontology-graph-queries-page',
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
  templateUrl: './ontology-graph-queries.page.html',
  styleUrl: './ontology-graph-queries.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class OntologyGraphQueriesPage {
  private readonly ontologyGraphQueryService = inject(OntologyGraphQueryService);
  private readonly changeDetectorRef = inject(ChangeDetectorRef);

  protected readonly sampleQueries = [
    'What entities are defined in the ontology?',
    'Which lakehouse tables are bound to the ontology graph?',
    'What relationships connect suppliers and parts?',
    'Which ontology entities support shortage analysis?',
    'How does the ontology describe material risk?',
    'Which data sources are referenced by the graph?',
    'What business concepts do the shortage entities represent?',
    'How are purchase orders and suppliers linked in the ontology?',
    'What graph signals explain part shortage risk?',
    'Which entities help analyze supplier health?',
    'How does the ontology map materials to plants?',
    'Which tables support the daily brief view?',
    'What is the main ontology path for execution risk?',
    'How do quality signals relate to shortages?',
    'Which entities support action recommendations?',
    'How is demand forecast connected to shortages?',
    'Which graph triples describe the business model?',
    'What ontology concepts help with executive reporting?',
    'Which relationships are most important for planning?',
    'How can the graph answer a business question about shortages?'
  ];

  protected selectedQuestion = this.sampleQueries[0];
  protected isRunning = false;
  protected answer = '';
  protected supportCount = 0;
  protected errorMessage: string | null = null;

  constructor() {
    addIcons({ bulbOutline, sparklesOutline, chevronForwardOutline });
  }

  protected async runSample(question: string): Promise<void> {
    this.selectedQuestion = question;
    this.isRunning = true;
    this.errorMessage = null;
    this.answer = '';
    this.supportCount = 0;
    this.changeDetectorRef.markForCheck();

    try {
      const response = await this.ontologyGraphQueryService.ask(question);
      this.answer = response.answer;
      this.supportCount = response.supportCount;
    } catch (error) {
      this.errorMessage = error instanceof Error ? error.message : 'The ontology graph endpoint is unavailable.';
    } finally {
      this.isRunning = false;
      this.changeDetectorRef.markForCheck();
    }
  }
}
