import { Injectable, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';

import { AppConfigService, AuthRuntimeConfig } from './app-config.service';

export interface AuthUser {
  readonly sub: string;
  readonly email: string;
  readonly name: string;
  readonly provider: 'entra-id' | 'email-otp' | 'guest' | 'anonymous';
  readonly isInternal: boolean;
  readonly tenantId?: string | null;
  readonly roles?: ReadonlyArray<string>;
}

interface PersistedSession {
  readonly accessToken: string;
  readonly expiresAt: number;
  readonly user: AuthUser;
  readonly tokenSource: 'app-jwt' | 'entra-id';
}

interface OtpRequestResult {
  readonly status: 'sent' | 'redirect_to_entra';
  readonly provider: 'email-otp' | 'entra-id';
  readonly email: string;
  readonly deliveryChannel?: string;
  readonly message?: string;
  readonly expiresInSeconds?: number;
}

interface OtpVerifyResponse {
  readonly accessToken: string;
  readonly tokenType: string;
  readonly expiresIn: number;
  readonly user: AuthUser;
}

interface GuestAuthResponse {
  readonly accessToken: string;
  readonly tokenType: string;
  readonly expiresIn: number;
  readonly user: AuthUser;
}

interface AuthMetaResponse {
  readonly tenantId: string;
  readonly uiClientId: string;
  readonly apiClientId: string;
  readonly apiAppIdUri: string;
  readonly scopes: ReadonlyArray<string>;
  readonly authority: string;
  readonly internalDomains: ReadonlyArray<string>;
  readonly redirectUris: ReadonlyArray<string>;
  readonly postLogoutRedirectUris: ReadonlyArray<string>;
}

/**
 * Error subclass that carries the structured FastAPI HTTPException detail. Used
 * so callers (e.g. the login page) can detect the App-Owner allow-list rejection
 * (code === 'user_not_allowed') without re-parsing the response body.
 */
export class AuthApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly contactEmail?: string;
  readonly email?: string;

  constructor(message: string, status: number, detail?: Record<string, unknown> | null) {
    super(message);
    this.name = 'AuthApiError';
    this.status = status;
    if (detail && typeof detail === 'object') {
      const code = detail['code'];
      const contactEmail = detail['contactEmail'];
      const email = detail['email'];
      if (typeof code === 'string') this.code = code;
      if (typeof contactEmail === 'string') this.contactEmail = contactEmail;
      if (typeof email === 'string') this.email = email;
    }
  }
}

interface PkceState {
  readonly verifier: string;
  readonly state: string;
  readonly nonce: string;
  readonly returnUrl: string;
  readonly issuedAt: number;
}

const PKCE_STORAGE_KEY = 'fabriciq.auth.pkce';
const RETURN_URL_KEY = 'fabriciq.auth.returnUrl';

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly configService = inject(AppConfigService);
  private readonly router = inject(Router);

  private readonly sessionSignal = signal<PersistedSession | null>(null);
  private metaCache: AuthMetaResponse | null = null;

  readonly user = computed<AuthUser | null>(() => this.sessionSignal()?.user ?? null);
  readonly isAuthenticated = computed<boolean>(() => {
    const session = this.sessionSignal();
    if (!session) {
      return false;
    }
    return session.expiresAt > this.nowSeconds();
  });

  constructor() {
    this.restoreSession();
  }

  get authConfig(): AuthRuntimeConfig | undefined {
    return this.configService.runtimeConfig.auth;
  }

  get accessToken(): string | null {
    const session = this.sessionSignal();
    if (!session) {
      return null;
    }
    if (session.expiresAt <= this.nowSeconds()) {
      this.clearSession();
      return null;
    }
    return session.accessToken;
  }

  isInternalEmail(email: string): boolean {
    const auth = this.authConfig;
    if (!auth) {
      return false;
    }
    const lower = email.trim().toLowerCase();
    if (!lower.includes('@')) {
      return false;
    }
    const domain = lower.split('@')[1];
    return auth.internalDomains.some((d) => domain === d.toLowerCase());
  }

  async requestOtp(email: string): Promise<OtpRequestResult> {
    const apiBase = this.requireApiBase();
    const response = await fetch(`${apiBase}/auth/otp/request`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email })
    });
    if (!response.ok) {
      throw await this.buildAuthError(response);
    }
    return (await response.json()) as OtpRequestResult;
  }

  async verifyOtp(email: string, code: string): Promise<AuthUser> {
    const apiBase = this.requireApiBase();
    const response = await fetch(`${apiBase}/auth/otp/verify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, code })
    });
    if (!response.ok) {
      throw await this.buildAuthError(response);
    }
    const payload = (await response.json()) as OtpVerifyResponse;
    const session: PersistedSession = {
      accessToken: payload.accessToken,
      expiresAt: this.nowSeconds() + (payload.expiresIn || 28800),
      user: payload.user,
      tokenSource: 'app-jwt'
    };
    this.persistSession(session);
    return session.user;
  }

  async loginAsGuest(): Promise<AuthUser> {
    const apiBase = this.requireApiBase();
    const response = await fetch(`${apiBase}/auth/guest`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' }
    });
    if (!response.ok) {
      throw await this.buildAuthError(response);
    }
    const payload = (await response.json()) as GuestAuthResponse;
    const session: PersistedSession = {
      accessToken: payload.accessToken,
      expiresAt: this.nowSeconds() + (payload.expiresIn || 28800),
      user: payload.user,
      tokenSource: 'app-jwt'
    };
    this.persistSession(session);
    return session.user;
  }

  async getAuthMeta(): Promise<AuthMetaResponse> {
    if (this.metaCache) {
      return this.metaCache;
    }
    const apiBase = this.requireApiBase();
    const response = await fetch(`${apiBase}/auth/meta`);
    if (!response.ok) {
      throw new Error(await this.extractError(response));
    }
    this.metaCache = (await response.json()) as AuthMetaResponse;
    return this.metaCache;
  }

  async beginEntraLogin(email: string | null, returnUrl: string): Promise<void> {
    const auth = this.requireAuthConfig();
    let meta: AuthMetaResponse | null = null;
    let uiClientId = this.cleanAuthValue(auth.uiClientId);
    let authority = this.cleanAuthValue(auth.authority);
    let scopes = this.cleanAuthScopes(auth.scopes);
    try {
      meta = await this.getAuthMeta();
      uiClientId = uiClientId || this.cleanAuthValue(meta.uiClientId);
      authority = authority || this.cleanAuthValue(meta.authority);
      if (!scopes.length) {
        scopes = this.cleanAuthScopes(meta.scopes);
      }
    } catch {
      // Meta is best-effort; rely on config values when API is unreachable.
    }
    if (!uiClientId || !authority || scopes.length === 0) {
      throw new Error(
        'Microsoft Entra ID sign-in is not yet configured. Run scripts/bootstrap_entra_auth.ps1 to create the app registrations and populate auth config.'
      );
    }
    const verifier = this.generateCodeVerifier();
    const challenge = await this.computeCodeChallenge(verifier);
    const state = this.generateRandomString(32);
    const nonce = this.generateRandomString(32);
    const pkce: PkceState = {
      verifier,
      state,
      nonce,
      returnUrl,
      issuedAt: this.nowSeconds()
    };
    sessionStorage.setItem(PKCE_STORAGE_KEY, JSON.stringify(pkce));
    const params = new URLSearchParams({
      client_id: uiClientId,
      response_type: 'code',
      redirect_uri: auth.redirectUri,
      response_mode: 'query',
      scope: ['openid', 'profile', 'email', 'offline_access', ...scopes].join(' '),
      state,
      nonce,
      code_challenge: challenge,
      code_challenge_method: 'S256'
    });
    if (email) {
      params.set('login_hint', email);
    }
    const authorizeUrl = `${this.trimSlash(authority)}/oauth2/v2.0/authorize?${params.toString()}`;
    window.location.assign(authorizeUrl);
  }

  async completeEntraLogin(code: string, state: string): Promise<AuthUser> {
    const auth = this.requireAuthConfig();
    const stored = sessionStorage.getItem(PKCE_STORAGE_KEY);
    if (!stored) {
      throw new Error('No active sign-in attempt found. Please try again.');
    }
    const pkce = JSON.parse(stored) as PkceState;
    if (pkce.state !== state) {
      sessionStorage.removeItem(PKCE_STORAGE_KEY);
      throw new Error('Sign-in state mismatch. Please try again.');
    }
    sessionStorage.removeItem(PKCE_STORAGE_KEY);

    let uiClientId = this.cleanAuthValue(auth.uiClientId);
    let authority = this.cleanAuthValue(auth.authority);
    let scopes = this.cleanAuthScopes(auth.scopes);
    try {
      const meta = await this.getAuthMeta();
      uiClientId = uiClientId || this.cleanAuthValue(meta.uiClientId);
      authority = authority || this.cleanAuthValue(meta.authority);
      if (!scopes.length) {
        scopes = this.cleanAuthScopes(meta.scopes);
      }
    } catch {
      // ignore — fall back to config
    }
    if (!uiClientId || !authority || scopes.length === 0) {
      throw new Error(
        'Microsoft Entra ID sign-in is not yet configured. Run scripts/bootstrap_entra_auth.ps1 to create the app registrations and populate auth config.'
      );
    }

    const body = new URLSearchParams({
      client_id: uiClientId,
      scope: ['openid', 'profile', 'email', 'offline_access', ...scopes].join(' '),
      code,
      redirect_uri: auth.redirectUri,
      grant_type: 'authorization_code',
      code_verifier: pkce.verifier
    });

    const tokenUrl = `${this.trimSlash(authority)}/oauth2/v2.0/token`;
    const response = await fetch(tokenUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: body.toString()
    });
    if (!response.ok) {
      throw new Error(await this.extractError(response));
    }
    const payload = (await response.json()) as {
      access_token: string;
      expires_in: number;
      id_token?: string;
    };
    const user = this.deriveUserFromIdToken(payload.id_token) ?? this.deriveUserFromAccessToken(payload.access_token);
    const session: PersistedSession = {
      accessToken: payload.access_token,
      expiresAt: this.nowSeconds() + (payload.expires_in || 3600),
      user,
      tokenSource: 'entra-id'
    };
    this.persistSession(session);
    return user;
  }

  consumePostLoginReturnUrl(): string {
    const stored = sessionStorage.getItem(RETURN_URL_KEY);
    if (stored) {
      sessionStorage.removeItem(RETURN_URL_KEY);
      return stored;
    }
    return '/';
  }

  rememberReturnUrl(url: string): void {
    sessionStorage.setItem(RETURN_URL_KEY, url);
  }

  logout(navigateToLogin = true): void {
    const auth = this.authConfig;
    const session = this.sessionSignal();
    this.clearSession();
    if (session?.tokenSource === 'entra-id' && auth) {
      const authority = auth.authority;
      if (authority) {
        const params = new URLSearchParams({
          post_logout_redirect_uri: auth.postLogoutRedirectUri || `${window.location.origin}/login`
        });
        window.location.assign(`${this.trimSlash(authority)}/oauth2/v2.0/logout?${params.toString()}`);
        return;
      }
    }
    if (navigateToLogin) {
      void this.router.navigate(['/login']);
    }
  }

  private persistSession(session: PersistedSession): void {
    this.sessionSignal.set(session);
    const auth = this.authConfig;
    const storageKey = auth?.storageKey ?? 'fabriciq.auth.session';
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(session));
    } catch {
      // Storage may be unavailable (private mode); silent fallback to in-memory only.
    }
  }

  private restoreSession(): void {
    let storageKey = 'fabriciq.auth.session';
    try {
      const auth = this.configService.runtimeConfig.auth;
      if (auth?.storageKey) {
        storageKey = auth.storageKey;
      }
    } catch {
      // Config not loaded yet — fall back to default storage key.
    }
    try {
      const raw = sessionStorage.getItem(storageKey);
      if (!raw) {
        return;
      }
      const session = JSON.parse(raw) as PersistedSession;
      if (session.expiresAt > this.nowSeconds()) {
        this.sessionSignal.set(session);
      } else {
        sessionStorage.removeItem(storageKey);
      }
    } catch {
      // ignore
    }
  }

  private clearSession(): void {
    this.sessionSignal.set(null);
    const auth = this.authConfig;
    const storageKey = auth?.storageKey ?? 'fabriciq.auth.session';
    try {
      sessionStorage.removeItem(storageKey);
    } catch {
      // ignore
    }
  }

  private requireApiBase(): string {
    const auth = this.requireAuthConfig();
    const base = (auth.apiBaseUrl || '').trim();
    if (base) {
      return this.trimSlash(base);
    }
    // Fall back to AI agent endpoint when explicit apiBaseUrl absent.
    const ai = this.configService.runtimeConfig.aiAgent;
    if (ai?.endpoint) {
      return this.trimSlash(ai.endpoint);
    }
    throw new Error('Auth API base URL is not configured.');
  }

  private requireAuthConfig(): AuthRuntimeConfig {
    const auth = this.authConfig;
    if (!auth) {
      throw new Error('Auth configuration is missing from app-config.json.');
    }
    return auth;
  }

  private trimSlash(value: string): string {
    return value.endsWith('/') ? value.slice(0, -1) : value;
  }

  /**
   * Treat placeholder/sentinel auth values (empty, "-", "placeholder", etc.) as unset
   * so callers fall back to /auth/meta instead of building broken Entra URLs.
   */
  private cleanAuthValue(value: string | null | undefined): string {
    if (value === null || value === undefined) {
      return '';
    }
    const trimmed = String(value).trim();
    if (!trimmed) {
      return '';
    }
    const placeholders = new Set(['-', '--', 'none', 'null', 'undefined', 'placeholder', 'tbd', 'todo']);
    if (placeholders.has(trimmed.toLowerCase())) {
      return '';
    }
    return trimmed;
  }

  private cleanAuthScopes(scopes: ReadonlyArray<string> | null | undefined): string[] {
    if (!scopes || !scopes.length) {
      return [];
    }
    return scopes.map((s) => this.cleanAuthValue(s)).filter((s) => s.length > 0);
  }

  private nowSeconds(): number {
    return Math.floor(Date.now() / 1000);
  }

  private generateCodeVerifier(): string {
    return this.generateRandomString(64);
  }

  private async computeCodeChallenge(verifier: string): Promise<string> {
    const encoder = new TextEncoder();
    const data = encoder.encode(verifier);
    const digest = await crypto.subtle.digest('SHA-256', data);
    return this.base64UrlEncode(new Uint8Array(digest));
  }

  private generateRandomString(byteLength: number): string {
    const buf = new Uint8Array(byteLength);
    crypto.getRandomValues(buf);
    return this.base64UrlEncode(buf);
  }

  private base64UrlEncode(buf: Uint8Array): string {
    let str = '';
    for (let i = 0; i < buf.length; i++) {
      str += String.fromCharCode(buf[i]);
    }
    return btoa(str).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
  }

  private base64UrlDecode(value: string): string {
    const padded = value.replace(/-/g, '+').replace(/_/g, '/');
    const padLen = padded.length % 4 === 0 ? 0 : 4 - (padded.length % 4);
    return atob(padded + '='.repeat(padLen));
  }

  private deriveUserFromIdToken(idToken: string | undefined): AuthUser | null {
    if (!idToken) {
      return null;
    }
    return this.deriveUserFromJwt(idToken);
  }

  private deriveUserFromAccessToken(accessToken: string): AuthUser {
    const fromJwt = this.deriveUserFromJwt(accessToken);
    if (fromJwt) {
      return fromJwt;
    }
    return {
      sub: 'unknown',
      email: 'unknown@unknown',
      name: 'Microsoft user',
      provider: 'entra-id',
      isInternal: true,
      roles: []
    };
  }

  private deriveUserFromJwt(token: string): AuthUser | null {
    try {
      const parts = token.split('.');
      if (parts.length < 2) {
        return null;
      }
      const decoded = this.base64UrlDecode(parts[1]);
      const claims = JSON.parse(decoded) as Record<string, unknown>;
      const email =
        (claims['preferred_username'] as string | undefined) ||
        (claims['upn'] as string | undefined) ||
        (claims['email'] as string | undefined) ||
        (claims['unique_name'] as string | undefined) ||
        '';
      const name = (claims['name'] as string | undefined) || email || 'Microsoft user';
      const sub = (claims['oid'] as string | undefined) || (claims['sub'] as string | undefined) || '';
      const tid = (claims['tid'] as string | undefined) || null;
      const rolesClaim = claims['roles'];
      const roles = Array.isArray(rolesClaim) ? (rolesClaim as string[]) : [];
      return {
        sub,
        email,
        name,
        provider: 'entra-id',
        isInternal: this.isInternalEmail(email),
        tenantId: tid,
        roles
      };
    } catch {
      return null;
    }
  }

  private async extractError(response: Response): Promise<string> {
    const err = await this.buildAuthError(response);
    return err.message;
  }

  private async buildAuthError(response: Response): Promise<AuthApiError> {
    let detail: unknown = null;
    let raw: unknown = null;
    try {
      raw = await response.json();
      detail = (raw as { detail?: unknown })?.detail ?? raw;
    } catch {
      // Fall through to status-based message.
    }
    let message = `Request failed (${response.status} ${response.statusText}).`;
    let structured: Record<string, unknown> | null = null;
    if (typeof detail === 'string' && detail) {
      message = detail;
    } else if (detail && typeof detail === 'object') {
      structured = detail as Record<string, unknown>;
      const detailMessage = structured['message'];
      if (typeof detailMessage === 'string' && detailMessage) {
        message = detailMessage;
      }
    } else if (raw && typeof raw === 'object') {
      const errorDescription =
        (raw as { error_description?: string }).error_description ||
        (raw as { error?: string }).error;
      if (typeof errorDescription === 'string' && errorDescription) {
        message = errorDescription;
      }
    }
    return new AuthApiError(message, response.status, structured);
  }
}
