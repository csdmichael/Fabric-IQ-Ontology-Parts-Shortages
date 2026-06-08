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
  analyticsOutline,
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
  OntologyDataQueryResponse,
  OntologyGraphQueryService
} from '../../services/ontology-graph-query.service';

Chart.register(...registerables);

type AnswerTab = 'table' | 'json';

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
    IonSpinner,
    IonSegment,
    IonSegmentButton,
    IonLabel
  ],
  templateUrl: './ontology-data-queries.page.html',
  styleUrl: './ontology-data-queries.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class OntologyDataQueriesPage implements AfterViewInit, OnDestroy {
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
  protected dataColumns: ReadonlyArray<string> = [];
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
      analyticsOutline,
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
    this.dataRows = [];
    this.dataColumns = [];
    this.rawJson = '';
    this.trace = null;
    this.activeTab = 'table';
    this.destroyChart();
    this.changeDetectorRef.markForCheck();

    try {
      const response = await this.ontologyGraphQueryService.askData(question);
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

  protected formatCell(value: unknown): string {
    if (value === null || value === undefined) {
      return '';
    }
    if (typeof value === 'object') {
      try {
        return JSON.stringify(value);
      } catch {
        return String(value);
      }
    }
    if (typeof value === 'number') {
      return Number.isInteger(value) ? value.toLocaleString() : value.toLocaleString(undefined, { maximumFractionDigits: 4 });
    }
    return String(value);
  }

  protected formatHeader(key: string): string {
    return key
      .replace(/[_-]+/g, ' ')
      .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
      .replace(/\b\w/g, (m) => m.toUpperCase());
  }

  private applyResponse(response: OntologyDataQueryResponse): void {
    this.answer = `${response.answer} (topic: ${response.topic}, rows: ${response.rowCount})`;
    this.supportCount = response.rowCount;
    this.dataRows = response.rows;
    this.dataColumns = this.collectColumns(response.rows);
    this.trace = response.trace ?? null;
    this.rawJson = JSON.stringify(response, null, 2);
  }

  private collectColumns(rows: ReadonlyArray<Record<string, unknown>>): string[] {
    const seen = new Map<string, number>();
    for (const row of rows) {
      for (const key of Object.keys(row)) {
        if (!seen.has(key)) {
          seen.set(key, seen.size);
        }
      }
    }
    return [...seen.keys()];
  }

  private destroyChart(): void {
    this.answerChart?.destroy();
    this.answerChart = null;
  }

  private renderChart(): void {
    if (!this.answerChartCanvas || this.activeTab !== 'table') {
      return;
    }
    if (!this.dataRows.length) {
      this.destroyChart();
      return;
    }

    const numericKeys = this.dataColumns.filter((key) =>
      this.dataRows.some((row) => typeof row[key] === 'number' && Number.isFinite(row[key] as number))
    );
    if (!numericKeys.length) {
      this.destroyChart();
      return;
    }

    const labelKey = this.dataColumns.find((key) => !numericKeys.includes(key)) ?? this.dataColumns[0];
    const labels = this.dataRows.map((row, index) => {
      const raw = row[labelKey];
      return raw === null || raw === undefined || raw === '' ? `Row ${index + 1}` : String(raw);
    });

    const palette = ['#0e7879', '#c75a2d', '#1b6c8a', '#8a571b', '#5b1b8a', '#1b8a45', '#8a1b6c'];
    const datasets = numericKeys.slice(0, 4).map((key, index) => ({
      label: this.formatHeader(key),
      data: this.dataRows.map((row) => Number(row[key]) || 0),
      backgroundColor: palette[index % palette.length],
      borderColor: palette[index % palette.length],
      borderWidth: 1
    }));

    this.destroyChart();
    this.answerChart = new Chart(this.answerChartCanvas.nativeElement, {
      type: 'bar',
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom' as const }
        },
        scales: {
          x: { ticks: { autoSkip: true, maxRotation: 45 } },
          y: { beginAtZero: true }
        }
      }
    });
  }
}
