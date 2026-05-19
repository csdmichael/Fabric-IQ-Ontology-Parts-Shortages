import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, Router } from '@angular/router';
import { IonContent, IonHeader, IonSpinner, IonText, IonTitle, IonToolbar } from '@ionic/angular/standalone';

import { AuthService } from '../../services/auth.service';

@Component({
  selector: 'app-auth-callback-page',
  standalone: true,
  imports: [CommonModule, IonHeader, IonToolbar, IonTitle, IonContent, IonSpinner, IonText],
  template: `
    <ion-header>
      <ion-toolbar color="primary">
        <ion-title>Completing sign-in…</ion-title>
      </ion-toolbar>
    </ion-header>
    <ion-content class="ion-padding">
      <div class="callback">
        @if (errorMessage()) {
          <ion-text color="danger">
            <h2>Sign-in failed</h2>
            <p>{{ errorMessage() }}</p>
            <p><a routerLink="/login">Return to sign-in</a></p>
          </ion-text>
        } @else {
          <ion-spinner name="dots"></ion-spinner>
          <p>Finishing Microsoft Entra ID sign-in…</p>
        }
      </div>
    </ion-content>
  `,
  styles: [
    `
      .callback {
        max-width: 480px;
        margin: 5rem auto;
        text-align: center;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 1rem;
      }
    `
  ]
})
export class AuthCallbackPageComponent implements OnInit {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly auth = inject(AuthService);

  readonly errorMessage = signal<string | null>(null);

  async ngOnInit(): Promise<void> {
    const params = this.route.snapshot.queryParamMap;
    const error = params.get('error');
    if (error) {
      this.errorMessage.set(params.get('error_description') || error);
      return;
    }
    const code = params.get('code');
    const state = params.get('state');
    if (!code || !state) {
      this.errorMessage.set('Missing authorization code in callback URL.');
      return;
    }
    try {
      await this.auth.completeEntraLogin(code, state);
      const returnUrl = this.auth.consumePostLoginReturnUrl();
      await this.router.navigateByUrl(returnUrl || '/');
    } catch (err) {
      this.errorMessage.set(err instanceof Error ? err.message : 'Sign-in failed.');
    }
  }
}
