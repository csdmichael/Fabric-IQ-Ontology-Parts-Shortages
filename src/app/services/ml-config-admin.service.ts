import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { AppConfigService } from './app-config.service';

export type MlConfigKind = 'model-selection' | 'feature-engineering' | 'action-paths';

export interface MlConfigModelSelectionRow {
  configVersion: string;
  task: string;
  modelId: string;
  algorithm: string;
  hyperparams: string;
  ensembleWeight: number;
  isActive: boolean;
  notes: string;
  createdAt: string | null;
  updatedBy: string;
}

export interface MlConfigFeatureEngineeringRow {
  configVersion: string;
  task: string;
  featureName: string;
  sourceTable: string;
  transformExpr: string;
  includeInModel: boolean;
  fillDefault: number;
  isActive: boolean;
  createdAt: string | null;
  updatedBy: string;
}

export interface MlConfigActionPathRow {
  configVersion: string;
  severity: string;
  pathCode: string;
  pathLabel: string;
  expectedImpactUsd: number;
  isActive: boolean;
  createdAt: string | null;
  updatedBy: string;
}

export type MlConfigRow = MlConfigModelSelectionRow | MlConfigFeatureEngineeringRow | MlConfigActionPathRow;

export interface MlConfigSnapshot<TRow extends MlConfigRow> {
  readonly kind: MlConfigKind;
  readonly committed: ReadonlyArray<TRow>;
  readonly pending: ReadonlyArray<TRow> | null;
  readonly effective: ReadonlyArray<TRow>;
  readonly hasPendingEdit: boolean;
  readonly lastEditedAt: string | null;
  readonly lastEditedBy: string | null;
  readonly oneLakeError?: string | null;
}

export interface ModelRegistryEntry {
  readonly modelVersionId: string;
  readonly task: string;
  readonly status: string;
  readonly algorithm: string;
  readonly samplesTrain: number;
  readonly samplesValidation: number;
  readonly primaryMetric: string;
  readonly primaryValue: number;
  readonly notes?: string;
  // Permissive index signature — the API may add fields later.
  readonly [key: string]: unknown;
}

export interface ModelRegistrySnapshot {
  readonly rows: ReadonlyArray<ModelRegistryEntry>;
  readonly pendingActiveModelVersionId: string | null;
  readonly hasPendingActivate: boolean;
  readonly lastEditedAt: string | null;
  readonly lastEditedBy: string | null;
  readonly oneLakeError?: string | null;
}

export interface AdminApiError {
  readonly status: number;
  readonly code?: string;
  readonly message: string;
}

export type MlopsPhaseStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped';
export type MlopsJobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface MlopsPhaseRecord {
  readonly name: string;
  readonly status: MlopsPhaseStatus;
  readonly started_at?: string | null;
  readonly finished_at?: string | null;
  readonly detail?: string | null;
}

export interface MlopsDriftTaskRow {
  readonly task: string;
  readonly metric: string;
  readonly value: number;
  readonly threshold: number;
  readonly status: 'ok' | 'warn' | 'drift';
  readonly lowerIsBetter: boolean;
}

export interface MlopsDriftStatus {
  readonly checkedAt: string;
  readonly driftDetected: boolean;
  readonly warningOnly: boolean;
  readonly tasks: ReadonlyArray<MlopsDriftTaskRow>;
  readonly activeModelVersionId?: string | null;
  readonly lastRedesignJobId?: string | null;
  readonly error?: string | null;
}

export interface MlopsJobRecord {
  readonly job_id: string;
  readonly status: MlopsJobStatus;
  readonly started_at: string;
  readonly finished_at?: string | null;
  readonly triggered_by: string;
  readonly trigger_reason: string;
  readonly parent_config_version?: string | null;
  readonly new_config_version?: string | null;
  readonly parent_model_version_id?: string | null;
  readonly new_model_version_pointer?: string | null;
  readonly drift_snapshot?: Record<string, unknown>;
  readonly summary?: Record<string, unknown>;
  readonly error?: string | null;
  readonly phases: ReadonlyArray<MlopsPhaseRecord>;
}

export interface MlopsRedesignStartResponse {
  readonly status: 'started' | 'already-running';
  readonly jobId: string;
  readonly triggerReason?: string;
  readonly message?: string;
}

const KIND_LABELS: Record<MlConfigKind, string> = {
  'model-selection': 'Model Selection',
  'feature-engineering': 'Feature Engineering',
  'action-paths': 'Action Paths'
};

@Injectable({ providedIn: 'root' })
export class MlConfigAdminService {
  private readonly http = inject(HttpClient);
  private readonly configService = inject(AppConfigService);

  kindLabel(kind: MlConfigKind): string {
    return KIND_LABELS[kind];
  }

  private adminUrl(suffix: string): string {
    const base = this.configService.runtimeConfig.integrations.endpoints.lakehouseQuery;
    return base.replace('/lakehouse/query', suffix);
  }

  async getSnapshot<TRow extends MlConfigRow>(kind: MlConfigKind): Promise<MlConfigSnapshot<TRow>> {
    const url = this.adminUrl(`/admin/ml-config/${kind}`);
    try {
      return await firstValueFrom(this.http.get<MlConfigSnapshot<TRow>>(url));
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  async saveSnapshot<TRow extends MlConfigRow>(
    kind: MlConfigKind,
    rows: ReadonlyArray<TRow> | null
  ): Promise<MlConfigSnapshot<TRow>> {
    const url = this.adminUrl(`/admin/ml-config/${kind}`);
    try {
      return await firstValueFrom(
        this.http.put<MlConfigSnapshot<TRow>>(url, { rows: rows === null ? null : [...rows] })
      );
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  async getModelRegistry(): Promise<ModelRegistrySnapshot> {
    const url = this.adminUrl('/admin/model-registry');
    try {
      return await firstValueFrom(this.http.get<ModelRegistrySnapshot>(url));
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  async stageActivateModel(modelVersionId: string): Promise<{ pendingActiveModelVersionId: string }> {
    const url = this.adminUrl(`/admin/model-registry/${encodeURIComponent(modelVersionId)}/activate`);
    try {
      return await firstValueFrom(
        this.http.post<{ pendingActiveModelVersionId: string }>(url, {})
      );
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  async clearPendingActivate(): Promise<void> {
    const url = this.adminUrl('/admin/model-registry/pending-activate');
    try {
      await firstValueFrom(this.http.delete(url));
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  // ---- MLOps redesign (drift-triggered training) -------------------------
  async getMlopsDriftStatus(): Promise<MlopsDriftStatus> {
    const url = this.adminUrl('/mlops/drift-status');
    try {
      return await firstValueFrom(this.http.get<MlopsDriftStatus>(url));
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  async startMlopsRedesign(triggerReason?: string): Promise<MlopsRedesignStartResponse> {
    const url = this.adminUrl('/mlops/redesign');
    const body: Record<string, unknown> = {};
    if (triggerReason) {
      body['triggerReason'] = triggerReason;
    }
    try {
      return await firstValueFrom(this.http.post<MlopsRedesignStartResponse>(url, body));
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  async getMlopsJob(jobId: string): Promise<MlopsJobRecord> {
    const url = this.adminUrl(`/mlops/run-status/${encodeURIComponent(jobId)}`);
    try {
      return await firstValueFrom(this.http.get<MlopsJobRecord>(url));
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  async getLatestMlopsJob(): Promise<MlopsJobRecord | null> {
    const url = this.adminUrl('/mlops/latest');
    try {
      const raw = await firstValueFrom(this.http.get<MlopsJobRecord | { status: 'none'; jobId: null }>(url));
      if (raw && typeof raw === 'object' && (raw as { status?: unknown }).status === 'none') {
        return null;
      }
      return raw as MlopsJobRecord;
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  async listMlopsJobs(limit = 20): Promise<ReadonlyArray<MlopsJobRecord>> {
    const url = this.adminUrl(`/mlops/jobs?limit=${encodeURIComponent(String(limit))}`);
    try {
      const raw = await firstValueFrom(
        this.http.get<{ jobs: ReadonlyArray<MlopsJobRecord> } | ReadonlyArray<MlopsJobRecord>>(url)
      );
      if (Array.isArray(raw)) {
        return raw;
      }
      return (raw as { jobs?: ReadonlyArray<MlopsJobRecord> })?.jobs ?? [];
    } catch (err) {
      throw this.toApiError(err);
    }
  }

  private toApiError(err: unknown): AdminApiError {
    if (err instanceof HttpErrorResponse) {
      const status = err.status || 0;
      const body = err.error;
      let code: string | undefined;
      let message = err.message;
      if (body && typeof body === 'object') {
        const detail = (body as { detail?: unknown }).detail;
        if (typeof detail === 'string') {
          message = detail;
        } else if (detail && typeof detail === 'object') {
          const dm = (detail as { message?: unknown }).message;
          const dc = (detail as { code?: unknown }).code;
          if (typeof dm === 'string') {
            message = dm;
          }
          if (typeof dc === 'string') {
            code = dc;
          }
        }
        const topCode = (body as { code?: unknown }).code;
        if (!code && typeof topCode === 'string') {
          code = topCode;
        }
      }
      return { status, code, message };
    }
    return { status: 0, message: err instanceof Error ? err.message : String(err) };
  }
}
