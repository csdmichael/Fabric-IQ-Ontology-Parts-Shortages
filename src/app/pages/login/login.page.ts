import { Component, computed, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import {
  IonContent,
  IonHeader,
  IonToolbar,
  IonTitle,
  IonNote,
  IonButton,
  IonItem,
  IonLabel,
  IonInput,
  IonSpinner,
  IonText,
  IonIcon
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import { mailOutline, keyOutline, refreshOutline, paperPlaneOutline } from 'ionicons/icons';

import { AuthService } from '../../services/auth.service';
import { AuthApiError } from '../../services/auth.service';
import { AppConfigService, BrandingConfig } from '../../services/app-config.service';

type LoginStep = 'email' | 'otp';

@Component({
  selector: 'app-login-page',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IonHeader,
    IonToolbar,
    IonTitle,
    IonContent,
    IonNote,
    IonButton,
    IonItem,
    IonLabel,
    IonInput,
    IonSpinner,
    IonText,
    IonIcon
  ],
  templateUrl: './login.page.html',
  styleUrls: ['./login.page.scss']
})
export class LoginPageComponent {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  private readonly appConfigService = inject(AppConfigService);

  readonly email = signal('');
  readonly code = signal('');
  readonly step = signal<LoginStep>('email');
  readonly busy = signal(false);
  readonly errorMessage = signal<string | null>(null);
  readonly infoMessage = signal<string | null>(null);
  readonly otpExpiresIn = signal<number | null>(null);
  readonly devChannelMessage = signal<string | null>(null);

  readonly internalDomains = computed<string[]>(() => {
    const auth = this.auth.authConfig;
    return auth ? [...auth.internalDomains] : [];
  });
  readonly internalDomainHints = computed<string[]>(() =>
    this.internalDomains().map((domain) => `@${domain.toLowerCase()}`)
  );
  readonly emailDomainHelpers = computed<string[]>(() => {
    const helpers = new Set<string>();
    const primary = this.primaryDomainHint().replace(/^@/, '').trim().toLowerCase();
    if (primary) {
      helpers.add(primary);
    }
    for (const domain of this.internalDomains()) {
      const normalized = domain.trim().toLowerCase();
      if (normalized) {
        helpers.add(normalized);
      }
    }
    helpers.add('microsoft.com');
    return [...helpers];
  });
  /** System name shown in the page title and header (config-driven). */
  readonly systemName = computed<string>(() => {
    const name = this.safeBranding()?.systemName?.trim();
    return name || 'Part Shortages Intelligence System';
  });
  /** Primary domain hint shown to users; falls back to first internal domain. */
  readonly primaryDomainHint = computed<string>(() => {
    const branding = this.safeBranding();
    const primary = branding?.primaryDomain?.trim();
    if (primary) {
      return primary.startsWith('@') ? primary : `@${primary}`;
    }
    const first = this.internalDomains()[0];
    return first ? `@${first}` : '';
  });

  /** Support contact email from branding config; used for the "Request access" mailto link. */
  readonly supportEmail = computed<string>(
    () => this.safeBranding()?.technicalOwner?.supportEmail?.trim() || ''
  );

  /** mailto: link prefilled with a request-access message. */
  readonly requestAccessMailto = computed<string>(() => {
    const to = this.supportEmail();
    if (!to) {
      return '';
    }
    const system = this.systemName();
    const subject = encodeURIComponent(`Access request: ${system}`);
    const account = this.email().trim() || '<your work email>';
    const body = encodeURIComponent(
      `Hello,\n\nPlease grant me access to ${system}.\n\nWork email: ${account}\n\nThank you.`
    );
    return `mailto:${to}?subject=${subject}&body=${body}`;
  });

  constructor() {
    addIcons({ mailOutline, keyOutline, refreshOutline, paperPlaneOutline });
  }

  private safeBranding(): BrandingConfig | null {
    try {
      return this.appConfigService.branding;
    } catch {
      return null;
    }
  }

  async onSubmitEmail(): Promise<void> {
    const value = this.email().trim().toLowerCase();
    this.errorMessage.set(null);
    this.infoMessage.set(null);
    this.devChannelMessage.set(null);
    if (!value || !value.includes('@')) {
      this.errorMessage.set('Enter a valid email address.');
      return;
    }
    this.email.set(value);
    this.busy.set(true);
    try {
      if (this.auth.isInternalEmail(value)) {
        const returnUrl = this.auth.consumePostLoginReturnUrl();
        this.auth.rememberReturnUrl(returnUrl);
        await this.auth.beginEntraLogin(value, returnUrl);
        return;
      }
      const result = await this.auth.requestOtp(value);
      if (result.status === 'redirect_to_entra') {
        const returnUrl = this.auth.consumePostLoginReturnUrl();
        this.auth.rememberReturnUrl(returnUrl);
        await this.auth.beginEntraLogin(value, returnUrl);
        return;
      }
      this.step.set('otp');
      this.infoMessage.set(
        `We sent a one-time code to ${value}. The code expires in ${result.expiresInSeconds ?? 600} seconds.`
      );
      this.otpExpiresIn.set(result.expiresInSeconds ?? 600);
      if (result.deliveryChannel === 'dev-log') {
        this.devChannelMessage.set(
          'Development mode: email delivery is not configured, so the OTP was written to api/data/otp-log.json.'
        );
      }
    } catch (err) {
      if (this.routeIfUserNotAllowed(err, value)) {
        return;
      }
      this.errorMessage.set(this.toMessage(err));
    } finally {
      this.busy.set(false);
    }
  }

  async onSubmitOtp(): Promise<void> {
    const code = this.code().trim();
    this.errorMessage.set(null);
    if (!code || code.length < 4) {
      this.errorMessage.set('Enter the code you received by email.');
      return;
    }
    this.busy.set(true);
    try {
      await this.auth.verifyOtp(this.email(), code);
      const returnUrl = this.auth.consumePostLoginReturnUrl();
      await this.router.navigateByUrl(returnUrl || '/');
    } catch (err) {
      if (this.routeIfUserNotAllowed(err, this.email())) {
        return;
      }
      this.errorMessage.set(this.toMessage(err));
    } finally {
      this.busy.set(false);
    }
  }

  async resendOtp(): Promise<void> {
    this.code.set('');
    await this.onSubmitEmail();
  }

  async onGuestAccess(): Promise<void> {
    this.errorMessage.set(null);
    this.infoMessage.set(null);
    this.devChannelMessage.set(null);
    this.busy.set(true);
    try {
      await this.auth.loginAsGuest();
      const returnUrl = this.auth.consumePostLoginReturnUrl();
      await this.router.navigateByUrl(returnUrl || '/');
    } catch (err) {
      this.errorMessage.set(this.toMessage(err));
    } finally {
      this.busy.set(false);
    }
  }

  resetFlow(): void {
    this.step.set('email');
    this.code.set('');
    this.errorMessage.set(null);
    this.infoMessage.set(null);
    this.devChannelMessage.set(null);
  }

  applyEmailDomain(domain: string): void {
    const normalizedDomain = domain.replace(/^@/, '').trim().toLowerCase();
    if (!normalizedDomain) {
      return;
    }
    const value = this.email().trim().toLowerCase();
    if (!value) {
      this.email.set(`@${normalizedDomain}`);
      return;
    }
    const atIndex = value.indexOf('@');
    if (atIndex < 0) {
      this.email.set(`${value}@${normalizedDomain}`);
      return;
    }
    const localPart = value.slice(0, atIndex);
    this.email.set(localPart ? `${localPart}@${normalizedDomain}` : `@${normalizedDomain}`);
  }

  private toMessage(err: unknown): string {
    if (err instanceof Error && err.message) {
      return err.message;
    }
    if (typeof err === 'string') {
      return err;
    }
    return 'Sign-in failed. Please try again.';
  }

  /**
   * When the API rejects the email/OTP with the App-Owner allow-list 403,
   * navigate to /access-denied (with the email + contact pre-populated) and
   * return true so the caller can short-circuit its inline error display.
   */
  private routeIfUserNotAllowed(err: unknown, attemptedEmail: string): boolean {
    if (!(err instanceof AuthApiError) || err.code !== 'user_not_allowed') {
      return false;
    }
    const params = new URLSearchParams();
    params.set('email', err.email || attemptedEmail);
    if (err.contactEmail) {
      params.set('contact', err.contactEmail);
    }
    void this.router.navigateByUrl(`/access-denied?${params.toString()}`);
    return true;
  }
}
