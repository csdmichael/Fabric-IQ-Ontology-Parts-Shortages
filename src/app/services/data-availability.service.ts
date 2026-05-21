import { Injectable, signal } from '@angular/core';

export type DataAvailabilityKind = 'unavailable' | 'cleared';

export interface DataAvailabilityEvent {
  readonly kind: DataAvailabilityKind;
  /** Topic / dataset that failed to load (lakehouse topic name, endpoint key, etc.). */
  readonly topic: string;
  /** Backend error code if known, e.g. ONELAKE_UNAVAILABLE / ONELAKE_TOPIC_UNAVAILABLE. */
  readonly code?: string;
  /** Human-readable description suitable to render in the banner. */
  readonly message?: string;
  /** HTTP status returned by the API (when applicable). */
  readonly status?: number;
}

interface ActiveIncident {
  readonly topic: string;
  readonly code?: string;
  readonly message?: string;
  readonly status?: number;
  readonly retry?: () => void;
  readonly firstSeen: number;
}

/**
 * Tracks data-availability incidents (typically OneLake / API 5xx failures) so
 * pages can render real empty/error states instead of silently falling back to
 * mock data. A single shared banner component subscribes to the active map
 * and lets the user retry the underlying call.
 */
@Injectable({ providedIn: 'root' })
export class DataAvailabilityService {
  private readonly _incidents = signal<ReadonlyArray<ActiveIncident>>([]);
  readonly incidents = this._incidents.asReadonly();

  /**
   * Report a fetch failure. `retry` is optional and, when provided, will be
   * invoked when the user clicks the banner's Retry button.
   */
  report(event: Omit<DataAvailabilityEvent, 'kind'>, retry?: () => void): void {
    const next: ActiveIncident = {
      topic: event.topic,
      code: event.code,
      message: event.message,
      status: event.status,
      retry,
      firstSeen: Date.now()
    };
    const existing = this._incidents();
    const filtered = existing.filter((i) => i.topic !== event.topic);
    this._incidents.set([...filtered, next]);
  }

  clear(topic: string): void {
    const next = this._incidents().filter((i) => i.topic !== topic);
    if (next.length !== this._incidents().length) {
      this._incidents.set(next);
    }
  }

  clearAll(): void {
    if (this._incidents().length > 0) {
      this._incidents.set([]);
    }
  }
}
