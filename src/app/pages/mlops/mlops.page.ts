import { CommonModule } from '@angular/common';
import {
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  OnDestroy,
  OnInit,
  computed,
  inject,
  signal
} from '@angular/core';
import { RouterLink } from '@angular/router';
import {
  IonBadge,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonChip,
  IonContent,
  IonIcon,
  IonProgressBar,
  IonSpinner
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import {
  alertCircleOutline,
  checkmarkCircleOutline,
  cloudOfflineOutline,
  flashOutline,
  hourglassOutline,
  playCircleOutline,
  pulseOutline,
  refreshOutline,
  syncOutline,
  warningOutline
} from 'ionicons/icons';

import {
  AdminApiError,
  MlConfigAdminService,
  MlopsDriftStatus,
  MlopsDriftTaskRow,
  MlopsJobRecord,
  MlopsPhaseRecord
} from '../../services/ml-config-admin.service';

/**
 * MLOps redesign progress page. One CTA, one progress bar, one summary card —
 * intentionally minimal per product requirement: no input forms.
 *
 * Phase order from the API (api/mlops_store.py :: PHASES). Kept in sync as a
 * tuple so the progress bar can render the full ordered checklist even before
 * the API has reported on a phase.
 */
const PHASE_ORDER: ReadonlyArray<string> = [
  'snapshot_config',
  'feature_scan',
  'model_selection',
  'ensemble_assembly',
  'stage_new_version',
  'stage_active_pointer',
  'done'
];

const PHASE_LABELS: Record<string, string> = {
  snapshot_config: 'Snapshot current config',
  feature_scan: 'Scan candidate features',
  model_selection: 'Pick top models per task',
  ensemble_assembly: 'Assemble ensemble weights',
  stage_new_version: 'Stage new config version',
  stage_active_pointer: 'Stage active model pointer',
  done: 'Finalize'
};

interface PhaseView {
  readonly name: string;
  readonly label: string;
  readonly status: 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped';
  readonly detail: string | null;
}

@Component({
  selector: 'app-mlops-page',
  standalone: true,
  imports: [
    CommonModule,
    RouterLink,
    IonBadge,
    IonButton,
    IonCard,
    IonCardContent,
    IonCardHeader,
    IonCardTitle,
    IonChip,
    IonContent,
    IonIcon,
    IonProgressBar,
    IonSpinner
  ],
  templateUrl: './mlops.page.html',
  styleUrl: './mlops.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class MlopsPage implements OnInit, OnDestroy {
  private readonly adminService: MlConfigAdminService = inject(MlConfigAdminService);
  private readonly cdr: ChangeDetectorRef = inject(ChangeDetectorRef);

  protected readonly drift = signal<MlopsDriftStatus | null>(null);
  protected readonly job = signal<MlopsJobRecord | null>(null);
  protected readonly error = signal<AdminApiError | null>(null);
  protected readonly isLoadingDrift = signal<boolean>(true);
  protected readonly isLoadingJob = signal<boolean>(true);
  protected readonly isStarting = signal<boolean>(false);

  protected readonly canStart = computed(() => {
    if (this.isStarting()) {
      return false;
    }
    const j = this.job();
    if (j && (j.status === 'queued' || j.status === 'running')) {
      return false;
    }
    return true;
  });

  protected readonly phaseViews = computed<ReadonlyArray<PhaseView>>(() => {
    const j = this.job();
    const reported = new Map<string, MlopsPhaseRecord>();
    for (const phase of j?.phases ?? []) {
      reported.set(phase.name, phase);
    }
    return PHASE_ORDER.map((name) => {
      const rec = reported.get(name);
      return {
        name,
        label: PHASE_LABELS[name] ?? name,
        status: rec?.status ?? 'pending',
        detail: rec?.detail ?? null
      } satisfies PhaseView;
    });
  });

  protected readonly progressFraction = computed<number>(() => {
    const j = this.job();
    if (!j) {
      return 0;
    }
    if (j.status === 'succeeded') {
      return 1;
    }
    if (j.status === 'failed' || j.status === 'cancelled') {
      // Reflect partial progress on failure rather than yanking the bar back to 0.
      const done = (j.phases ?? []).filter((p) => p.status === 'succeeded').length;
      return Math.max(0, Math.min(1, done / PHASE_ORDER.length));
    }
    const done = (j.phases ?? []).filter((p) => p.status === 'succeeded').length;
    const running = (j.phases ?? []).some((p) => p.status === 'running') ? 0.5 : 0;
    return Math.max(0, Math.min(1, (done + running) / PHASE_ORDER.length));
  });

  private pollHandle: ReturnType<typeof setTimeout> | null = null;

  constructor() {
    addIcons({
      alertCircleOutline,
      checkmarkCircleOutline,
      cloudOfflineOutline,
      flashOutline,
      hourglassOutline,
      playCircleOutline,
      pulseOutline,
      refreshOutline,
      syncOutline,
      warningOutline
    });
  }

  async ngOnInit(): Promise<void> {
    await Promise.all([this.loadDrift(), this.loadLatestJob()]);
    // If the latest job is still queued/running, immediately attach the poll.
    const j = this.job();
    if (j && (j.status === 'queued' || j.status === 'running')) {
      this.schedulePoll(j.job_id);
    }
  }

  ngOnDestroy(): void {
    this.cancelPoll();
  }

  protected async refresh(): Promise<void> {
    await Promise.all([this.loadDrift(), this.loadLatestJob()]);
    const j = this.job();
    if (j && (j.status === 'queued' || j.status === 'running')) {
      this.schedulePoll(j.job_id);
    }
  }

  protected async startRedesign(): Promise<void> {
    if (!this.canStart()) {
      return;
    }
    this.isStarting.set(true);
    this.error.set(null);
    try {
      const res = await this.adminService.startMlopsRedesign();
      // Either 'started' (fresh job) or 'already-running' (idempotent join).
      if (res?.jobId) {
        await this.attachToJob(res.jobId);
      }
    } catch (err) {
      this.error.set(err as AdminApiError);
    } finally {
      this.isStarting.set(false);
      this.cdr.markForCheck();
    }
  }

  protected phaseIcon(phase: PhaseView): string {
    switch (phase.status) {
      case 'succeeded':
        return 'checkmark-circle-outline';
      case 'running':
        return 'hourglass-outline';
      case 'failed':
        return 'alert-circle-outline';
      case 'skipped':
        return 'warning-outline';
      default:
        return 'pulse-outline';
    }
  }

  protected driftBadgeColor(): string {
    const d = this.drift();
    if (!d) {
      return 'medium';
    }
    if (d.driftDetected) {
      return 'danger';
    }
    if (d.warningOnly) {
      return 'warning';
    }
    return 'success';
  }

  protected driftBadgeText(): string {
    const d = this.drift();
    if (!d) {
      return 'unknown';
    }
    if (d.error) {
      return 'error';
    }
    if (d.driftDetected) {
      return 'drift detected';
    }
    if (d.warningOnly) {
      return 'warning';
    }
    return 'healthy';
  }

  protected taskBadgeColor(t: MlopsDriftTaskRow): string {
    if (t.status === 'drift') {
      return 'danger';
    }
    if (t.status === 'warn') {
      return 'warning';
    }
    return 'success';
  }

  protected summaryValue(key: string): string | null {
    const summary = this.job()?.summary as Record<string, unknown> | undefined;
    if (!summary) {
      return null;
    }
    const v = summary[key];
    if (v === null || v === undefined) {
      return null;
    }
    return String(v);
  }

  protected formatTimestamp(iso: string | null | undefined): string {
    if (!iso) {
      return '-';
    }
    try {
      return new Date(iso).toLocaleString();
    } catch {
      return iso;
    }
  }

  // ---- private helpers ---------------------------------------------------
  private async loadDrift(): Promise<void> {
    this.isLoadingDrift.set(true);
    try {
      const status = await this.adminService.getMlopsDriftStatus();
      this.drift.set(status);
    } catch (err) {
      this.error.set(err as AdminApiError);
    } finally {
      this.isLoadingDrift.set(false);
      this.cdr.markForCheck();
    }
  }

  private async loadLatestJob(): Promise<void> {
    this.isLoadingJob.set(true);
    try {
      this.job.set(await this.adminService.getLatestMlopsJob());
    } catch (err) {
      this.error.set(err as AdminApiError);
    } finally {
      this.isLoadingJob.set(false);
      this.cdr.markForCheck();
    }
  }

  private async attachToJob(jobId: string): Promise<void> {
    this.cancelPoll();
    try {
      const j = await this.adminService.getMlopsJob(jobId);
      this.job.set(j);
      if (j.status === 'queued' || j.status === 'running') {
        this.schedulePoll(jobId);
      }
    } catch (err) {
      this.error.set(err as AdminApiError);
    } finally {
      this.cdr.markForCheck();
    }
  }

  private schedulePoll(jobId: string): void {
    this.cancelPoll();
    this.pollHandle = setTimeout(() => {
      void this.pollJob(jobId);
    }, 2500);
  }

  private async pollJob(jobId: string): Promise<void> {
    try {
      const j = await this.adminService.getMlopsJob(jobId);
      this.job.set(j);
      this.cdr.markForCheck();
      if (j.status === 'queued' || j.status === 'running') {
        this.schedulePoll(jobId);
      } else {
        // Refresh drift snapshot now that the redesign committed new config.
        void this.loadDrift();
      }
    } catch (err) {
      this.error.set(err as AdminApiError);
      this.cdr.markForCheck();
    }
  }

  private cancelPoll(): void {
    if (this.pollHandle !== null) {
      clearTimeout(this.pollHandle);
      this.pollHandle = null;
    }
  }
}
