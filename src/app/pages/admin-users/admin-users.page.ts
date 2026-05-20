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
  cloudOfflineOutline,
  cloudOutline,
  pencilOutline,
  peopleOutline,
  refreshOutline,
  saveOutline,
  shieldCheckmarkOutline,
  trashOutline
} from 'ionicons/icons';

import {
  DirectoryUser,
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
  protected readonly draft = signal<DraftUser>({ ...DEFAULT_DRAFT });
  protected readonly editingEmail = signal<string | null>(null);
  protected readonly availableRoles: ReadonlyArray<UserRole> = [
    'app_owner',
    'admin',
    'business_user',
    'it_user'
  ];
  protected readonly providerOptions: ReadonlyArray<string> = ['entra-id', 'email-otp'];

  constructor() {
    addIcons({
      addCircleOutline,
      alertCircleOutline,
      cloudOfflineOutline,
      cloudOutline,
      pencilOutline,
      peopleOutline,
      refreshOutline,
      saveOutline,
      shieldCheckmarkOutline,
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

  private toMessage(err: unknown): string {
    if (err instanceof Error) {
      return err.message;
    }
    return String(err);
  }
}
