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
import DOMPurify from 'dompurify';
import { marked } from 'marked';
import { addIcons } from 'ionicons';
import {
  cloudOutline,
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

  protected readonly briefDate = new Date();
  protected readonly briefDateLabel: string = new Intl.DateTimeFormat('en-US', {
    weekday: 'long',
    year: 'numeric',
    month: 'long',
    day: 'numeric'
  }).format(this.briefDate);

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
      cloudOutline,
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
    await Promise.all([this.loadOperationalData(), this.loadAgentSummary()]);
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
  // Data loading
  // -------------------------------------------------------------------------

  protected async refresh(): Promise<void> {
    this.agentSummary.set('');
    this.agentSummaryHtml.set('');
    await Promise.all([this.loadOperationalData(), this.loadAgentSummary()]);
  }

  private async loadOperationalData(): Promise<void> {
    this.dataLoading.set(true);
    this.dataError.set(null);
    try {
      const [kpis, severity, topAtRisk, shortagesBySeverity, plants] = await Promise.all([
        this.integrationService.getShortageKpis(),
        this.integrationService.getShortageSeverity(),
        this.integrationService.getTopAtRiskParts(),
        this.integrationService.getShortagesBySeverity(),
        this.integrationService.getShortagesByPlant()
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
    return [
      'You are preparing the daily parts-shortages operations brief.',
      'Write a concise executive summary (4-6 bullet points) covering:',
      '  1. Overall posture of open shortages right now (counts by severity band).',
      '  2. The top 2-3 plants carrying the most risk today.',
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
    <p style="margin:0 0 16px 0;color:#475569;">${this.escapeHtml(this.briefDateLabel)}</p>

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
}
