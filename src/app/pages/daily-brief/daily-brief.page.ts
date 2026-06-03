import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import {
  AfterViewInit,
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  ElementRef,
  OnDestroy,
  OnInit,
  ViewChild,
  inject,
  signal
} from '@angular/core';
import {
  IonBadge,
  IonButton,
  IonCheckbox,
  IonContent,
  IonIcon,
  IonModal,
  IonSearchbar,
  IonSpinner
} from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import {
  AlignmentType,
  BorderStyle,
  Document,
  HeadingLevel,
  ImageRun,
  Packer,
  Paragraph,
  Table,
  TableCell,
  TableRow,
  TextRun,
  WidthType
} from 'docx';
import DOMPurify from 'dompurify';
import { saveAs } from 'file-saver';
import { jsPDF } from 'jspdf';
import autoTable from 'jspdf-autotable';
import { marked } from 'marked';
import { addIcons } from 'ionicons';
import {
  cloudOutline,
  calendarOutline,
  documentOutline,
  documentTextOutline,
  flashOutline,
  layersOutline,
  mailOutline,
  pulseOutline,
  refreshOutline,
  sparklesOutline,
  warningOutline
} from 'ionicons/icons';
import { AgentChatService } from '../../services/agent-chat.service';
import {
  IntegrationDataService,
  ShortageBySeverityRow,
  ShortageByPlant,
  ShortageKpi,
  ShortageSeverityCount,
  TopAtRiskPart
} from '../../services/integration-data.service';
import {
  DirectoryUser,
  DailyBriefCachePayload,
  DailyBriefCacheResponse,
  UserManagementService
} from '../../services/user-management.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';

Chart.register(...registerables);

/**
 * Recommended action catalog rendered alongside the severity table. Mirrors
 * the customer severity vocabulary file at `api/config/severity_vocabulary.json`
 * (path codes Path A / Path B / Path C / Path D). Kept in the UI as a static
 * lookup so the brief is self-describing without an extra API round-trip.
 */
interface RecommendedActionDetail {
  readonly pathCode: string;
  readonly pathLabel: string;
  readonly severityBands: string;
  readonly slaWindow: string;
  readonly owners: string;
  readonly description: string;
  readonly expectedImpactUsd: number;
  readonly color: string;
}

interface PlantGroupRow {
  readonly plant: string;
  readonly parts: ReadonlyArray<TopAtRiskPart>;
  readonly totalImpactUsd: number;
  readonly avgRisk: number;
  readonly criticalCount: number;
}

/**
 * Daily Brief page. Auto-loads the Fabric Data Agent with a structured brief
 * prompt on init, and renders curated operational tables (top at-risk parts
 * grouped by plant, shortages by severity, recommended action playbook) from
 * the existing lakehouse topic endpoints. A "Send Email" action collects the
 * brief into a formatted HTML email body and distributes it to the directory
 * users selected in the multi-select modal (all selected by default).
 */
@Component({
  selector: 'app-daily-brief-page',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IonBadge,
    IonButton,
    IonCheckbox,
    IonContent,
    IonIcon,
    IonModal,
    IonSearchbar,
    IonSpinner,
    LoadingPanelComponent
  ],
  templateUrl: './daily-brief.page.html',
  styleUrl: './daily-brief.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class DailyBriefPage implements OnInit, AfterViewInit, OnDestroy {
  private readonly integrationService = inject(IntegrationDataService);
  private readonly chatService = inject(AgentChatService);
  private readonly userService = inject(UserManagementService);
  private readonly sanitizer = inject(DomSanitizer);
  private readonly cdr = inject(ChangeDetectorRef);

  /** ISO-8601 (YYYY-MM-DD) of the date the operator is currently viewing.
   *  Drives the lakehouse cache lookup, the file name on exports, and the
   *  human-readable header label. Defaults to today (local time). */
  protected readonly selectedDate = signal<string>(this.todayIso());
  /** YYYY-MM-DD that the date-picker's ``max`` attribute clamps to so
   *  operators can't ask for a future brief. */
  protected readonly maxBriefDate = this.todayIso();

  /** Date object derived from ``selectedDate()`` (used by export helpers,
   *  date-formatting helpers, and the chart x-axis label). */
  protected get briefDate(): Date {
    return this.parseIsoDate(this.selectedDate());
  }

  /** Long-form date label rendered in the page header and in every export
   *  artefact (PDF cover, Word title, email subject + body). */
  protected get briefDateLabel(): string {
    return new Intl.DateTimeFormat('en-US', {
      weekday: 'long',
      year: 'numeric',
      month: 'long',
      day: 'numeric'
    }).format(this.briefDate);
  }

  /** Rolling window (in days) used for every shortages + parts-at-risk
   *  query and every export. The brief always covers the trailing 30 days
   *  ending on ``selectedDate``. */
  protected static readonly WINDOW_DAYS = 30;

  /** Compact YYYYMMDD lakehouse window for the SQL endpoint. ``dateTo`` is
   *  the selected brief date and ``dateFrom`` is ``WINDOW_DAYS - 1`` days
   *  earlier so the inclusive span is exactly 30 calendar days. */
  protected windowRange(): { dateFrom: string; dateTo: string } {
    const to = this.briefDate;
    const from = new Date(to);
    from.setDate(from.getDate() - (DailyBriefPage.WINDOW_DAYS - 1));
    return {
      dateFrom: this.toYyyymmdd(from),
      dateTo: this.toYyyymmdd(to)
    };
  }

  /** Human label for the rolling window, e.g.
   *  ``"Last 30 days · May 4 – Jun 2, 2026"``. */
  protected get windowRangeLabel(): string {
    const to = this.briefDate;
    const from = new Date(to);
    from.setDate(from.getDate() - (DailyBriefPage.WINDOW_DAYS - 1));
    const fmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' });
    const fmtFull = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
    const fromLabel = from.getFullYear() === to.getFullYear() ? fmt.format(from) : fmtFull.format(from);
    const toLabel = fmtFull.format(to);
    return `Last ${DailyBriefPage.WINDOW_DAYS} days · ${fromLabel} – ${toLabel}`;
  }

  // Data signals
  protected readonly kpis = signal<ReadonlyArray<ShortageKpi>>([]);
  protected readonly severity = signal<ReadonlyArray<ShortageSeverityCount>>([]);
  protected readonly topAtRisk = signal<ReadonlyArray<TopAtRiskPart>>([]);
  protected readonly shortagesBySeverity = signal<ReadonlyArray<ShortageBySeverityRow>>([]);
  protected readonly plantsRollup = signal<ReadonlyArray<ShortageByPlant>>([]);
  protected readonly dataLoading = signal<boolean>(true);
  protected readonly dataError = signal<string | null>(null);

  // Agent narrative
  protected readonly agentSummary = signal<string>('');
  protected readonly agentSummaryHtml = signal<SafeHtml>('');
  protected readonly agentLoading = signal<boolean>(true);
  protected readonly agentError = signal<string | null>(null);
  protected readonly agentSource = signal<'agent' | 'fallback' | 'api' | ''>('');

  // Email modal state
  protected readonly emailModalOpen = signal<boolean>(false);
  protected readonly userListLoading = signal<boolean>(false);
  protected readonly userList = signal<ReadonlyArray<DirectoryUser>>([]);
  protected readonly userListError = signal<string | null>(null);
  protected readonly selectedRecipients = signal<Set<string>>(new Set<string>());
  protected readonly recipientFilter = signal<string>('');
  protected readonly sendingEmail = signal<boolean>(false);
  protected readonly emailStatus = signal<string | null>(null);
  protected readonly emailError = signal<string | null>(null);
  protected readonly emailSubjectDraft = signal<string>('');

  // Document export state (PDF + Word)
  protected readonly exportingPdf = signal<boolean>(false);
  protected readonly exportingWord = signal<boolean>(false);
  protected readonly exportError = signal<string | null>(null);
  protected readonly exportStatus = signal<string | null>(null);

  // Lakehouse cache state (cache.daily_brief delta table)
  /** True when the currently-rendered brief came from the lakehouse cache
   *  rather than a fresh agent + warehouse round-trip. Used to surface a
   *  small "cached" banner in the header. */
  protected readonly cachedView = signal<boolean>(false);
  /** ISO-8601 UTC timestamp of when the cached brief was generated (only
   *  populated when ``cachedView()`` is true). */
  protected readonly cachedGeneratedAt = signal<string | null>(null);
  /** True while the page is force-regenerating (Regenerate button). Used to
   *  show a spinner on the button and disable the export + email actions. */
  protected readonly regenerating = signal<boolean>(false);
  /** True while we're checking the cache on page load / date change. */
  protected readonly cacheLoading = signal<boolean>(false);

  @ViewChild('severityCanvas') private severityCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('plantCanvas') private plantCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  /** Customer playbook (mirrors `api/config/severity_vocabulary.json`). */
  protected readonly recommendedActions: ReadonlyArray<RecommendedActionDetail> = [
    {
      pathCode: 'Path A',
      pathLabel: 'Path A — Expedite Alternate Source',
      severityBands: 'BRICKRED · BLACK',
      slaWindow: '≤ 4 hours',
      owners: 'SBM + Procurement',
      description:
        'Catastrophic / line-down risk. Trigger an alternate-source expedite immediately, escalate to the supplier business manager, and stage approval evidence for SPM sign-off.',
      expectedImpactUsd: 26000,
      color: '#7d1f1c'
    },
    {
      pathCode: 'Path B',
      pathLabel: 'Path B — Pull Regional Buffer Stock',
      severityBands: 'RED',
      slaWindow: '≤ 12 hours',
      owners: 'SCSP + Plant Materials',
      description:
        'Severe shortage. Reallocate inventory from regional buffer or sister-plant safety stock before escalating to expedite. Confirm transfer ETA with the receiving plant.',
      expectedImpactUsd: 12000,
      color: '#b6322e'
    },
    {
      pathCode: 'Path C',
      pathLabel: 'Path C — Re-sequence Production',
      severityBands: 'YELLOW',
      slaWindow: '≤ 48 hours',
      owners: 'MFG + PMO',
      description:
        'Moderate impact. Re-sequence the production schedule to absorb the gap while replenishment is in flight. Document the demand-shaping rationale for audit.',
      expectedImpactUsd: 5000,
      color: '#d6a824'
    },
    {
      pathCode: 'Path D',
      pathLabel: 'Path D — Monitor Only',
      severityBands: 'GREEN',
      slaWindow: '≤ 120 hours',
      owners: 'Planning Watch List',
      description:
        'Sub-tier issue. No active intervention required; keep the part on the planning watch list and confirm replenishment lands before the need date.',
      expectedImpactUsd: 1000,
      color: '#179a8c'
    }
  ];

  constructor() {
    addIcons({
      calendarOutline,
      cloudOutline,
      documentOutline,
      documentTextOutline,
      flashOutline,
      layersOutline,
      mailOutline,
      pulseOutline,
      refreshOutline,
      sparklesOutline,
      warningOutline
    });
  }

  async ngOnInit(): Promise<void> {
    await this.loadForDate(this.selectedDate(), { force: false });
  }

  ngAfterViewInit(): void {
    // First render is also kicked off after the data loads, but try once here
    // in case the data already arrived.
    setTimeout(() => this.renderCharts(), 0);
  }

  ngOnDestroy(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
  }

  // -------------------------------------------------------------------------
  // Date filter + cache orchestration
  // -------------------------------------------------------------------------

  /**
   * Handle the ``<input type="date">`` change event. Clamps to today (UTC)
   * and triggers a cache-first reload for the new date.
   */
  protected async onDateChange(value: string): Promise<void> {
    const iso = (value || '').trim();
    if (!iso || iso === this.selectedDate()) {
      return;
    }
    // Clamp to today -- the input ``max`` attribute already prevents this,
    // but defend against direct typing in browsers that don't honour it.
    const safe = iso > this.maxBriefDate ? this.maxBriefDate : iso;
    this.selectedDate.set(safe);
    await this.loadForDate(safe, { force: false });
  }

  /**
   * Force-regenerate today's (or the selected day's) brief: skip the cache,
   * re-query the warehouse, re-prompt the agent, then persist the new
   * payload back into the cache. Bound to the Regenerate button.
   */
  protected async regenerate(): Promise<void> {
    if (this.regenerating()) {
      return;
    }
    this.regenerating.set(true);
    try {
      await this.loadForDate(this.selectedDate(), { force: true });
    } finally {
      this.regenerating.set(false);
      this.cdr.markForCheck();
    }
  }

  /**
   * Unified loader. If ``force`` is false we look up the lakehouse cache
   * first and hydrate the page from it; otherwise we run the full
   * warehouse + agent pipeline and persist the result.
   */
  private async loadForDate(
    iso: string,
    { force }: { force: boolean }
  ): Promise<void> {
    this.cachedView.set(false);
    this.cachedGeneratedAt.set(null);

    if (!force) {
      this.cacheLoading.set(true);
      try {
        const cached = await this.userService.getCachedDailyBrief(iso);
        if (cached && cached.cached && cached.payload) {
          this.applyCachedPayload(cached);
          return;
        }
      } catch {
        // Cache lookup failed -- not fatal, just fall through to a live load.
      } finally {
        this.cacheLoading.set(false);
      }
    }

    // Cache miss (or force-regenerate): run the live pipeline.
    this.agentSummary.set('');
    this.agentSummaryHtml.set('');
    await Promise.all([this.loadOperationalData(), this.loadAgentSummary()]);

    // Best-effort persist; ignore failures so the UI still renders.
    try {
      const persisted = await this.persistCacheForCurrentView();
      if (persisted) {
        this.cachedGeneratedAt.set(new Date().toISOString());
      }
    } catch {
      // ignore
    }
  }

  /** Legacy entry point still bound to the Refresh button -- now equivalent
   *  to the force-regenerate flow. */
  protected async refresh(): Promise<void> {
    await this.regenerate();
  }

  /** Build the cache payload from the currently-rendered signals so the
   *  page can be rehydrated from a cache row without re-querying. */
  private buildCachePayload(): DailyBriefCachePayload {
    return {
      kpis: this.kpis(),
      severity: this.severity(),
      topAtRisk: this.topAtRisk(),
      shortagesBySeverity: this.shortagesBySeverity(),
      plantsRollup: this.plantsRollup()
    };
  }

  /** Persist the current view to the lakehouse cache. Returns ``true`` when
   *  the server confirms a write, ``false`` otherwise (cache disabled or
   *  network error -- in which case the UI keeps working). */
  private async persistCacheForCurrentView(): Promise<boolean> {
    if (this.dataError() || this.agentError()) {
      // Don't cache a half-broken brief -- next visitor would see stale data.
      return false;
    }
    try {
      const result = await this.userService.saveCachedDailyBrief({
        briefDate: this.selectedDate(),
        summary: this.agentSummary(),
        agentSource: this.agentSource() || '',
        payload: this.buildCachePayload()
      });
      return !!result?.persisted;
    } catch {
      return false;
    }
  }

  /** Hydrate the page signals from a cached brief response. */
  private applyCachedPayload(cached: DailyBriefCacheResponse): void {
    const payload = (cached.payload ?? {}) as Record<string, unknown>;
    this.kpis.set(
      (payload['kpis'] as ReadonlyArray<ShortageKpi> | undefined) ?? []
    );
    this.severity.set(
      (payload['severity'] as ReadonlyArray<ShortageSeverityCount> | undefined) ?? []
    );
    this.topAtRisk.set(
      (payload['topAtRisk'] as ReadonlyArray<TopAtRiskPart> | undefined) ?? []
    );
    this.shortagesBySeverity.set(
      (payload['shortagesBySeverity'] as ReadonlyArray<ShortageBySeverityRow> | undefined) ?? []
    );
    this.plantsRollup.set(
      (payload['plantsRollup'] as ReadonlyArray<ShortageByPlant> | undefined) ?? []
    );
    this.agentSummary.set(cached.summary || '');
    this.agentSummaryHtml.set(this.renderMarkdown(cached.summary || ''));
    this.agentSource.set((cached.agentSource as 'agent' | 'fallback' | 'api') || 'api');
    this.cachedView.set(true);
    this.cachedGeneratedAt.set(cached.generatedAtUtc || null);
    this.dataLoading.set(false);
    this.dataError.set(null);
    this.agentLoading.set(false);
    this.agentError.set(null);
    this.cdr.markForCheck();
    setTimeout(() => this.renderCharts(), 0);
  }

  /** Render the cached-on label in human terms (e.g. "5 min ago"). */
  protected cachedAgeLabel(): string {
    const ts = this.cachedGeneratedAt();
    if (!ts) return '';
    const generated = new Date(ts).getTime();
    if (!Number.isFinite(generated)) return '';
    const deltaSec = Math.max(0, Math.round((Date.now() - generated) / 1000));
    if (deltaSec < 60) return 'just now';
    const min = Math.round(deltaSec / 60);
    if (min < 60) return `${min} min ago`;
    const hr = Math.round(min / 60);
    if (hr < 24) return `${hr} h ago`;
    const day = Math.round(hr / 24);
    return `${day} d ago`;
  }

  // -------------------------------------------------------------------------
  // Data loading
  // -------------------------------------------------------------------------

  private async loadOperationalData(): Promise<void> {
    this.dataLoading.set(true);
    this.dataError.set(null);
    try {
      // Every shortage + at-risk query runs against the same trailing-30-day
      // lakehouse window so the page, the agent prompt, and every export
      // artefact (PDF/Word/email) describe the same dataset.
      const range = this.windowRange();
      const [kpis, severity, topAtRisk, shortagesBySeverity, plants] = await Promise.all([
        this.integrationService.getShortageKpis(range),
        this.integrationService.getShortageSeverity(range),
        this.integrationService.getTopAtRiskParts(range),
        this.integrationService.getShortagesBySeverity(range),
        this.integrationService.getShortagesByPlant(range)
      ]);
      this.kpis.set(kpis ?? []);
      this.severity.set(severity ?? []);
      this.topAtRisk.set(topAtRisk ?? []);
      this.shortagesBySeverity.set(shortagesBySeverity ?? []);
      this.plantsRollup.set(plants ?? []);
    } catch (err) {
      this.dataError.set(`Failed to load operational data: ${(err as Error).message}`);
    } finally {
      this.dataLoading.set(false);
      this.cdr.markForCheck();
      setTimeout(() => this.renderCharts(), 0);
    }
  }

  private async loadAgentSummary(): Promise<void> {
    this.agentLoading.set(true);
    this.agentError.set(null);
    const prompt = this.buildBriefPrompt();
    try {
      const result = await this.chatService.sendPrompt({
        prompt,
        tool: 'fabric-data-agent'
      });
      const cleaned = (result.response ?? '').trim();
      this.agentSummary.set(cleaned);
      this.agentSummaryHtml.set(this.renderMarkdown(cleaned));
      this.agentSource.set(result.source);
    } catch (err) {
      this.agentError.set(`Failed to load AI summary: ${(err as Error).message}`);
    } finally {
      this.agentLoading.set(false);
      this.cdr.markForCheck();
    }
  }

  private buildBriefPrompt(): string {
    const window = this.windowRangeLabel;
    return [
      'You are preparing the daily parts-shortages operations brief.',
      `The dashboard data covers the trailing 30-day window (${window}).`,
      'Write a concise executive summary (4-6 bullet points) covering:',
      '  1. Overall posture of open shortages over the last 30 days (counts by severity band).',
      '  2. The top 2-3 plants carrying the most risk in that window.',
      '  3. The dominant recommended clearing path (Path A / B / C / D) and why.',
      '  4. One supplier or material trend worth watching in the next 24 hours.',
      'Use plain business language. Do not mention table names, columns, SQL, OneLake, or Fabric.',
      'Reference severity bands (BRICKRED, BLACK, RED, YELLOW, GREEN) and clearing paths by name.',
      'Keep the entire response under 200 words.'
    ].join('\n');
  }

  // -------------------------------------------------------------------------
  // Derived views
  // -------------------------------------------------------------------------

  protected readonly criticalShortageCount = (): number => {
    return this.shortagesBySeverity().filter((row) =>
      ['BRICKRED', 'BLACK'].includes((row.severityBand || '').toUpperCase())
    ).length;
  };

  protected readonly highShortageCount = (): number => {
    return this.shortagesBySeverity().filter((row) => (row.severityBand || '').toUpperCase() === 'RED').length;
  };

  protected readonly mediumShortageCount = (): number => {
    return this.shortagesBySeverity().filter((row) =>
      ['YELLOW', 'AMBER'].includes((row.severityBand || '').toUpperCase())
    ).length;
  };

  protected readonly totalImpactUsd = (): number => {
    return this.topAtRisk().reduce((acc, row) => acc + (row.impactUsd || 0), 0);
  };

  /** Top 10 at-risk parts grouped by plant. */
  protected readonly topAtRiskByPlant = (): ReadonlyArray<PlantGroupRow> => {
    const top10 = [...this.topAtRisk()]
      .sort((a, b) => (b.risk ?? 0) - (a.risk ?? 0))
      .slice(0, 10);
    const grouped = new Map<string, TopAtRiskPart[]>();
    for (const row of top10) {
      const key = row.plant || '—';
      const bucket = grouped.get(key) ?? [];
      bucket.push(row);
      grouped.set(key, bucket);
    }
    const out: PlantGroupRow[] = [];
    for (const [plant, parts] of grouped) {
      const totalImpactUsd = parts.reduce((s, p) => s + (p.impactUsd || 0), 0);
      const avgRisk = parts.reduce((s, p) => s + (p.risk || 0), 0) / parts.length;
      const criticalCount = parts.filter((p) => (p.risk || 0) >= 0.8).length;
      out.push({ plant, parts, totalImpactUsd, avgRisk, criticalCount });
    }
    return out.sort((a, b) => b.totalImpactUsd - a.totalImpactUsd);
  };

  /** Shortages sorted by severity weight (worst → best). */
  protected readonly shortagesSortedBySeverity = (): ReadonlyArray<ShortageBySeverityRow> => {
    return [...this.shortagesBySeverity()]
      .sort((a, b) => (b.severityWeight ?? 0) - (a.severityWeight ?? 0))
      .slice(0, 25);
  };

  protected severityToneClass(band: string | undefined): string {
    const upper = (band || '').toUpperCase();
    if (upper === 'BRICKRED') return 'sev-brickred';
    if (upper === 'BLACK') return 'sev-black';
    if (upper === 'RED') return 'sev-red';
    if (upper === 'YELLOW' || upper === 'AMBER') return 'sev-yellow';
    if (upper === 'GREEN') return 'sev-green';
    return 'sev-default';
  }

  protected currency(value: number): string {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: 'USD',
      maximumFractionDigits: 0
    }).format(value || 0);
  }

  protected percent(value: number): string {
    return `${((value || 0) * 100).toFixed(1)}%`;
  }

  // -------------------------------------------------------------------------
  // Charts (rendered to canvases in the high-level summary card)
  // -------------------------------------------------------------------------

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
    this.renderSeverityPie();
    this.renderPlantBar();
  }

  private renderSeverityPie(): void {
    const canvas = this.severityCanvas?.nativeElement;
    if (!canvas) {
      return;
    }
    const data = this.severity();
    if (data.length === 0) {
      return;
    }
    const chart = new Chart(canvas, {
      type: 'pie',
      data: {
        labels: data.map((d) => d.severity),
        datasets: [
          {
            data: data.map((d) => d.count),
            backgroundColor: data.map((d) => d.color || '#888'),
            borderColor: '#ffffff',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { font: { size: 11 } } } }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderPlantBar(): void {
    const canvas = this.plantCanvas?.nativeElement;
    if (!canvas) {
      return;
    }
    const data = [...this.plantsRollup()]
      .sort((a, b) => (b.open ?? 0) + (b.atRisk ?? 0) - ((a.open ?? 0) + (a.atRisk ?? 0)))
      .slice(0, 8);
    if (data.length === 0) {
      return;
    }
    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: data.map((d) => d.plant),
        datasets: [
          {
            label: 'Open',
            data: data.map((d) => d.open ?? 0),
            backgroundColor: '#3b82f6'
          },
          {
            label: 'At Risk',
            data: data.map((d) => d.atRisk ?? 0),
            backgroundColor: '#b6322e'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom' } },
        scales: {
          x: { stacked: true, ticks: { font: { size: 10 } } },
          y: { stacked: true, beginAtZero: true }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  /**
   * Render the severity pie + plant bar to dedicated off-screen canvases at
   * sensible aspect ratios (pie ~5:4, bar ~8:5) and return their PNG data
   * URIs alongside the canvas dimensions. The PDF exporter uses these to
   * place the images while preserving each chart's native aspect ratio --
   * the live on-screen canvases are pinned to a short/wide 180px frame
   * which would otherwise squash the pie into a flat ellipse.
   */
  private renderExportCharts(): {
    sev: { dataUrl: string; width: number; height: number };
    plant: { dataUrl: string; width: number; height: number };
  } {
    const empty = { dataUrl: '', width: 0, height: 0 };
    return {
      sev: this.renderOffscreenSeverityPie() ?? empty,
      plant: this.renderOffscreenPlantBar() ?? empty
    };
  }

  private renderOffscreenSeverityPie():
    | { dataUrl: string; width: number; height: number }
    | null {
    const data = this.severity();
    if (data.length === 0) {
      return null;
    }
    const width = 500;
    const height = 400; // 5:4
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const chart = new Chart(canvas, {
      type: 'pie',
      data: {
        labels: data.map((d) => d.severity),
        datasets: [
          {
            data: data.map((d) => d.count),
            backgroundColor: data.map((d) => d.color || '#888'),
            borderColor: '#ffffff',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: false,
        animation: false,
        plugins: { legend: { position: 'bottom', labels: { font: { size: 11 } } } }
      }
    });
    try {
      const dataUrl = canvas.toDataURL('image/png');
      return { dataUrl, width, height };
    } catch {
      return null;
    } finally {
      chart.destroy();
    }
  }

  private renderOffscreenPlantBar():
    | { dataUrl: string; width: number; height: number }
    | null {
    const data = [...this.plantsRollup()]
      .sort((a, b) => (b.open ?? 0) + (b.atRisk ?? 0) - ((a.open ?? 0) + (a.atRisk ?? 0)))
      .slice(0, 8);
    if (data.length === 0) {
      return null;
    }
    const width = 800;
    const height = 500; // 8:5
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: data.map((d) => d.plant),
        datasets: [
          {
            label: 'Open',
            data: data.map((d) => d.open ?? 0),
            backgroundColor: '#3b82f6'
          },
          {
            label: 'At Risk',
            data: data.map((d) => d.atRisk ?? 0),
            backgroundColor: '#b6322e'
          }
        ]
      },
      options: {
        responsive: false,
        animation: false,
        plugins: { legend: { position: 'bottom' } },
        scales: {
          x: { stacked: true, ticks: { font: { size: 10 } } },
          y: { stacked: true, beginAtZero: true }
        }
      }
    });
    try {
      const dataUrl = canvas.toDataURL('image/png');
      return { dataUrl, width, height };
    } catch {
      return null;
    } finally {
      chart.destroy();
    }
  }

  // -------------------------------------------------------------------------
  // Markdown rendering helpers (used for the agent narrative card)
  // -------------------------------------------------------------------------

  private renderMarkdown(value: string): SafeHtml {
    const html = String(marked.parse(value || '', { async: false }) ?? '');
    const sanitized = DOMPurify.sanitize(html, { USE_PROFILES: { html: true } });
    return this.sanitizer.bypassSecurityTrustHtml(sanitized);
  }

  // -------------------------------------------------------------------------
  // Email distribution
  // -------------------------------------------------------------------------

  protected async openEmailModal(): Promise<void> {
    this.emailStatus.set(null);
    this.emailError.set(null);
    this.recipientFilter.set('');
    const subject = `Daily Parts Shortage Brief — ${this.briefDateLabel}`;
    this.emailSubjectDraft.set(subject);
    this.emailModalOpen.set(true);
    if (this.userList().length === 0) {
      this.userListLoading.set(true);
      this.userListError.set(null);
      try {
        const users = await this.userService.listUsers();
        this.userList.set(users);
        // Default: select every directory user.
        const all = new Set<string>(users.map((u) => u.email));
        this.selectedRecipients.set(all);
      } catch (err) {
        this.userListError.set(
          `Failed to load users: ${(err as Error).message}. Only app owners can pull the directory; ` +
            'verify your role before sending email.'
        );
      } finally {
        this.userListLoading.set(false);
        this.cdr.markForCheck();
      }
    } else {
      // Re-select everyone every time the modal opens (per spec: default all).
      const all = new Set<string>(this.userList().map((u) => u.email));
      this.selectedRecipients.set(all);
    }
  }

  protected closeEmailModal(): void {
    this.emailModalOpen.set(false);
  }

  protected isRecipientSelected(email: string): boolean {
    return this.selectedRecipients().has(email);
  }

  protected toggleRecipient(email: string, value: boolean): void {
    const next = new Set(this.selectedRecipients());
    if (value) {
      next.add(email);
    } else {
      next.delete(email);
    }
    this.selectedRecipients.set(next);
  }

  protected selectAllRecipients(): void {
    this.selectedRecipients.set(new Set<string>(this.userList().map((u) => u.email)));
  }

  protected clearAllRecipients(): void {
    this.selectedRecipients.set(new Set<string>());
  }

  protected onRecipientFilter(value: Event | string): void {
    const next =
      typeof value === 'string'
        ? value
        : ((value as CustomEvent<{ value?: string }>).detail?.value ?? '');
    this.recipientFilter.set(next ?? '');
  }

  protected filteredUsers(): ReadonlyArray<DirectoryUser> {
    const needle = (this.recipientFilter() || '').toLowerCase().trim();
    if (!needle) {
      return this.userList();
    }
    return this.userList().filter(
      (u) =>
        (u.email || '').toLowerCase().includes(needle) ||
        (u.name || '').toLowerCase().includes(needle) ||
        (u.role || '').toLowerCase().includes(needle)
    );
  }

  protected selectedRecipientCount(): number {
    return this.selectedRecipients().size;
  }

  protected async sendBriefEmail(): Promise<void> {
    if (this.sendingEmail()) {
      return;
    }
    const recipients = Array.from(this.selectedRecipients()).filter((e) => !!e);
    if (recipients.length === 0) {
      this.emailError.set('Select at least one recipient.');
      return;
    }
    const subject = (this.emailSubjectDraft() || '').trim() ||
      `Daily Parts Shortage Brief — ${this.briefDateLabel}`;
    const html = this.buildEmailHtml();

    this.sendingEmail.set(true);
    this.emailError.set(null);
    this.emailStatus.set(null);
    try {
      const result = await this.userService.sendBriefEmail({
        recipients,
        subject,
        htmlBody: html,
        textBody: this.buildEmailPlainText()
      });
      const sent = result.sentCount ?? recipients.length;
      const failed = result.failedCount ?? 0;
      if (failed > 0) {
        this.emailStatus.set(
          `Brief delivered to ${sent} recipient(s). ${failed} failed — check the API log for details.`
        );
      } else {
        this.emailStatus.set(`Brief delivered to ${sent} recipient(s).`);
      }
    } catch (err) {
      this.emailError.set(`Failed to send brief email: ${(err as Error).message}`);
    } finally {
      this.sendingEmail.set(false);
      this.cdr.markForCheck();
    }
  }

  // -------------------------------------------------------------------------
  // Email body builders (HTML + plain text)
  // -------------------------------------------------------------------------

  /**
   * Build a self-contained HTML email body. Charts are rendered to PNG data
   * URIs from the live <canvas> elements via `toDataURL()` so the same
   * graphics the user sees on screen ship inside the email — no remote
   * image references, no email-client image proxy issues.
   */
  private buildEmailHtml(): string {
    const sevImg = this.canvasToImg(this.severityCanvas?.nativeElement, 'Severity mix');
    const plantImg = this.canvasToImg(this.plantCanvas?.nativeElement, 'Plant load');
    const summaryHtml = this.escapeHtml(this.agentSummary())
      .replace(/\n+/g, '<br/>');

    const headerStyle =
      'font-family:Segoe UI,Helvetica,Arial,sans-serif;color:#202020;line-height:1.5;';
    const tableStyle =
      'width:100%;border-collapse:collapse;font-family:Segoe UI,Helvetica,Arial,sans-serif;font-size:13px;';
    const thStyle =
      'background:#f1f5f9;border:1px solid #cbd5e1;padding:6px 8px;text-align:left;font-weight:600;';
    const tdStyle = 'border:1px solid #cbd5e1;padding:6px 8px;vertical-align:top;';

    const kpiCards = this.kpis()
      .slice(0, 4)
      .map((k) => {
        const value = this.formatKpi(k);
        return `
          <td style="${tdStyle}background:#fafafa;width:25%;text-align:center;">
            <div style="font-size:11px;color:#475569;text-transform:uppercase;letter-spacing:.05em;">${this.escapeHtml(
              k.label
            )}</div>
            <div style="font-size:22px;font-weight:700;color:#0f172a;margin-top:4px;">${this.escapeHtml(
              value
            )}</div>
            <div style="font-size:11px;color:#64748b;margin-top:2px;">${this.escapeHtml(k.unit || '')}</div>
          </td>`;
      })
      .join('');

    const topAtRiskRows = this.topAtRiskByPlant()
      .map((group) => {
        const partRows = group.parts
          .map(
            (p) => `
            <tr>
              <td style="${tdStyle}">${this.escapeHtml(p.partNumber)}</td>
              <td style="${tdStyle}">${this.escapeHtml(p.description)}</td>
              <td style="${tdStyle}">${this.escapeHtml(p.supplier)}</td>
              <td style="${tdStyle}text-align:right;">${this.percent(p.risk)}</td>
              <td style="${tdStyle}text-align:right;">${this.escapeHtml(String(p.onHandDays ?? '—'))} d</td>
              <td style="${tdStyle}">${this.escapeHtml(p.recommendedPath || '—')}</td>
              <td style="${tdStyle}text-align:right;">${this.currency(p.impactUsd)}</td>
            </tr>`
          )
          .join('');
        return `
          <tr>
            <td colspan="7" style="${tdStyle}background:#e2e8f0;font-weight:600;">
              Plant ${this.escapeHtml(group.plant)} · ${group.parts.length} part(s) · ${this.currency(
              group.totalImpactUsd
            )} impact
            </td>
          </tr>
          ${partRows}`;
      })
      .join('');

    const severityRows = this.shortagesSortedBySeverity()
      .slice(0, 15)
      .map(
        (row) => `
          <tr>
            <td style="${tdStyle}"><strong style="color:${this.escapeHtml(
              row.severityColor || '#222'
            )};">${this.escapeHtml(row.severityBand)}</strong> (${this.escapeHtml(row.severity)})</td>
            <td style="${tdStyle}">${this.escapeHtml(row.partNumber)}</td>
            <td style="${tdStyle}">${this.escapeHtml(row.plant)}</td>
            <td style="${tdStyle}">${this.escapeHtml(row.supplier)}</td>
            <td style="${tdStyle}text-align:right;">${this.escapeHtml(String(row.daysUntilNeeded ?? '—'))} d</td>
            <td style="${tdStyle}">${this.escapeHtml(row.recommendedPath || '—')}</td>
            <td style="${tdStyle}text-align:right;">${this.currency(row.expectedImpactUsd)}</td>
          </tr>`
      )
      .join('');

    const actionRows = this.recommendedActions
      .map(
        (a) => `
          <tr>
            <td style="${tdStyle}"><strong style="color:${a.color};">${this.escapeHtml(a.pathCode)}</strong></td>
            <td style="${tdStyle}">${this.escapeHtml(a.pathLabel)}</td>
            <td style="${tdStyle}">${this.escapeHtml(a.severityBands)}</td>
            <td style="${tdStyle}">${this.escapeHtml(a.slaWindow)}</td>
            <td style="${tdStyle}">${this.escapeHtml(a.owners)}</td>
            <td style="${tdStyle}">${this.escapeHtml(a.description)}</td>
          </tr>`
      )
      .join('');

    return `<!DOCTYPE html>
<html><head><meta charset="utf-8"/><title>Daily Parts Shortage Brief</title></head>
<body style="${headerStyle}background:#f8fafc;padding:16px;margin:0;">
  <div style="max-width:880px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:24px;">
    <h1 style="margin:0 0 4px 0;font-size:22px;color:#0f172a;">Daily Parts Shortage Brief</h1>
    <p style="margin:0 0 4px 0;color:#475569;">${this.escapeHtml(this.briefDateLabel)}</p>
    <p style="margin:0 0 16px 0;color:#64748b;font-size:12px;">${this.escapeHtml(this.windowRangeLabel)}</p>

    <h2 style="font-size:16px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:4px;margin:24px 0 12px;">1 · High-level summary</h2>
    <div style="background:#f8fafc;border:1px solid #e2e8f0;padding:12px;border-radius:6px;color:#0f172a;font-size:13px;">
      ${summaryHtml || '<em>No AI summary available.</em>'}
    </div>
    <table style="${tableStyle}margin-top:12px;border:1px solid #cbd5e1;border-collapse:separate;border-spacing:6px;">
      <tr>${kpiCards}</tr>
    </table>
    <table style="${tableStyle}margin-top:16px;">
      <tr>
        <td style="width:50%;padding:8px;vertical-align:top;text-align:center;">
          <div style="font-weight:600;margin-bottom:6px;">Severity mix</div>
          ${sevImg}
        </td>
        <td style="width:50%;padding:8px;vertical-align:top;text-align:center;">
          <div style="font-weight:600;margin-bottom:6px;">Plant load (open vs at-risk)</div>
          ${plantImg}
        </td>
      </tr>
    </table>

    <h2 style="font-size:16px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:4px;margin:24px 0 12px;">2 · Top 10 parts at risk (grouped by plant)</h2>
    <table style="${tableStyle}">
      <thead>
        <tr>
          <th style="${thStyle}">Part</th>
          <th style="${thStyle}">Description</th>
          <th style="${thStyle}">Supplier</th>
          <th style="${thStyle}">Risk</th>
          <th style="${thStyle}">On-hand</th>
          <th style="${thStyle}">Path</th>
          <th style="${thStyle}">Impact (USD)</th>
        </tr>
      </thead>
      <tbody>${topAtRiskRows || `<tr><td colspan="7" style="${tdStyle}"><em>No top at-risk parts available.</em></td></tr>`}</tbody>
    </table>

    <h2 style="font-size:16px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:4px;margin:24px 0 12px;">3 · Shortages by severity</h2>
    <table style="${tableStyle}">
      <thead>
        <tr>
          <th style="${thStyle}">Severity</th>
          <th style="${thStyle}">Part</th>
          <th style="${thStyle}">Plant</th>
          <th style="${thStyle}">Supplier</th>
          <th style="${thStyle}">Days to need</th>
          <th style="${thStyle}">Recommended path</th>
          <th style="${thStyle}">Expected impact</th>
        </tr>
      </thead>
      <tbody>${severityRows || `<tr><td colspan="7" style="${tdStyle}"><em>No shortages found.</em></td></tr>`}</tbody>
    </table>

    <h2 style="font-size:16px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:4px;margin:24px 0 12px;">4 · Recommended action playbook</h2>
    <table style="${tableStyle}">
      <thead>
        <tr>
          <th style="${thStyle}">Path</th>
          <th style="${thStyle}">Action</th>
          <th style="${thStyle}">Severity bands</th>
          <th style="${thStyle}">SLA window</th>
          <th style="${thStyle}">Owners</th>
          <th style="${thStyle}">Description</th>
        </tr>
      </thead>
      <tbody>${actionRows}</tbody>
    </table>

    <p style="font-size:11px;color:#64748b;margin-top:24px;border-top:1px solid #e2e8f0;padding-top:8px;">
      Generated automatically by Fabric IQ · Parts Shortage Intelligence.
      AI summary is grounded by the Microsoft Fabric Data Agent against the parts-shortages warehouse.
    </p>
  </div>
</body></html>`;
  }

  private buildEmailPlainText(): string {
    const lines: string[] = [];
    lines.push(`Daily Parts Shortage Brief — ${this.briefDateLabel}`);
    lines.push('');
    lines.push('1. High-level summary');
    lines.push(this.agentSummary() || '(no summary available)');
    lines.push('');
    lines.push('2. Top parts at risk (grouped by plant):');
    for (const group of this.topAtRiskByPlant()) {
      lines.push(`  Plant ${group.plant} — ${group.parts.length} part(s), ${this.currency(group.totalImpactUsd)}`);
      for (const p of group.parts) {
        lines.push(
          `    • ${p.partNumber} (${p.description}) supplier=${p.supplier} risk=${this.percent(p.risk)} path=${p.recommendedPath}`
        );
      }
    }
    lines.push('');
    lines.push('3. Shortages by severity (top 15):');
    for (const r of this.shortagesSortedBySeverity().slice(0, 15)) {
      lines.push(
        `  ${r.severityBand}/${r.severity}: ${r.partNumber} @ ${r.plant} (supplier ${r.supplier}) — path ${r.recommendedPath} impact ${this.currency(r.expectedImpactUsd)}`
      );
    }
    lines.push('');
    lines.push('4. Recommended action playbook:');
    for (const a of this.recommendedActions) {
      lines.push(`  ${a.pathCode} — ${a.pathLabel} | ${a.severityBands} | ${a.slaWindow} | ${a.owners}`);
      lines.push(`    ${a.description}`);
    }
    return lines.join('\n');
  }

  private canvasToImg(canvas: HTMLCanvasElement | undefined, alt: string): string {
    if (!canvas) {
      return '';
    }
    try {
      const dataUrl = canvas.toDataURL('image/png');
      return `<img src="${dataUrl}" alt="${this.escapeHtml(alt)}" style="max-width:380px;border:1px solid #e2e8f0;border-radius:6px;"/>`;
    } catch {
      return '';
    }
  }

  private escapeHtml(value: string | number | undefined | null): string {
    if (value === undefined || value === null) {
      return '';
    }
    return String(value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  private formatKpi(kpi: ShortageKpi): string {
    const v = kpi.value ?? 0;
    switch (kpi.format) {
      case 'percent':
        return `${(v * 100).toFixed(1)}%`;
      case 'currency':
        return this.currency(v);
      case 'decimal':
        return v.toFixed(2);
      case 'integer':
      default:
        return Math.round(v).toLocaleString();
    }
  }

  protected trackByEmail(_idx: number, user: DirectoryUser): string {
    return user.email;
  }

  protected trackBySeverityRow(_idx: number, row: ShortageBySeverityRow): string {
    return row.shortageId || `${row.partNumber}-${row.plant}`;
  }

  protected trackByPlant(_idx: number, row: PlantGroupRow): string {
    return row.plant;
  }

  // -------------------------------------------------------------------------
  // Document exports (PDF + Word) -- include charts, KPIs, and all tables
  // -------------------------------------------------------------------------

  /**
   * Export the brief as a paginated PDF using jsPDF + jspdf-autotable. Chart
   * canvases are embedded as PNG images (text-selectable everywhere else).
   */
  protected async exportToPdf(): Promise<void> {
    if (this.exportingPdf()) {
      return;
    }
    this.exportingPdf.set(true);
    this.exportError.set(null);
    this.exportStatus.set(null);
    try {
      const doc = new jsPDF({ unit: 'pt', format: 'a4', orientation: 'portrait' });
      const pageWidth = doc.internal.pageSize.getWidth();
      const margin = 36;
      let y = margin;

      // Title block
      doc.setFontSize(18);
      doc.setTextColor(15, 23, 42);
      doc.text('Daily Parts Shortage Brief', margin, y);
      y += 18;
      doc.setFontSize(11);
      doc.setTextColor(71, 85, 105);
      doc.text(this.briefDateLabel, margin, y);
      y += 14;
      doc.setFontSize(9);
      doc.setTextColor(100, 116, 139);
      doc.text(this.windowRangeLabel, margin, y);
      y += 18;

      // 1) Executive summary
      doc.setFontSize(13);
      doc.setTextColor(15, 23, 42);
      doc.text('1 · Executive Summary', margin, y);
      y += 14;
      doc.setFontSize(10);
      doc.setTextColor(30, 41, 59);
      const summaryText = this.agentSummary() || '(no AI summary available)';
      const summaryLines = doc.splitTextToSize(summaryText, pageWidth - margin * 2);
      doc.text(summaryLines as string[], margin, y);
      y += (summaryLines as string[]).length * 12 + 8;

      // KPI strip (4 tiles in one row)
      const kpiRow = [
        ['Critical (BRICKRED/BLACK)', String(this.criticalShortageCount())],
        ['High (RED)', String(this.highShortageCount())],
        ['Medium (YELLOW)', String(this.mediumShortageCount())],
        ['Top-10 expected impact', this.currency(this.totalImpactUsd())]
      ];
      autoTable(doc, {
        startY: y,
        head: [kpiRow.map((c) => c[0])],
        body: [kpiRow.map((c) => c[1])],
        styles: { fontSize: 9, halign: 'center' },
        headStyles: { fillColor: [241, 245, 249], textColor: [51, 65, 85], fontStyle: 'bold' },
        margin: { left: margin, right: margin }
      });
      y = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 14;

      // Embed charts side-by-side. The live on-screen canvases are pinned
      // to a short/wide 180px frame which makes the pie render as a flat
      // ellipse, so we re-render both charts to dedicated off-screen
      // canvases at sensible aspect ratios (pie ~5:4, bar ~8:5) and
      // preserve each chart's native aspect ratio when placing it.
      const exportCharts = this.renderExportCharts();
      const sev = exportCharts.sev;
      const plant = exportCharts.plant;
      if (sev.dataUrl || plant.dataUrl) {
        const slotW = (pageWidth - margin * 2 - 16) / 2;
        const sevH = sev.dataUrl ? slotW * (sev.height / sev.width) : 0;
        const plantH = plant.dataUrl ? slotW * (plant.height / plant.width) : 0;
        const blockH = Math.max(sevH, plantH);
        if (y + blockH + 24 > doc.internal.pageSize.getHeight() - margin) {
          doc.addPage();
          y = margin;
        }
        doc.setFontSize(11);
        doc.setTextColor(15, 23, 42);
        if (sev.dataUrl) {
          doc.text('Severity mix', margin, y);
          doc.addImage(sev.dataUrl, 'PNG', margin, y + 6, slotW, sevH);
        }
        if (plant.dataUrl) {
          doc.text('Plant load (open vs at-risk)', margin + slotW + 16, y);
          doc.addImage(plant.dataUrl, 'PNG', margin + slotW + 16, y + 6, slotW, plantH);
        }
        y += blockH + 24;
      }

      // 2) Top 10 at-risk parts (flat, with plant column for PDF readability)
      if (y + 60 > doc.internal.pageSize.getHeight() - margin) {
        doc.addPage();
        y = margin;
      }
      doc.setFontSize(13);
      doc.setTextColor(15, 23, 42);
      doc.text('2 · Top 10 Parts at Risk (grouped by plant)', margin, y);
      y += 8;
      const topRows: string[][] = [];
      for (const group of this.topAtRiskByPlant()) {
        topRows.push([
          `Plant ${group.plant} — ${group.parts.length} part(s) · ${this.currency(group.totalImpactUsd)}`,
          '', '', '', '', '', ''
        ]);
        for (const p of group.parts) {
          topRows.push([
            p.partNumber,
            p.description ?? '',
            p.supplier ?? '',
            this.percent(p.risk),
            `${p.onHandDays ?? '—'} d`,
            p.recommendedPath || '—',
            this.currency(p.impactUsd)
          ]);
        }
      }
      autoTable(doc, {
        startY: y + 4,
        head: [['Part', 'Description', 'Supplier', 'Risk', 'On-hand', 'Path', 'Impact (USD)']],
        body: topRows,
        styles: { fontSize: 8, cellPadding: 3 },
        headStyles: { fillColor: [241, 245, 249], textColor: [15, 23, 42], fontStyle: 'bold' },
        margin: { left: margin, right: margin },
        didParseCell: (data) => {
          const cell = data.row.raw as string[];
          if (cell && cell[0]?.startsWith('Plant ') && cell[1] === '') {
            data.cell.colSpan = 7;
            data.cell.styles.fillColor = [226, 232, 240];
            data.cell.styles.fontStyle = 'bold';
          }
        }
      });
      y = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 14;

      // 3) Shortages by severity (top 15)
      if (y + 60 > doc.internal.pageSize.getHeight() - margin) {
        doc.addPage();
        y = margin;
      }
      doc.setFontSize(13);
      doc.text('3 · Shortages by Severity', margin, y);
      y += 8;
      const sevRows = this.shortagesSortedBySeverity()
        .slice(0, 15)
        .map((r) => [
          `${r.severityBand} (${r.severity})`,
          r.partNumber,
          r.plant,
          r.supplier,
          `${r.daysUntilNeeded ?? '—'} d`,
          r.recommendedPath || '—',
          this.currency(r.expectedImpactUsd)
        ]);
      autoTable(doc, {
        startY: y + 4,
        head: [['Severity', 'Part', 'Plant', 'Supplier', 'Days to need', 'Path', 'Expected impact']],
        body: sevRows,
        styles: { fontSize: 8, cellPadding: 3 },
        headStyles: { fillColor: [241, 245, 249], textColor: [15, 23, 42], fontStyle: 'bold' },
        margin: { left: margin, right: margin }
      });
      y = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 14;

      // 4) Recommended actions playbook
      if (y + 60 > doc.internal.pageSize.getHeight() - margin) {
        doc.addPage();
        y = margin;
      }
      doc.setFontSize(13);
      doc.text('4 · Recommended Actions Playbook', margin, y);
      const playbookRows = this.recommendedActions.map((a) => [
        a.pathCode,
        a.pathLabel,
        a.severityBands,
        a.slaWindow,
        a.owners,
        a.description
      ]);
      autoTable(doc, {
        startY: y + 8,
        head: [['Path', 'Action', 'Severity bands', 'SLA window', 'Owners', 'Description']],
        body: playbookRows,
        styles: { fontSize: 8, cellPadding: 3, overflow: 'linebreak' },
        headStyles: { fillColor: [241, 245, 249], textColor: [15, 23, 42], fontStyle: 'bold' },
        columnStyles: { 5: { cellWidth: 180 } },
        margin: { left: margin, right: margin }
      });

      // Footer on every page
      const pageCount = doc.getNumberOfPages();
      doc.setFontSize(8);
      doc.setTextColor(100, 116, 139);
      for (let i = 1; i <= pageCount; i++) {
        doc.setPage(i);
        doc.text(
          `Fabric IQ · Parts Shortage Intelligence · Page ${i}/${pageCount}`,
          margin,
          doc.internal.pageSize.getHeight() - 18
        );
      }

      const fileName = `daily-brief-${this.briefFileSlug()}.pdf`;
      doc.save(fileName);
      this.exportStatus.set(`Exported ${fileName}`);
    } catch (err) {
      this.exportError.set(`PDF export failed: ${(err as Error).message}`);
    } finally {
      this.exportingPdf.set(false);
      this.cdr.markForCheck();
    }
  }

  /**
   * Export the brief as a real .docx using the `docx` library. Charts are
   * embedded as PNG ImageRuns, tables become native Word tables, and the
   * agent summary text is rendered as plain paragraphs.
   */
  protected async exportToWord(): Promise<void> {
    if (this.exportingWord()) {
      return;
    }
    this.exportingWord.set(true);
    this.exportError.set(null);
    this.exportStatus.set(null);
    try {
      const sevPng = this.canvasToPngBytes(this.severityCanvas?.nativeElement);
      const plantPng = this.canvasToPngBytes(this.plantCanvas?.nativeElement);

      const children: (Paragraph | Table)[] = [];

      children.push(
        new Paragraph({
          heading: HeadingLevel.TITLE,
          alignment: AlignmentType.LEFT,
          children: [new TextRun({ text: 'Daily Parts Shortage Brief', bold: true })]
        }),
        new Paragraph({
          children: [
            new TextRun({ text: this.briefDateLabel, italics: true, color: '475569' })
          ]
        }),
        new Paragraph({
          children: [
            new TextRun({ text: this.windowRangeLabel, italics: true, color: '64748B', size: 18 })
          ]
        }),
        new Paragraph({ text: '' })
      );

      // 1) Executive Summary
      children.push(
        new Paragraph({
          heading: HeadingLevel.HEADING_1,
          children: [new TextRun({ text: '1 · Executive Summary', bold: true })]
        })
      );
      const summaryText = this.agentSummary() || '(no AI summary available)';
      for (const line of summaryText.split('\n').filter((l) => l.trim().length > 0)) {
        children.push(new Paragraph({ children: [new TextRun({ text: line })] }));
      }
      children.push(new Paragraph({ text: '' }));

      // KPI table
      children.push(this.wordKpiTable());
      children.push(new Paragraph({ text: '' }));

      // Charts
      if (sevPng || plantPng) {
        children.push(
          new Paragraph({
            heading: HeadingLevel.HEADING_2,
            children: [new TextRun({ text: 'Charts', bold: true })]
          })
        );
        if (sevPng) {
          children.push(
            new Paragraph({ children: [new TextRun({ text: 'Severity mix', bold: true })] }),
            new Paragraph({
              children: [
                new ImageRun({
                  data: sevPng,
                  transformation: { width: 360, height: 230 },
                  type: 'png'
                })
              ]
            })
          );
        }
        if (plantPng) {
          children.push(
            new Paragraph({
              children: [new TextRun({ text: 'Plant load (open vs at-risk)', bold: true })]
            }),
            new Paragraph({
              children: [
                new ImageRun({
                  data: plantPng,
                  transformation: { width: 360, height: 230 },
                  type: 'png'
                })
              ]
            })
          );
        }
        children.push(new Paragraph({ text: '' }));
      }

      // 2) Top at-risk parts table
      children.push(
        new Paragraph({
          heading: HeadingLevel.HEADING_1,
          children: [new TextRun({ text: '2 · Top 10 Parts at Risk (grouped by plant)', bold: true })]
        })
      );
      children.push(this.wordTopAtRiskTable());
      children.push(new Paragraph({ text: '' }));

      // 3) Shortages by severity
      children.push(
        new Paragraph({
          heading: HeadingLevel.HEADING_1,
          children: [new TextRun({ text: '3 · Shortages by Severity', bold: true })]
        })
      );
      children.push(this.wordSeverityTable());
      children.push(new Paragraph({ text: '' }));

      // 4) Recommended actions
      children.push(
        new Paragraph({
          heading: HeadingLevel.HEADING_1,
          children: [new TextRun({ text: '4 · Recommended Actions Playbook', bold: true })]
        })
      );
      children.push(this.wordPlaybookTable());

      const doc = new Document({
        styles: {
          default: { document: { run: { font: 'Segoe UI', size: 20 } } }
        },
        sections: [{ children }]
      });

      const blob = await Packer.toBlob(doc);
      const fileName = `daily-brief-${this.briefFileSlug()}.docx`;
      saveAs(blob, fileName);
      this.exportStatus.set(`Exported ${fileName}`);
    } catch (err) {
      this.exportError.set(`Word export failed: ${(err as Error).message}`);
    } finally {
      this.exportingWord.set(false);
      this.cdr.markForCheck();
    }
  }

  // ---- Word table builders --------------------------------------------------

  private wordKpiTable(): Table {
    const headerCells = [
      'Critical (BRICKRED/BLACK)',
      'High (RED)',
      'Medium (YELLOW)',
      'Top-10 expected impact'
    ].map((label) => this.wordHeaderCell(label));
    const dataCells = [
      String(this.criticalShortageCount()),
      String(this.highShortageCount()),
      String(this.mediumShortageCount()),
      this.currency(this.totalImpactUsd())
    ].map((v) => this.wordBodyCell(v, true));
    return new Table({
      width: { size: 100, type: WidthType.PERCENTAGE },
      rows: [
        new TableRow({ children: headerCells }),
        new TableRow({ children: dataCells })
      ]
    });
  }

  private wordTopAtRiskTable(): Table {
    const headers = ['Part', 'Description', 'Supplier', 'Risk', 'On-hand', 'Path', 'Impact (USD)'];
    const rows: TableRow[] = [
      new TableRow({ children: headers.map((h) => this.wordHeaderCell(h)) })
    ];
    for (const group of this.topAtRiskByPlant()) {
      rows.push(
        new TableRow({
          children: [
            new TableCell({
              columnSpan: headers.length,
              shading: { fill: 'E2E8F0' },
              children: [
                new Paragraph({
                  children: [
                    new TextRun({
                      text: `Plant ${group.plant} — ${group.parts.length} part(s) · ${this.currency(
                        group.totalImpactUsd
                      )}`,
                      bold: true
                    })
                  ]
                })
              ]
            })
          ]
        })
      );
      for (const p of group.parts) {
        rows.push(
          new TableRow({
            children: [
              this.wordBodyCell(p.partNumber),
              this.wordBodyCell(p.description ?? ''),
              this.wordBodyCell(p.supplier ?? ''),
              this.wordBodyCell(this.percent(p.risk)),
              this.wordBodyCell(`${p.onHandDays ?? '—'} d`),
              this.wordBodyCell(p.recommendedPath || '—'),
              this.wordBodyCell(this.currency(p.impactUsd))
            ]
          })
        );
      }
    }
    return new Table({ width: { size: 100, type: WidthType.PERCENTAGE }, rows });
  }

  private wordSeverityTable(): Table {
    const headers = ['Severity', 'Part', 'Plant', 'Supplier', 'Days to need', 'Path', 'Expected impact'];
    const rows: TableRow[] = [
      new TableRow({ children: headers.map((h) => this.wordHeaderCell(h)) })
    ];
    for (const r of this.shortagesSortedBySeverity().slice(0, 15)) {
      rows.push(
        new TableRow({
          children: [
            this.wordBodyCell(`${r.severityBand} (${r.severity})`),
            this.wordBodyCell(r.partNumber),
            this.wordBodyCell(r.plant),
            this.wordBodyCell(r.supplier),
            this.wordBodyCell(`${r.daysUntilNeeded ?? '—'} d`),
            this.wordBodyCell(r.recommendedPath || '—'),
            this.wordBodyCell(this.currency(r.expectedImpactUsd))
          ]
        })
      );
    }
    return new Table({ width: { size: 100, type: WidthType.PERCENTAGE }, rows });
  }

  private wordPlaybookTable(): Table {
    const headers = ['Path', 'Action', 'Severity bands', 'SLA window', 'Owners', 'Description'];
    const rows: TableRow[] = [
      new TableRow({ children: headers.map((h) => this.wordHeaderCell(h)) })
    ];
    for (const a of this.recommendedActions) {
      rows.push(
        new TableRow({
          children: [
            this.wordBodyCell(a.pathCode, true),
            this.wordBodyCell(a.pathLabel),
            this.wordBodyCell(a.severityBands),
            this.wordBodyCell(a.slaWindow),
            this.wordBodyCell(a.owners),
            this.wordBodyCell(a.description)
          ]
        })
      );
    }
    return new Table({ width: { size: 100, type: WidthType.PERCENTAGE }, rows });
  }

  private wordHeaderCell(text: string): TableCell {
    return new TableCell({
      shading: { fill: 'F1F5F9' },
      borders: this.wordCellBorders(),
      children: [
        new Paragraph({
          children: [new TextRun({ text, bold: true, color: '0F172A' })]
        })
      ]
    });
  }

  private wordBodyCell(text: string, bold: boolean = false): TableCell {
    return new TableCell({
      borders: this.wordCellBorders(),
      children: [
        new Paragraph({
          children: [new TextRun({ text, bold })]
        })
      ]
    });
  }

  private wordCellBorders() {
    const side = { style: BorderStyle.SINGLE, size: 4, color: 'CBD5E1' };
    return { top: side, bottom: side, left: side, right: side };
  }

  // ---- Shared helpers -------------------------------------------------------

  private canvasToDataUrl(canvas: HTMLCanvasElement | undefined): string {
    if (!canvas) return '';
    try {
      return canvas.toDataURL('image/png');
    } catch {
      return '';
    }
  }

  private canvasToPngBytes(canvas: HTMLCanvasElement | undefined): Uint8Array | null {
    const dataUrl = this.canvasToDataUrl(canvas);
    if (!dataUrl) return null;
    const base64 = dataUrl.replace(/^data:image\/png;base64,/, '');
    try {
      const binary = atob(base64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) {
        bytes[i] = binary.charCodeAt(i);
      }
      return bytes;
    } catch {
      return null;
    }
  }

  private briefFileSlug(): string {
    return this.selectedDate();
  }

  /** Today's date in YYYY-MM-DD (local time) -- used as the default for the
   *  ``selectedDate`` signal and as the date-picker's ``max`` attribute. */
  private todayIso(): string {
    const now = new Date();
    const yyyy = now.getFullYear();
    const mm = String(now.getMonth() + 1).padStart(2, '0');
    const dd = String(now.getDate()).padStart(2, '0');
    return `${yyyy}-${mm}-${dd}`;
  }

  /** Parse a YYYY-MM-DD string into a local-midnight Date. Defensive: an
   *  invalid input returns today so callers never see NaN-dates. */
  private parseIsoDate(iso: string): Date {
    if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) {
      return new Date();
    }
    const [y, m, d] = iso.split('-').map(Number);
    return new Date(y, m - 1, d);
  }

  /** Format a Date as compact YYYYMMDD -- the literal the lakehouse SQL
   *  endpoint expects on every shortage table predicate. */
  private toYyyymmdd(value: Date): string {
    const yyyy = value.getFullYear();
    const mm = String(value.getMonth() + 1).padStart(2, '0');
    const dd = String(value.getDate()).padStart(2, '0');
    return `${yyyy}${mm}${dd}`;
  }
}
