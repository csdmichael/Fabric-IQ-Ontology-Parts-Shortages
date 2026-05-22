import { CommonModule, DatePipe } from '@angular/common';
import {
  AfterViewInit,
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  OnDestroy,
  OnInit,
  ViewChild,
  computed,
  effect,
  inject,
  signal
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  IonBadge,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonChip,
  IonCol,
  IonContent,
  IonGrid,
  IonIcon,
  IonInput,
  IonItem,
  IonLabel,
  IonRow,
  IonSegment,
  IonSegmentButton,
  IonSelect,
  IonSelectOption,
  IonSpinner
} from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';

import { exportFromTrigger, ExportFormat } from '../_shared/asset-export.util';
import {
  LoginAuditEntry,
  LoginAuditPage,
  LoginAuditSummary,
  UserManagementService
} from '../../services/user-management.service';
import { registerLoginAuditIcons } from './admin-login-audit.icons';

Chart.register(...registerables);

type OutcomeFilter = 'all' | 'success' | 'failure';

const PAGE_SIZE = 25;
const EVENT_TYPES: ReadonlyArray<{ value: string; label: string }> = [
  { value: '', label: 'All events' },
  { value: 'email_entered', label: 'Email entered' },
  { value: 'otp_requested', label: 'OTP requested' },
  { value: 'otp_verified', label: 'OTP verified' },
  { value: 'entra_signin', label: 'Entra sign-in' },
  { value: 'allowlist_denied', label: 'Allow-list denied' },
  { value: 'signin_failed', label: 'Sign-in failed' }
];

const EVENT_LABELS: Record<string, string> = EVENT_TYPES.reduce(
  (acc, e) => {
    if (e.value) acc[e.value] = e.label;
    return acc;
  },
  {} as Record<string, string>
);

@Component({
  selector: 'app-admin-login-audit-page',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IonBadge,
    IonButton,
    IonCard,
    IonCardContent,
    IonCardHeader,
    IonCardTitle,
    IonChip,
    IonCol,
    IonContent,
    IonGrid,
    IonIcon,
    IonInput,
    IonItem,
    IonLabel,
    IonRow,
    IonSegment,
    IonSegmentButton,
    IonSelect,
    IonSelectOption,
    IonSpinner
  ],
  providers: [DatePipe],
  templateUrl: './admin-login-audit.page.html',
  styleUrl: './admin-login-audit.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AdminLoginAuditPage implements OnInit, AfterViewInit, OnDestroy {
  private readonly userService = inject(UserManagementService);

  protected readonly eventTypes = EVENT_TYPES;
  protected readonly pageSize = PAGE_SIZE;

  protected readonly summary = signal<LoginAuditSummary | null>(null);
  protected readonly summaryLoading = signal<boolean>(false);
  protected readonly summaryError = signal<string | null>(null);

  protected readonly entries = signal<ReadonlyArray<LoginAuditEntry>>([]);
  protected readonly total = signal<number>(0);
  protected readonly offset = signal<number>(0);
  protected readonly listLoading = signal<boolean>(false);
  protected readonly listError = signal<string | null>(null);

  protected readonly outcomeFilter = signal<OutcomeFilter>('all');
  protected readonly eventTypeFilter = signal<string>('');
  protected readonly emailFilter = signal<string>('');
  protected readonly windowDays = signal<number>(14);

  protected readonly pageIndex = computed(() => Math.floor(this.offset() / PAGE_SIZE));
  protected readonly pageCount = computed(() => Math.max(1, Math.ceil(this.total() / PAGE_SIZE)));
  protected readonly hasPrev = computed(() => this.offset() > 0);
  protected readonly hasNext = computed(() => this.offset() + PAGE_SIZE < this.total());

  @ViewChild('outcomeCanvas') private outcomeCanvasRef?: ElementRef<HTMLCanvasElement>;
  @ViewChild('dailyCanvas') private dailyCanvasRef?: ElementRef<HTMLCanvasElement>;

  private outcomeChart?: Chart;
  private dailyChart?: Chart;

  constructor() {
    registerLoginAuditIcons();
    // When the summary signal changes, refresh the charts on the next tick so
    // the @ViewChild canvases are already rendered.
    effect(() => {
      const summary = this.summary();
      if (summary) {
        queueMicrotask(() => this.renderCharts(summary));
      }
    });
  }

  ngOnInit(): void {
    void this.refreshAll();
  }

  ngAfterViewInit(): void {
    const summary = this.summary();
    if (summary) {
      this.renderCharts(summary);
    }
  }

  ngOnDestroy(): void {
    this.outcomeChart?.destroy();
    this.dailyChart?.destroy();
  }

  protected async refreshAll(): Promise<void> {
    await Promise.all([this.refreshSummary(), this.refreshList()]);
  }

  protected async refreshSummary(): Promise<void> {
    this.summaryLoading.set(true);
    this.summaryError.set(null);
    try {
      const summary = await this.userService.getLoginAuditSummary(this.windowDays());
      this.summary.set(summary);
    } catch (err) {
      this.summary.set(null);
      this.summaryError.set(err instanceof Error ? err.message : String(err));
    } finally {
      this.summaryLoading.set(false);
    }
  }

  protected async refreshList(): Promise<void> {
    this.listLoading.set(true);
    this.listError.set(null);
    try {
      const successFlag =
        this.outcomeFilter() === 'all' ? undefined : this.outcomeFilter() === 'success';
      const page: LoginAuditPage = await this.userService.listLoginAudit({
        limit: PAGE_SIZE,
        offset: this.offset(),
        eventType: this.eventTypeFilter() || undefined,
        success: successFlag,
        email: this.emailFilter().trim() || undefined
      });
      this.entries.set(page.items);
      this.total.set(page.total);
    } catch (err) {
      this.entries.set([]);
      this.total.set(0);
      this.listError.set(err instanceof Error ? err.message : String(err));
    } finally {
      this.listLoading.set(false);
    }
  }

  protected onOutcomeChange(value: OutcomeFilter): void {
    this.outcomeFilter.set(value);
    this.offset.set(0);
    void this.refreshList();
  }

  protected onEventTypeChange(value: string): void {
    this.eventTypeFilter.set(value);
    this.offset.set(0);
    void this.refreshList();
  }

  protected onEmailChange(value: string | null | undefined): void {
    this.emailFilter.set((value ?? '').toString());
  }

  protected applyEmailFilter(): void {
    this.offset.set(0);
    void this.refreshList();
  }

  protected onWindowChange(value: number): void {
    this.windowDays.set(value);
    void this.refreshSummary();
  }

  protected nextPage(): void {
    if (!this.hasNext()) return;
    this.offset.set(this.offset() + PAGE_SIZE);
    void this.refreshList();
  }

  protected prevPage(): void {
    if (!this.hasPrev()) return;
    this.offset.set(Math.max(0, this.offset() - PAGE_SIZE));
    void this.refreshList();
  }

  protected outcomeBadgeColor(success: boolean): string {
    return success ? 'success' : 'danger';
  }

  protected eventLabel(value: string): string {
    return EVENT_LABELS[value] ?? value;
  }

  protected onExport(event: Event, format: ExportFormat): void {
    exportFromTrigger(event, 'Login Audit Log', format);
  }

  private renderCharts(summary: LoginAuditSummary): void {
    const outcomeCtx = this.outcomeCanvasRef?.nativeElement.getContext('2d');
    if (outcomeCtx) {
      this.outcomeChart?.destroy();
      this.outcomeChart = new Chart(outcomeCtx, {
        type: 'doughnut',
        data: {
          labels: ['Successful', 'Failed'],
          datasets: [
            {
              data: [summary.successTotal, summary.failureTotal],
              backgroundColor: ['#10b981', '#ef4444'],
              borderWidth: 0
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: '65%',
          plugins: {
            legend: { position: 'bottom', labels: { color: '#cbd5e1' } }
          }
        }
      });
    }

    const dailyCtx = this.dailyCanvasRef?.nativeElement.getContext('2d');
    if (dailyCtx) {
      this.dailyChart?.destroy();
      const labels = summary.daily.map((d) => d.day);
      this.dailyChart = new Chart(dailyCtx, {
        type: 'bar',
        data: {
          labels,
          datasets: [
            {
              label: 'Successful',
              data: summary.daily.map((d) => d.success),
              backgroundColor: '#10b981',
              stack: 'outcomes'
            },
            {
              label: 'Failed',
              data: summary.daily.map((d) => d.failure),
              backgroundColor: '#ef4444',
              stack: 'outcomes'
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { position: 'bottom', labels: { color: '#cbd5e1' } }
          },
          scales: {
            x: {
              stacked: true,
              ticks: { color: '#94a3b8' },
              grid: { color: 'rgba(148,163,184,0.12)' }
            },
            y: {
              stacked: true,
              ticks: { color: '#94a3b8', precision: 0 },
              grid: { color: 'rgba(148,163,184,0.12)' }
            }
          }
        }
      });
    }
  }
}
