import { Component, computed, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, Router } from '@angular/router';
import {
  IonButton,
  IonContent,
  IonHeader,
  IonIcon,
  IonNote,
  IonTitle,
  IonToolbar
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import { lockClosedOutline, mailOutline, logOutOutline } from 'ionicons/icons';

import { AuthService } from '../../services/auth.service';

const DEFAULT_CONTACT_EMAIL = 'myaacoub@microsoft.com';

@Component({
  selector: 'app-access-denied-page',
  standalone: true,
  imports: [
    CommonModule,
    IonHeader,
    IonToolbar,
    IonTitle,
    IonContent,
    IonButton,
    IonIcon,
    IonNote
  ],
  templateUrl: './access-denied.page.html',
  styleUrls: ['./access-denied.page.scss']
})
export class AccessDeniedPageComponent {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly auth = inject(AuthService);

  private readonly params = toQueryParamSignal(this.route);

  readonly email = computed<string>(() => this.params().get('email') || '');
  readonly contactEmail = computed<string>(
    () => this.params().get('contact') || DEFAULT_CONTACT_EMAIL
  );
  readonly mailtoLink = computed<string>(() => {
    const email = this.contactEmail();
    const subject = encodeURIComponent('Fabric IQ access request');
    const account = this.email() || 'my account';
    const body = encodeURIComponent(
      `Hello,\n\nPlease grant access to Fabric IQ for ${account}.\n\nThank you.`
    );
    return `mailto:${email}?subject=${subject}&body=${body}`;
  });

  constructor() {
    addIcons({ lockClosedOutline, mailOutline, logOutOutline });
  }

  async returnToSignIn(): Promise<void> {
    this.auth.logout(false);
    await this.router.navigateByUrl('/login');
  }
}

function toQueryParamSignal(route: ActivatedRoute) {
  const result = signal<URLSearchParams>(new URLSearchParams());
  route.queryParamMap.subscribe((map) => {
    const params = new URLSearchParams();
    map.keys.forEach((key) => {
      const value = map.get(key);
      if (value !== null) {
        params.set(key, value);
      }
    });
    result.set(params);
  });
  return result;
}
