import { Injectable, computed, inject, signal } from '@angular/core';

import { AppConfigService } from './app-config.service';
import { AuthService } from './auth.service';

export type UserRole = 'app_owner' | 'admin' | 'business_user' | 'it_user' | 'read_only';

export type SiteSection = 'business' | 'docs' | 'admin' | 'users_admin' | 'cosmos_admin';

export interface DirectoryUser {
  readonly id: string;
  readonly email: string;
  readonly name: string;
  readonly role: UserRole;
  readonly provider: string;
  readonly createdAt: string;
  readonly updatedAt: string;
}

export interface CurrentUserRole {
  readonly email: string;
  readonly name: string;
  readonly role: UserRole;
  readonly provider: string;
  readonly isInternal: boolean;
  readonly inDirectory: boolean;
  readonly sections: ReadonlyArray<SiteSection>;
}

export interface UserCreatePayload {
  readonly name: string;
  readonly email: string;
  readonly role: UserRole;
  readonly provider?: string;
}

export interface UserUpdatePayload {
  readonly name?: string;
  readonly role?: UserRole;
  readonly provider?: string;
}

export interface RoleMigrationPayload {
  readonly targetRole: Extract<UserRole, 'app_owner' | 'admin'>;
  readonly reason?: string;
}

export interface RoleMigrationResult {
  readonly email: string;
  readonly previousRole: UserRole;
  readonly newRole: UserRole;
  readonly auditId: string;
  readonly changedBy: string;
  readonly changedAtUtc: string;
}

export interface RoleAuditEntry {
  readonly auditId: string;
  readonly email: string;
  readonly name: string;
  readonly previousRole: UserRole;
  readonly newRole: UserRole;
  readonly reason: string;
  readonly changedBy: string;
  readonly changedAtUtc: string;
}

export interface LoginAuditEntry {
  readonly eventId: string;
  readonly eventType: string;
  readonly occurredAtUtc: string;
  readonly email: string;
  readonly provider: string;
  readonly success: boolean;
  readonly message: string;
  readonly clientIp: string;
  readonly userAgent: string;
  readonly sessionHint: string;
}

export interface LoginAuditPage {
  readonly total: number;
  readonly limit: number;
  readonly offset: number;
  readonly items: ReadonlyArray<LoginAuditEntry>;
}

export interface LoginAuditQuery {
  readonly limit?: number;
  readonly offset?: number;
  readonly eventType?: string;
  readonly success?: boolean;
  readonly email?: string;
  readonly sinceIso?: string;
}

export interface LoginAuditDailyBucket {
  readonly day: string;
  readonly success: number;
  readonly failure: number;
}

export interface LoginAuditBreakdown {
  readonly eventType?: string;
  readonly provider?: string;
  readonly success: number;
  readonly failure: number;
}

export interface LoginAuditSummary {
  readonly windowDays: number;
  readonly successTotal: number;
  readonly failureTotal: number;
  readonly uniqueEmails: number;
  readonly totalEvents: number;
  readonly daily: ReadonlyArray<LoginAuditDailyBucket>;
  readonly byEventType: ReadonlyArray<LoginAuditBreakdown>;
  readonly byProvider: ReadonlyArray<LoginAuditBreakdown>;
}

export interface AgentConnectivityStatus {
  readonly checkedAtUtc: string;
  readonly foundryProjectEndpoint: string;
  readonly modelDeployment: string;
  readonly authMode: string;
  readonly foundryReachable: boolean;
  readonly endpointStatusCode?: number | null;
  readonly modelDeploymentConfigured: boolean;
  readonly authModeValid: boolean;
  readonly authCredentialConfigured: boolean;
  readonly issues: ReadonlyArray<string>;
}

export interface BriefEmailRequest {
  readonly recipients: ReadonlyArray<string>;
  readonly subject: string;
  readonly htmlBody: string;
  readonly textBody?: string;
}

export interface BriefEmailFailure {
  readonly email: string;
  readonly error: string;
}

export interface BriefEmailResponse {
  readonly sentCount: number;
  readonly failedCount: number;
  readonly failures: ReadonlyArray<BriefEmailFailure>;
}

/** Free-form payload persisted in the lakehouse cache row (`cache.daily_brief`).
 *  Mirrors the operational data the Daily Brief page renders so a cache-hit
 *  rebuild produces the exact same UI without re-querying the warehouse. */
export interface DailyBriefCachePayload {
  readonly kpis?: ReadonlyArray<unknown>;
  readonly severity?: ReadonlyArray<unknown>;
  readonly topAtRisk?: ReadonlyArray<unknown>;
  readonly shortagesBySeverity?: ReadonlyArray<unknown>;
  readonly plantsRollup?: ReadonlyArray<unknown>;
  readonly [key: string]: unknown;
}

export interface DailyBriefCacheResponse {
  readonly cached: boolean;
  readonly briefDate: string | null;
  readonly generatedAtUtc: string | null;
  readonly agentSource: string;
  readonly summary: string;
  readonly generatedBy: string;
  readonly payload: DailyBriefCachePayload;
}

export interface DailyBriefCacheWriteRequest {
  readonly briefDate: string;
  readonly summary: string;
  readonly agentSource: string;
  readonly payload: DailyBriefCachePayload;
}

export interface DailyBriefCacheWriteResponse {
  readonly persisted: boolean;
  readonly briefDate: string;
  readonly message?: string | null;
}

const ROLE_LABELS: Record<UserRole, string> = {
  app_owner: 'App Owner',
  admin: 'Admin',
  business_user: 'Business User',
  it_user: 'IT User',
  read_only: 'Read-Only Guest'
};

const SECTION_LABELS: Record<SiteSection, string> = {
  business: 'Business & Operations',
  docs: 'System Design & Documentation',
  admin: 'IT / Admin Operations',
  users_admin: 'Users Maintenance',
  cosmos_admin: 'Cosmos DB Tables'
};

@Injectable({ providedIn: 'root' })
export class UserManagementService {
  private readonly authService = inject(AuthService);
  private readonly configService = inject(AppConfigService);

  private readonly currentRoleSignal = signal<CurrentUserRole | null>(null);
  private readonly currentRoleLoading = signal<boolean>(false);
  private readonly currentRoleError = signal<string | null>(null);

  readonly currentRole = computed(() => this.currentRoleSignal());
  readonly currentSections = computed<ReadonlyArray<SiteSection>>(
    () => this.currentRoleSignal()?.sections ?? []
  );
  readonly isAdmin = computed<boolean>(() => this.currentRoleSignal()?.role === 'admin');
  readonly isAppOwner = computed<boolean>(() => this.currentRoleSignal()?.role === 'app_owner');
  readonly isBusinessUser = computed<boolean>(
    () => this.currentRoleSignal()?.role === 'business_user'
  );
  readonly isItUser = computed<boolean>(() => this.currentRoleSignal()?.role === 'it_user');
  readonly isReadOnly = computed<boolean>(() => this.currentRoleSignal()?.role === 'read_only');
  readonly isLoading = computed<boolean>(() => this.currentRoleLoading());
  readonly lastError = computed<string | null>(() => this.currentRoleError());

  getRoleLabel(role: UserRole | string | undefined): string {
    if (!role) {
      return 'Unknown';
    }
    return ROLE_LABELS[role as UserRole] ?? role;
  }

  getSectionLabel(section: SiteSection): string {
    return SECTION_LABELS[section];
  }

  hasSection(section: SiteSection): boolean {
    return this.currentSections().includes(section);
  }

  /** Force a refresh of the current user's role from the API. */
  async refreshCurrentRole(): Promise<CurrentUserRole | null> {
    if (!this.authService.isAuthenticated()) {
      this.currentRoleSignal.set(null);
      return null;
    }
    this.currentRoleLoading.set(true);
    this.currentRoleError.set(null);
    try {
      const data = await this.request<CurrentUserRole>('GET', '/users/me');
      this.currentRoleSignal.set(data);
      return data;
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      this.currentRoleError.set(message);
      this.currentRoleSignal.set(null);
      return null;
    } finally {
      this.currentRoleLoading.set(false);
    }
  }

  clearCurrentRole(): void {
    this.currentRoleSignal.set(null);
    this.currentRoleError.set(null);
  }

  async listUsers(): Promise<ReadonlyArray<DirectoryUser>> {
    return this.request<DirectoryUser[]>('GET', '/users');
  }

  async createUser(payload: UserCreatePayload): Promise<DirectoryUser> {
    return this.request<DirectoryUser>('POST', '/users', payload);
  }

  async updateUser(email: string, payload: UserUpdatePayload): Promise<DirectoryUser> {
    return this.request<DirectoryUser>('PUT', `/users/${encodeURIComponent(email)}`, payload);
  }

  async deleteUser(email: string): Promise<void> {
    await this.request<null>('DELETE', `/users/${encodeURIComponent(email)}`, undefined, true);
  }

  async listAllowedRoles(): Promise<ReadonlyArray<UserRole>> {
    return this.request<UserRole[]>('GET', '/users/roles');
  }

  async getStorageInfo(): Promise<{ backend: string; userCount: number; cosmosError: string | null }> {
    return this.request<{ backend: string; userCount: number; cosmosError: string | null }>(
      'GET',
      '/users/storage-info'
    );
  }

  async seedUsers(): Promise<{
    backend: string;
    createdCount: number;
    skippedCount: number;
    errorCount: number;
    created: string[];
    skipped: string[];
    errors: ReadonlyArray<{ email: string; error: string }>;
  }> {
    return this.request('POST', '/users/seed');
  }

  async migrateRole(email: string, payload: RoleMigrationPayload): Promise<RoleMigrationResult> {
    return this.request<RoleMigrationResult>(
      'POST',
      `/users/${encodeURIComponent(email)}/migrate-role`,
      payload
    );
  }

  async listRoleAudit(limit = 100): Promise<ReadonlyArray<RoleAuditEntry>> {
    const safeLimit = Math.max(1, Math.min(500, limit));
    return this.request<RoleAuditEntry[]>('GET', `/users/role-audit?limit=${safeLimit}`);
  }

  async listLoginAudit(
    params: LoginAuditQuery = {}
  ): Promise<LoginAuditPage> {
    const search = new URLSearchParams();
    if (params.limit != null) {
      search.set('limit', String(Math.max(1, Math.min(500, params.limit))));
    }
    if (params.offset != null) {
      search.set('offset', String(Math.max(0, params.offset)));
    }
    if (params.eventType) {
      search.set('eventType', params.eventType);
    }
    if (params.success != null) {
      search.set('success', params.success ? 'true' : 'false');
    }
    if (params.email) {
      search.set('email', params.email);
    }
    if (params.sinceIso) {
      search.set('sinceIso', params.sinceIso);
    }
    const qs = search.toString();
    return this.request<LoginAuditPage>(
      'GET',
      `/audit/login${qs ? `?${qs}` : ''}`
    );
  }

  async getLoginAuditSummary(days = 14): Promise<LoginAuditSummary> {
    const safe = Math.max(1, Math.min(90, days));
    return this.request<LoginAuditSummary>(
      'GET',
      `/audit/login/summary?days=${safe}`
    );
  }

  async getAgentConnectivityStatus(): Promise<AgentConnectivityStatus> {
    return this.request<AgentConnectivityStatus>('GET', '/agents/status');
  }

  /**
   * Send the formatted Daily Brief email to a list of recipients. The
   * backend uses Azure Communication Services Email to deliver an HTML +
   * plain-text message and returns per-recipient success/failure counts.
   */
  async sendBriefEmail(payload: BriefEmailRequest): Promise<BriefEmailResponse> {
    return this.request<BriefEmailResponse>('POST', '/briefing/send-email', payload);
  }

  /**
   * Fetch the cached Daily Brief for ``briefDate`` (YYYY-MM-DD). Defaults to
   * today (UTC) on the server when omitted. Returns ``cached=false`` when no
   * row exists yet -- callers should regenerate in that case.
   */
  async getCachedDailyBrief(briefDate?: string): Promise<DailyBriefCacheResponse> {
    const qs = briefDate ? `?date=${encodeURIComponent(briefDate)}` : '';
    return this.request<DailyBriefCacheResponse>('GET', `/briefing/daily-brief${qs}`);
  }

  /**
   * Persist a freshly-generated Daily Brief into the lakehouse cache so the
   * next visitor for that date sees it instantly. Idempotent: re-posting the
   * same ``briefDate`` atomically replaces the previous row via a Delta
   * partition overwrite.
   */
  async saveCachedDailyBrief(
    payload: DailyBriefCacheWriteRequest
  ): Promise<DailyBriefCacheWriteResponse> {
    return this.request<DailyBriefCacheWriteResponse>(
      'POST',
      '/briefing/daily-brief',
      payload
    );
  }

  /** Drop the cached row for ``briefDate`` (used by the Regenerate flow). */
  async deleteCachedDailyBrief(briefDate: string): Promise<DailyBriefCacheWriteResponse> {
    return this.request<DailyBriefCacheWriteResponse>(
      'DELETE',
      `/briefing/daily-brief?date=${encodeURIComponent(briefDate)}`
    );
  }

  private async request<T>(
    method: 'GET' | 'POST' | 'PUT' | 'DELETE',
    path: string,
    body?: unknown,
    allowEmptyResponse = false
  ): Promise<T> {
    const base = this.requireApiBase();
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }
    const token = this.authService.accessToken;
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
    const response = await fetch(`${base}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body)
    });
    if (!response.ok) {
      throw new Error(await this.extractError(response));
    }
    if (allowEmptyResponse || response.status === 204) {
      return null as T;
    }
    return (await response.json()) as T;
  }

  private requireApiBase(): string {
    const auth = this.configService.runtimeConfig.auth;
    const explicit = (auth?.apiBaseUrl || '').trim();
    if (explicit) {
      return explicit.endsWith('/') ? explicit.slice(0, -1) : explicit;
    }
    const ai = this.configService.runtimeConfig.aiAgent;
    if (ai?.endpoint) {
      const trimmed = ai.endpoint.endsWith('/') ? ai.endpoint.slice(0, -1) : ai.endpoint;
      return trimmed;
    }
    throw new Error('No API base URL configured for user management.');
  }

  private async extractError(response: Response): Promise<string> {
    try {
      const body = await response.json();
      if (typeof body?.detail === 'string' && body.detail) {
        return body.detail;
      }
    } catch {
      // ignore
    }
    return `Request failed (${response.status} ${response.statusText}).`;
  }
}
