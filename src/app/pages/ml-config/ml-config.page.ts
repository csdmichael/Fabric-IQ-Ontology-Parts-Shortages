import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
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
  IonInput,
  IonSegment,
  IonSegmentButton,
  IonSpinner,
  IonTextarea,
  IonToggle
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import {
  addCircleOutline,
  alertCircleOutline,
  checkmarkCircleOutline,
  cloudOfflineOutline,
  refreshOutline,
  saveOutline,
  starOutline,
  trashOutline,
  warningOutline
} from 'ionicons/icons';

import {
  AdminApiError,
  MlConfigActionPathRow,
  MlConfigAdminService,
  MlConfigFeatureEngineeringRow,
  MlConfigKind,
  MlConfigModelSelectionRow,
  ModelRegistryEntry,
  ModelRegistrySnapshot
} from '../../services/ml-config-admin.service';

type Tab = MlConfigKind | 'model-registry';

const NEW_MODEL_ROW: MlConfigModelSelectionRow = {
  configVersion: 'v1',
  task: '',
  modelId: '',
  algorithm: '',
  hyperparams: '{}',
  ensembleWeight: 1.0,
  isActive: true,
  notes: '',
  createdAt: null,
  updatedBy: ''
};

const NEW_FEATURE_ROW: MlConfigFeatureEngineeringRow = {
  configVersion: 'v1',
  task: '',
  featureName: '',
  sourceTable: '',
  transformExpr: '',
  includeInModel: true,
  fillDefault: 0,
  isActive: true,
  createdAt: null,
  updatedBy: ''
};

const NEW_ACTION_ROW: MlConfigActionPathRow = {
  configVersion: 'v1',
  severity: 'medium',
  pathCode: '',
  pathLabel: '',
  expectedImpactUsd: 0,
  isActive: true,
  createdAt: null,
  updatedBy: ''
};

@Component({
  selector: 'app-ml-config-page',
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
    IonContent,
    IonIcon,
    IonInput,
    IonSegment,
    IonSegmentButton,
    IonSpinner,
    IonTextarea,
    IonToggle
  ],
  templateUrl: './ml-config.page.html',
  styleUrl: './ml-config.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class MlConfigPage implements OnInit {
  private readonly admin = inject(MlConfigAdminService);

  protected readonly activeTab = signal<Tab>('model-selection');

  protected readonly modelSelection = signal<MlConfigModelSelectionRow[]>([]);
  protected readonly featureEngineering = signal<MlConfigFeatureEngineeringRow[]>([]);
  protected readonly actionPaths = signal<MlConfigActionPathRow[]>([]);
  protected readonly modelRegistry = signal<ModelRegistrySnapshot | null>(null);

  protected readonly pendingFlags = signal<Record<MlConfigKind, boolean>>({
    'model-selection': false,
    'feature-engineering': false,
    'action-paths': false
  });

  protected readonly loading = signal<Record<Tab, boolean>>({
    'model-selection': false,
    'feature-engineering': false,
    'action-paths': false,
    'model-registry': false
  });

  protected readonly saving = signal<Record<Tab, boolean>>({
    'model-selection': false,
    'feature-engineering': false,
    'action-paths': false,
    'model-registry': false
  });

  protected readonly error = signal<AdminApiError | null>(null);
  protected readonly oneLakeWarning = signal<string | null>(null);
  protected readonly successMessage = signal<string | null>(null);
  protected readonly lastEditedAt = signal<string | null>(null);
  protected readonly lastEditedBy = signal<string | null>(null);

  protected readonly hasAnyPendingEdit = computed(() => {
    const flags = this.pendingFlags();
    return flags['model-selection'] || flags['feature-engineering'] || flags['action-paths'];
  });

  constructor() {
    addIcons({
      addCircleOutline,
      alertCircleOutline,
      checkmarkCircleOutline,
      cloudOfflineOutline,
      refreshOutline,
      saveOutline,
      starOutline,
      trashOutline,
      warningOutline
    });
  }

  async ngOnInit(): Promise<void> {
    await Promise.all([
      this.reload('model-selection'),
      this.reload('feature-engineering'),
      this.reload('action-paths'),
      this.reload('model-registry')
    ]);
  }

  protected onTabChange(value: unknown): void {
    if (typeof value !== 'string') {
      return;
    }
    if (
      value === 'model-selection' ||
      value === 'feature-engineering' ||
      value === 'action-paths' ||
      value === 'model-registry'
    ) {
      this.activeTab.set(value);
      this.successMessage.set(null);
    }
  }

  protected async reload(tab: Tab): Promise<void> {
    this.error.set(null);
    this.oneLakeWarning.set(null);
    this.setLoading(tab, true);
    try {
      if (tab === 'model-registry') {
        const snap = await this.admin.getModelRegistry();
        this.modelRegistry.set(snap);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
        if (snap.oneLakeError) {
          this.oneLakeWarning.set(snap.oneLakeError);
        }
      } else if (tab === 'model-selection') {
        const snap = await this.admin.getSnapshot<MlConfigModelSelectionRow>(tab);
        this.modelSelection.set([...snap.effective]);
        this.markPending(tab, snap.hasPendingEdit);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
        if (snap.oneLakeError) {
          this.oneLakeWarning.set(snap.oneLakeError);
        }
      } else if (tab === 'feature-engineering') {
        const snap = await this.admin.getSnapshot<MlConfigFeatureEngineeringRow>(tab);
        this.featureEngineering.set([...snap.effective]);
        this.markPending(tab, snap.hasPendingEdit);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
        if (snap.oneLakeError) {
          this.oneLakeWarning.set(snap.oneLakeError);
        }
      } else if (tab === 'action-paths') {
        const snap = await this.admin.getSnapshot<MlConfigActionPathRow>(tab);
        this.actionPaths.set([...snap.effective]);
        this.markPending(tab, snap.hasPendingEdit);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
        if (snap.oneLakeError) {
          this.oneLakeWarning.set(snap.oneLakeError);
        }
      }
    } catch (err) {
      this.error.set(err as AdminApiError);
    } finally {
      this.setLoading(tab, false);
    }
  }

  protected async save(kind: MlConfigKind): Promise<void> {
    this.error.set(null);
    this.successMessage.set(null);
    this.setSaving(kind, true);
    try {
      if (kind === 'model-selection') {
        const snap = await this.admin.saveSnapshot<MlConfigModelSelectionRow>(kind, this.modelSelection());
        this.modelSelection.set([...snap.effective]);
        this.markPending(kind, snap.hasPendingEdit);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
      } else if (kind === 'feature-engineering') {
        const snap = await this.admin.saveSnapshot<MlConfigFeatureEngineeringRow>(kind, this.featureEngineering());
        this.featureEngineering.set([...snap.effective]);
        this.markPending(kind, snap.hasPendingEdit);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
      } else {
        const snap = await this.admin.saveSnapshot<MlConfigActionPathRow>(kind, this.actionPaths());
        this.actionPaths.set([...snap.effective]);
        this.markPending(kind, snap.hasPendingEdit);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
      }
      this.successMessage.set(
        `${this.admin.kindLabel(kind)} staged. The Fabric ml_config notebook will merge these changes on its next run.`
      );
    } catch (err) {
      this.error.set(err as AdminApiError);
    } finally {
      this.setSaving(kind, false);
    }
  }

  protected async discardPending(kind: MlConfigKind): Promise<void> {
    this.error.set(null);
    this.successMessage.set(null);
    this.setSaving(kind, true);
    try {
      // Sending rows=null clears the pending edit; effective then falls back to committed.
      if (kind === 'model-selection') {
        const snap = await this.admin.saveSnapshot<MlConfigModelSelectionRow>(kind, null);
        this.modelSelection.set([...snap.effective]);
        this.markPending(kind, snap.hasPendingEdit);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
      } else if (kind === 'feature-engineering') {
        const snap = await this.admin.saveSnapshot<MlConfigFeatureEngineeringRow>(kind, null);
        this.featureEngineering.set([...snap.effective]);
        this.markPending(kind, snap.hasPendingEdit);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
      } else {
        const snap = await this.admin.saveSnapshot<MlConfigActionPathRow>(kind, null);
        this.actionPaths.set([...snap.effective]);
        this.markPending(kind, snap.hasPendingEdit);
        this.mergeLastEdited(snap.lastEditedAt, snap.lastEditedBy);
      }
      this.successMessage.set(`${this.admin.kindLabel(kind)} pending edits discarded.`);
    } catch (err) {
      this.error.set(err as AdminApiError);
    } finally {
      this.setSaving(kind, false);
    }
  }

  protected addModelRow(): void {
    this.modelSelection.update((rows) => [...rows, { ...NEW_MODEL_ROW }]);
    this.markPending('model-selection', true);
  }

  protected addFeatureRow(): void {
    this.featureEngineering.update((rows) => [...rows, { ...NEW_FEATURE_ROW }]);
    this.markPending('feature-engineering', true);
  }

  protected addActionRow(): void {
    this.actionPaths.update((rows) => [...rows, { ...NEW_ACTION_ROW }]);
    this.markPending('action-paths', true);
  }

  protected removeRow(kind: MlConfigKind, index: number): void {
    if (kind === 'model-selection') {
      this.modelSelection.update((rows) => rows.filter((_, i) => i !== index));
    } else if (kind === 'feature-engineering') {
      this.featureEngineering.update((rows) => rows.filter((_, i) => i !== index));
    } else {
      this.actionPaths.update((rows) => rows.filter((_, i) => i !== index));
    }
    this.markPending(kind, true);
  }

  protected onCellEdit(kind: MlConfigKind): void {
    this.markPending(kind, true);
  }

  protected async activateModel(entry: ModelRegistryEntry): Promise<void> {
    this.error.set(null);
    this.successMessage.set(null);
    this.setSaving('model-registry', true);
    try {
      await this.admin.stageActivateModel(entry.modelVersionId);
      await this.reload('model-registry');
      this.successMessage.set(
        `Activation staged for ${entry.modelVersionId}. Takes effect after the next Fabric ml_config notebook run.`
      );
    } catch (err) {
      this.error.set(err as AdminApiError);
    } finally {
      this.setSaving('model-registry', false);
    }
  }

  protected async clearActivate(): Promise<void> {
    this.error.set(null);
    this.successMessage.set(null);
    this.setSaving('model-registry', true);
    try {
      await this.admin.clearPendingActivate();
      await this.reload('model-registry');
      this.successMessage.set('Pending model activation cleared.');
    } catch (err) {
      this.error.set(err as AdminApiError);
    } finally {
      this.setSaving('model-registry', false);
    }
  }

  protected trackByIndex(index: number): number {
    return index;
  }

  protected trackByVersion(_index: number, entry: ModelRegistryEntry): string {
    return entry.modelVersionId;
  }

  protected isPendingActive(entry: ModelRegistryEntry): boolean {
    const pending = this.modelRegistry()?.pendingActiveModelVersionId;
    return pending === entry.modelVersionId;
  }

  private setLoading(tab: Tab, value: boolean): void {
    this.loading.update((state) => ({ ...state, [tab]: value }));
  }

  private setSaving(tab: Tab, value: boolean): void {
    this.saving.update((state) => ({ ...state, [tab]: value }));
  }

  private markPending(kind: MlConfigKind, value: boolean): void {
    this.pendingFlags.update((state) => ({ ...state, [kind]: value }));
  }

  private mergeLastEdited(at: string | null, by: string | null): void {
    if (at) {
      this.lastEditedAt.set(at);
    }
    if (by) {
      this.lastEditedBy.set(by);
    }
  }
}
