import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, Input } from '@angular/core';
import { IonSpinner } from '@ionic/angular/standalone';

/**
 * Inline loading panel used by data pages while they fetch from the OneLake API.
 * Renders a centered Ionic spinner with a short caption so users get clear
 * "data is being loaded" feedback before any cards render.
 */
@Component({
  selector: 'app-loading-panel',
  standalone: true,
  imports: [CommonModule, IonSpinner],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="loading-panel" role="status" aria-live="polite">
      <ion-spinner name="crescent" />
      <span class="loading-label">{{ label }}</span>
    </div>
  `,
  styles: [
    `
      :host {
        display: block;
        width: 100%;
      }
      .loading-panel {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 0.75rem;
        padding: 2.25rem 1rem;
        border-radius: 18px;
        background: rgba(255, 255, 255, 0.04);
        border: 1px solid rgba(255, 255, 255, 0.08);
        color: var(--ion-color-step-700, #cfd6e0);
        min-height: 180px;
      }
      ion-spinner {
        --color: var(--ion-color-primary, #4d8df7);
        width: 38px;
        height: 38px;
      }
      .loading-label {
        font-size: 0.95rem;
        letter-spacing: 0.02em;
        text-align: center;
      }
    `
  ]
})
export class LoadingPanelComponent {
  @Input() label = 'Loading from OneLake…';
}
