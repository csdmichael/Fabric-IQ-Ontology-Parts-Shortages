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
  IonCol,
  IonContent,
  IonGrid,
  IonIcon,
  IonInput,
  IonItem,
  IonLabel,
  IonRow,
  IonSelect,
  IonSelectOption,
  IonSpinner
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import {
  addCircleOutline,
  alertCircleOutline,
  checkmarkCircleOutline,
  closeCircleOutline,
  cloudOfflineOutline,
  cloudOutline,
  pencilOutline,
  peopleOutline,
  pulseOutline,
  refreshOutline,
  saveOutline,
  shieldCheckmarkOutline,
  swapVerticalOutline,
  trashOutline
} from 'ionicons/icons';

import {
  AgentConnectivityStatus,
  DirectoryUser,
  RoleAuditEntry,
  UserCreatePayload,
  UserManagementService,
  UserRole,
  UserUpdatePayload
} from '../../services/user-management.service';

interface DraftUser {
  name: string;
  email: string;
  role: UserRole;
  provider: string;
}

const DEFAULT_DRAFT: DraftUser = {
  name: '',
  email: '',
  role: 'admin',
  provider: 'entra-id'
};

@Component({
  selector: 'app-admin-users-page',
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
    IonSelect,
    IonSelectOption,
    IonSpinner
  ],
  templateUrl: './admin-users.page.html',
  styleUrl: './admin-users.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AdminUsersPage implements OnInit {
  private readonly userService = inject(UserManagementService);

  protected readonly users = signal<ReadonlyArray<DirectoryUser>>([]);
  protected readonly loading = signal<boolean>(false);
  protected readonly errorMessage = signal<string | null>(null);
  protected readonly successMessage = signal<string | null>(null);
  protected readonly storageBackend = signal<string>('unknown');
  protected readonly userCount = computed(() => this.users().length);
  protected readonly roleAudit = signal<ReadonlyArray<RoleAuditEntry>>([]);
  protected readonly roleAuditLoading = signal<boolean>(false);
  protected readonly agentStatus = signal<AgentConnectivityStatus | null>(null);
  protected readonly agentStatusLoading = signal<boolean>(false);
  protected readonly draft = signal<DraftUser>({ ...DEFAULT_DRAFT });
  protected readonly editingEmail = signal<string | null>(null);
  protected readonly availableRoles: ReadonlyArray<UserRole> = [
    'app_owner',
    'admin',
    'business_user',
    'it_user',
    'read_only'
  ];
  protected readonly providerOptions: ReadonlyArray<string> = ['entra-id', 'email-otp'];

  constructor() {
    addIcons({
      addCircleOutline,
      alertCircleOutline,
      checkmarkCircleOutline,
      closeCircleOutline,
      cloudOfflineOutline,
      cloudOutline,
      pencilOutline,
      peopleOutline,
      pulseOutline,
      refreshOutline,
      saveOutline,
      shieldCheckmarkOutline,
      swapVerticalOutline,
      trashOutline
    });
  }

  async ngOnInit(): Promise<void> {
    await this.refresh();
  }

  protected async refresh(): Promise<void> {
    this.loading.set(true);
    this.errorMessage.set(null);
    try {
      const [users, storage] = await Promise.all([
        this.userService.listUsers(),
        this.userService.getStorageInfo().catch(() => ({ backend: 'unknown', userCount: 0, cosmosError: null }))
      ]);
      this.users.set(users);
      this.storageBackend.set(storage.backend);
      await Promise.all([this.loadRoleAudit(), this.loadAgentStatus()]);
    } catch (err) {
      this.errorMessage.set(this.toMessage(err));
    } finally {
      this.loading.set(false);
    }
  }

  protected getRoleLabel(role: UserRole | string): string {
    return this.userService.getRoleLabel(role);
  }

  protected getRoleColor(role: UserRole | string): string {
    switch (role) {
      case 'app_owner':
        return 'success';
      case 'admin':
        return 'danger';
      case 'it_user':
        return 'tertiary';
      case 'business_user':
        return 'primary';
      case 'read_only':
        return 'medium';
      default:
        return 'medium';
    }
  }

  protected isEditing(email: string): boolean {
    return this.editingEmail() === email.toLowerCase();
  }

  protected beginEdit(user: DirectoryUser): void {
    this.successMessage.set(null);
    this.errorMessage.set(null);
    this.editingEmail.set(user.email.toLowerCase());
    this.draft.set({
      name: user.name,
      email: user.email,
      role: user.role,
      provider: user.provider
    });
  }

  protected cancelEdit(): void {
    this.editingEmail.set(null);
    this.draft.set({ ...DEFAULT_DRAFT });
  }

  protected beginCreate(): void {
    this.successMessage.set(null);
    this.errorMessage.set(null);
    this.editingEmail.set(null);
    this.draft.set({ ...DEFAULT_DRAFT });
  }

  protected updateDraft<K extends keyof DraftUser>(key: K, value: DraftUser[K]): void {
    this.draft.update((d) => ({ ...d, [key]: value }));
  }

  protected async save(): Promise<void> {
    const current = this.draft();
    const trimmedEmail = current.email.trim().toLowerCase();
    if (!trimmedEmail || !trimmedEmail.includes('@')) {
      this.errorMessage.set('A valid email is required.');
      return;
    }
    if (!current.name.trim()) {
      this.errorMessage.set('Name is required.');
      return;
    }
    this.loading.set(true);
    this.errorMessage.set(null);
    this.successMessage.set(null);
    try {
      const editing = this.editingEmail();
      if (editing) {
        const payload: UserUpdatePayload = {
          name: current.name.trim(),
          role: current.role,
          provider: current.provider
        };
        await this.userService.updateUser(editing, payload);
        this.successMessage.set(`Updated ${editing}.`);
      } else {
        const payload: UserCreatePayload = {
          name: current.name.trim(),
          email: trimmedEmail,
          role: current.role,
          provider: current.provider
        };
        await this.userService.createUser(payload);
        this.successMessage.set(`Added ${trimmedEmail}.`);
      }
      this.editingEmail.set(null);
      this.draft.set({ ...DEFAULT_DRAFT });
      await this.refresh();
    } catch (err) {
      this.errorMessage.set(this.toMessage(err));
    } finally {
      this.loading.set(false);
    }
  }

  protected async remove(user: DirectoryUser): Promise<void> {
    const confirmed = window.confirm(`Remove ${user.email}? This deletes the directory record only.`);
    if (!confirmed) {
      return;
    }
    this.loading.set(true);
    this.errorMessage.set(null);
    this.successMessage.set(null);
    try {
      await this.userService.deleteUser(user.email);
      this.successMessage.set(`Removed ${user.email}.`);
      await this.refresh();
    } catch (err) {
      this.errorMessage.set(this.toMessage(err));
    } finally {
      this.loading.set(false);
    }
  }

  protected async runSeed(): Promise<void> {
    this.loading.set(true);
    this.errorMessage.set(null);
    this.successMessage.set(null);
    try {
      const summary = await this.userService.seedUsers();
      this.successMessage.set(
        `Seed completed (backend=${summary.backend}). Created ${summary.createdCount}, skipped ${summary.skippedCount}.`
      );
      await this.refresh();
    } catch (err) {
      this.errorMessage.set(this.toMessage(err));
    } finally {
      this.loading.set(false);
    }
  }

  protected canQuickMigrate(user: DirectoryUser): boolean {
    return user.role === 'app_owner' || user.role === 'admin';
  }

  protected quickMigrateLabel(user: DirectoryUser): string {
    if (user.role === 'admin') {
      return 'Promote to App Owner';
    }
    if (user.role === 'app_owner') {
      return 'Demote to Admin';
    }
    return 'Migrate role';
  }

  protected async quickMigrate(user: DirectoryUser): Promise<void> {
    if (!this.canQuickMigrate(user)) {
      return;
    }
    const targetRole: UserRole = user.role === 'admin' ? 'app_owner' : 'admin';
    const confirmed = window.confirm(
      `${this.quickMigrateLabel(user)} for ${user.email}? This action will be written to the audit log.`
    );
    if (!confirmed) {
      return;
    }

    this.loading.set(true);
    this.errorMessage.set(null);
    this.successMessage.set(null);
    try {
      const result = await this.userService.migrateRole(user.email, {
        targetRole: targetRole as 'app_owner' | 'admin',
        reason: `One-click migration from admin users page (${user.role} -> ${targetRole})`
      });
      this.successMessage.set(
        `Role migrated for ${result.email}: ${this.getRoleLabel(result.previousRole)} -> ${this.getRoleLabel(result.newRole)}.`
      );
      await this.refresh();
    } catch (err) {
      this.errorMessage.set(this.toMessage(err));
    } finally {
      this.loading.set(false);
    }
  }

  protected agentStatusColor(value: boolean): string {
    return value ? 'success' : 'danger';
  }

  protected trackUser(_index: number, user: DirectoryUser): string {
    return user.id || user.email;
  }

  protected backendIcon(): string {
    return this.storageBackend() === 'cosmos' ? 'cloud-outline' : 'cloud-offline-outline';
  }

  protected backendLabel(): string {
    const backend = this.storageBackend();
    if (backend === 'cosmos') {
      return 'Azure Cosmos DB (private endpoint)';
    }
    if (backend === 'file') {
      return 'Local file fallback (api/data/users-store.json)';
    }
    return 'Unknown';
  }

  private async loadRoleAudit(): Promise<void> {
    this.roleAuditLoading.set(true);
    try {
      const audit = await this.userService.listRoleAudit(30);
      this.roleAudit.set(audit);
    } catch {
      this.roleAudit.set([]);
    } finally {
      this.roleAuditLoading.set(false);
    }
  }

  private async loadAgentStatus(): Promise<void> {
    this.agentStatusLoading.set(true);
    try {
      const status = await this.userService.getAgentConnectivityStatus();
      this.agentStatus.set(status);
    } catch {
      this.agentStatus.set(null);
    } finally {
      this.agentStatusLoading.set(false);
    }
  }

  private toMessage(err: unknown): string {
    if (err instanceof Error) {
      return err.message;
    }
    return String(err);
  }
}
