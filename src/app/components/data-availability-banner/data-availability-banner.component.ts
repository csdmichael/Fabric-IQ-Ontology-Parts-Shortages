import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { IonButton, IonIcon } from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import { cloudOfflineOutline, refreshOutline, closeOutline } from 'ionicons/icons';

import { DataAvailabilityService } from '../../services/data-availability.service';

interface BannerLine {
  readonly topic: string;
  readonly label: string;
  readonly canRetry: boolean;
}

/**
 * Floating top-of-screen banner that renders whenever one or more data
 * topics are unavailable from OneLake / the API. Replaces the legacy
 * silent-fallback-to-mock behaviour in IntegrationDataService.
 */
@Component({
  selector: 'app-data-availability-banner',
  standalone: true,
  imports: [IonButton, IonIcon],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (lines().length > 0) {
      <div class="da-banner" role="alert" aria-live="polite">
        <div class="da-banner__icon" aria-hidden="true">
          <ion-icon name="cloud-offline-outline"></ion-icon>
        </div>
        <div class="da-banner__body">
          <div class="da-banner__title">Data unavailable from OneLake</div>
          <ul class="da-banner__list">
            @for (line of lines(); track line.topic) {
              <li>
                <span class="da-banner__topic">{{ line.topic }}</span>
                <span class="da-banner__detail">{{ line.label }}</span>
                @if (line.canRetry) {
                  <ion-button
                    fill="clear"
                    size="small"
                    class="da-banner__retry"
                    (click)="onRetry(line.topic)"
                  >
                    <ion-icon slot="start" name="refresh-outline"></ion-icon>
                    Retry
                  </ion-button>
                }
                <ion-button
                  fill="clear"
                  size="small"
                  class="da-banner__dismiss"
                  (click)="onDismiss(line.topic)"
                  aria-label="Dismiss"
                >
                  <ion-icon name="close-outline"></ion-icon>
                </ion-button>
              </li>
            }
          </ul>
        </div>
      </div>
    }
  `,
  styles: [
    `
      :host {
        display: block;
        position: sticky;
        top: 0;
        z-index: 1000;
      }
      .da-banner {
        display: flex;
        align-items: center;
        gap: 4px;
        margin: 4px 6px;
        padding: 4px 6px;
        background: var(--ion-color-warning-tint, #fff7e6);
        border: 1px solid var(--ion-color-warning-shade, #d68f00);
        border-radius: 4px;
        box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
        color: var(--ion-color-warning-contrast, #1f1f1f);
        font-size: 0.7rem;
        line-height: 1.2;
      }
      .da-banner__icon ion-icon {
        font-size: 12px;
        color: var(--ion-color-warning-shade, #d68f00);
      }
      .da-banner__body {
        flex: 1;
        min-width: 0;
      }
      .da-banner__title {
        font-weight: 600;
        margin-bottom: 1px;
        font-size: 0.72rem;
      }
      .da-banner__list {
        list-style: none;
        margin: 0;
        padding: 0;
      }
      .da-banner__list li {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 4px;
        padding: 1px 0;
        font-size: 0.65rem;
      }
      .da-banner__topic {
        font-family: var(--ion-font-family, sans-serif);
        font-weight: 600;
      }
      .da-banner__detail {
        opacity: 0.85;
      }
      .da-banner__retry,
      .da-banner__dismiss {
        --padding-start: 2px;
        --padding-end: 2px;
        --padding-top: 0;
        --padding-bottom: 0;
        margin-left: auto;
        height: 18px;
        font-size: 0.6rem;
      }
    `
  ]
})
export class DataAvailabilityBannerComponent {
  private readonly availability = inject(DataAvailabilityService);

  constructor() {
    addIcons({
      'cloud-offline-outline': cloudOfflineOutline,
      'refresh-outline': refreshOutline,
      'close-outline': closeOutline
    });
  }

  protected readonly lines = computed<ReadonlyArray<BannerLine>>(() =>
    this.availability.incidents().map((i) => {
      const status = i.status ? `HTTP ${i.status}` : '';
      const code = i.code ?? '';
      const detail = i.message ?? '';
      const parts = [status, code, detail].filter((p) => !!p);
      return {
        topic: i.topic,
        label: parts.length ? parts.join(' · ') : 'Data could not be loaded.',
        canRetry: !!i.retry
      };
    })
  );

  protected onRetry(topic: string): void {
    const incident = this.availability.incidents().find((i) => i.topic === topic);
    if (incident?.retry) {
      this.availability.clear(topic);
      try {
        incident.retry();
      } catch {
        // Retry surface re-reports through the same channel; swallow here.
      }
    }
  }

  protected onDismiss(topic: string): void {
    this.availability.clear(topic);
  }
}
