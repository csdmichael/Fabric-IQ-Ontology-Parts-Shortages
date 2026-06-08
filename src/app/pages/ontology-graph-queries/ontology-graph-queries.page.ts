import { CommonModule } from '@angular/common';
import {
  AfterViewInit,
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  ElementRef,
  OnDestroy,
  ViewChild,
  inject
} from '@angular/core';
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
  IonSegment,
  IonSegmentButton,
  IonLabel,
  IonSpinner
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import {
  bulbOutline,
  sparklesOutline,
  chevronForwardOutline,
  chevronDownOutline,
  chevronUpOutline,
  codeSlashOutline,
  gridOutline,
  pulseOutline
} from 'ionicons/icons';
import { Chart, registerables } from 'chart.js';

import {
  OntologyAnswerTrace,
  OntologyGraphQueryResponse,
  OntologyGraphQueryService
} from '../../services/ontology-graph-query.service';

Chart.register(...registerables);

type AnswerTab = 'table' | 'json';

interface ParsedTriple {
  readonly tripleId: string;
  readonly subject: string;
  readonly predicate: string;
  readonly object: string;
  readonly objectType: string;
  readonly ontologyName: string;
}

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
    IonSpinner,
    IonSegment,
    IonSegmentButton,
    IonLabel
  ],
  templateUrl: './ontology-graph-queries.page.html',
  styleUrl: './ontology-graph-queries.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class OntologyGraphQueriesPage implements AfterViewInit, OnDestroy {
  private readonly ontologyGraphQueryService = inject(OntologyGraphQueryService);
  private readonly changeDetectorRef = inject(ChangeDetectorRef);

  protected readonly tripleColumns: ReadonlyArray<{ key: keyof ParsedTriple; label: string }> = [
    { key: 'subject', label: 'Subject' },
    { key: 'predicate', label: 'Predicate' },
    { key: 'object', label: 'Object' },
    { key: 'objectType', label: 'Object Type' },
    { key: 'ontologyName', label: 'Ontology' }
  ];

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
  protected supportingTriples: ReadonlyArray<ParsedTriple> = [];
  protected rawJson = '';
  protected trace: OntologyAnswerTrace | null = null;
  protected errorMessage: string | null = null;

  protected activeTab: AnswerTab = 'table';
  protected isTraceOpen = false;

  @ViewChild('answerChart')
  private answerChartCanvas?: ElementRef<HTMLCanvasElement>;

  private answerChart: Chart | null = null;

  constructor() {
    addIcons({
      bulbOutline,
      sparklesOutline,
      chevronForwardOutline,
      chevronDownOutline,
      chevronUpOutline,
      codeSlashOutline,
      gridOutline,
      pulseOutline
    });
  }

  ngAfterViewInit(): void {
    this.renderChart();
  }

  ngOnDestroy(): void {
    this.answerChart?.destroy();
    this.answerChart = null;
  }

  protected async runSample(question: string): Promise<void> {
    this.selectedQuestion = question;
    this.isRunning = true;
    this.errorMessage = null;
    this.answer = '';
    this.supportCount = 0;
    this.supportingTriples = [];
    this.rawJson = '';
    this.trace = null;
    this.activeTab = 'table';
    this.destroyChart();
    this.changeDetectorRef.markForCheck();

    try {
      const response = await this.ontologyGraphQueryService.ask(question);
      this.applyResponse(response);
    } catch (error) {
      this.errorMessage = error instanceof Error ? error.message : 'The ontology graph endpoint is unavailable.';
    } finally {
      this.isRunning = false;
      this.changeDetectorRef.markForCheck();
      setTimeout(() => this.renderChart(), 0);
    }
  }

  protected selectTab(event: CustomEvent): void {
    const value = (event.detail as { value?: string }).value;
    if (value !== 'table' && value !== 'json') {
      return;
    }
    if (value === this.activeTab) {
      return;
    }
    this.activeTab = value;
    this.changeDetectorRef.markForCheck();
    if (value === 'table') {
      setTimeout(() => this.renderChart(), 0);
    }
  }

  protected toggleTrace(): void {
    this.isTraceOpen = !this.isTraceOpen;
    this.changeDetectorRef.markForCheck();
  }

  private applyResponse(response: OntologyGraphQueryResponse): void {
    this.answer = response.answer;
    this.supportCount = response.supportCount;
    this.supportingTriples = response.supportingTriples.map((t) => ({
      tripleId: t.tripleId,
      subject: t.subject,
      predicate: t.predicate,
      object: t.object,
      objectType: t.objectType,
      ontologyName: t.ontologyName
    }));
    this.trace = response.trace ?? null;
    this.rawJson = JSON.stringify(response, null, 2);
  }

  private destroyChart(): void {
    this.answerChart?.destroy();
    this.answerChart = null;
  }

  private renderChart(): void {
    if (!this.answerChartCanvas || this.activeTab !== 'table') {
      return;
    }
    if (!this.supportingTriples.length) {
      this.destroyChart();
      return;
    }

    // Count triples per predicate (primary view) and per ontology (secondary view).
    const predicateCounts = new Map<string, number>();
    for (const triple of this.supportingTriples) {
      predicateCounts.set(triple.predicate, (predicateCounts.get(triple.predicate) ?? 0) + 1);
    }
    const ordered = [...predicateCounts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12);

    this.destroyChart();
    this.answerChart = new Chart(this.answerChartCanvas.nativeElement, {
      type: 'bar',
      data: {
        labels: ordered.map(([predicate]) => predicate),
        datasets: [
          {
            label: 'Supporting triples',
            data: ordered.map(([, count]) => count),
            backgroundColor: '#0e7879',
            borderColor: '#0c6566',
            borderWidth: 1
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom' as const },
          title: { display: true, text: 'Triples by predicate' }
        },
        scales: {
          x: { ticks: { autoSkip: false, maxRotation: 45, minRotation: 30 } },
          y: { beginAtZero: true, ticks: { precision: 0 } }
        }
      }
    });
  }
}
