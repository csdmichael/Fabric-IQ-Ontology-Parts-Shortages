import { CommonModule } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  EventEmitter,
  Input,
  OnInit,
  Output
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  IonButton,
  IonInput,
  IonItem,
  IonLabel
} from '@ionic/angular/standalone';

/**
 * Date window emitted by ``app-date-range-picker``. ``dateFrom`` and
 * ``dateTo`` are 8-digit ``YYYYMMDD`` strings (the format every shortages
 * API endpoint expects); ``null`` for either end means "open". When
 * neither bound is set, the picker emits ``null`` to indicate "no
 * filter" so callers can omit the parameter entirely.
 */
export interface DateRangeValue {
  /** Inclusive lower bound, 8-digit ``YYYYMMDD`` or ``null``. */
  dateFrom: string | null;
  /** Inclusive upper bound, 8-digit ``YYYYMMDD`` or ``null``. */
  dateTo: string | null;
}

/**
 * Compact two-input date range picker bound to ``<ion-input type="date">``
 * controls. Reused by the shortage reports to keep multi-million-row
 * queries scoped to a recent window so they stay under the gateway
 * timeout. The component owns the ISO ``YYYY-MM-DD`` form values
 * internally and emits the ``YYYYMMDD`` shape the backend expects, so
 * consumer pages never need to do the conversion themselves.
 */
@Component({
  selector: 'app-date-range-picker',
  standalone: true,
  imports: [CommonModule, FormsModule, IonButton, IonInput, IonItem, IonLabel],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="date-range-picker">
      <ion-item lines="none" class="caption">
        <ion-label>
          {{ label }}
          @if (helper) {
            <p class="ion-text-wrap helper">{{ helper }}</p>
          }
        </ion-label>
      </ion-item>
      <div class="inputs">
        <ion-item lines="full">
          <ion-label position="stacked">From</ion-label>
          <ion-input type="date" [(ngModel)]="fromIso" [disabled]="disabled"></ion-input>
        </ion-item>
        <ion-item lines="full">
          <ion-label position="stacked">To</ion-label>
          <ion-input type="date" [(ngModel)]="toIso" [disabled]="disabled"></ion-input>
        </ion-item>
      </div>
      <div class="actions">
        <ion-button size="small" fill="solid" [disabled]="disabled" (click)="onApply()">Apply</ion-button>
        <ion-button size="small" fill="outline" color="medium" [disabled]="disabled" (click)="onClear()">Clear</ion-button>
      </div>
    </div>
  `,
  styles: [
    `
      :host {
        display: block;
        width: 100%;
      }
      .date-range-picker {
        display: flex;
        flex-direction: column;
        gap: 0.5rem;
        padding: 0.25rem 0;
      }
      .caption {
        --background: transparent;
        --padding-start: 0;
        --inner-padding-end: 0;
      }
      .helper {
        margin: 0.25rem 0 0;
        font-size: 0.75rem;
        opacity: 0.7;
      }
      .inputs {
        display: flex;
        gap: 0.5rem;
        flex-wrap: wrap;
      }
      .inputs ion-item {
        flex: 1 1 10rem;
        min-width: 9rem;
      }
      .actions {
        display: flex;
        gap: 0.5rem;
      }
    `
  ]
})
export class DateRangePickerComponent implements OnInit {
  /** Caption shown above the inputs. */
  @Input() label = 'Date Window';
  /** Optional smaller text under the label (e.g. column name hint). */
  @Input() helper: string | null = null;
  /** Disables both inputs and buttons while the page is loading. */
  @Input() disabled = false;
  /**
   * Default lookback when no ``initialRange`` is provided. ``0`` disables
   * the auto-default so the picker starts empty. Set to e.g. ``30`` to
   * default both inputs to ``[today - 30, today]``.
   */
  @Input() defaultLookbackDays = 30;
  /** Pre-fill values (overrides ``defaultLookbackDays`` when provided). */
  @Input() initialRange: DateRangeValue | null = null;

  /** Emitted on Apply with the current window (or ``null`` when both ends are blank). */
  @Output() readonly rangeApplied = new EventEmitter<DateRangeValue | null>();
  /** Emitted on Clear (always emits ``null``). */
  @Output() readonly rangeCleared = new EventEmitter<void>();

  /** Internal bindings — ISO ``YYYY-MM-DD`` strings from the native picker. */
  protected fromIso = '';
  protected toIso = '';

  ngOnInit(): void {
    if (this.initialRange) {
      this.fromIso = DateRangePickerComponent.toIsoDate(this.initialRange.dateFrom);
      this.toIso = DateRangePickerComponent.toIsoDate(this.initialRange.dateTo);
      return;
    }
    if (this.defaultLookbackDays > 0) {
      const today = new Date();
      const past = new Date(today.getTime() - this.defaultLookbackDays * 24 * 60 * 60 * 1000);
      this.fromIso = DateRangePickerComponent.formatIso(past);
      this.toIso = DateRangePickerComponent.formatIso(today);
    }
  }

  protected onApply(): void {
    const value = this.currentValue();
    this.rangeApplied.emit(value);
  }

  protected onClear(): void {
    this.fromIso = '';
    this.toIso = '';
    this.rangeCleared.emit();
    this.rangeApplied.emit(null);
  }

  /** Read-only snapshot for parent pages that want the initial value
   *  without waiting for the first Apply click. */
  public currentValue(): DateRangeValue | null {
    const dateFrom = DateRangePickerComponent.toYyyymmdd(this.fromIso);
    const dateTo = DateRangePickerComponent.toYyyymmdd(this.toIso);
    if (!dateFrom && !dateTo) {
      return null;
    }
    return { dateFrom, dateTo };
  }

  private static formatIso(d: Date): string {
    const y = d.getUTCFullYear();
    const m = String(d.getUTCMonth() + 1).padStart(2, '0');
    const day = String(d.getUTCDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  /** Convert an 8-digit ``YYYYMMDD`` (or ``null``) back to the ISO form
   *  the native ``<input type="date">`` expects. */
  private static toIsoDate(yyyymmdd: string | null): string {
    if (!yyyymmdd) {
      return '';
    }
    const t = yyyymmdd.trim();
    if (/^\d{8}$/.test(t)) {
      return `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6, 8)}`;
    }
    if (/^\d{4}-\d{2}-\d{2}$/.test(t)) {
      return t;
    }
    return '';
  }

  /** Native date input → 8-digit ``YYYYMMDD`` for the API. */
  private static toYyyymmdd(iso: string): string | null {
    const t = (iso || '').trim();
    if (!t) {
      return null;
    }
    if (/^\d{4}-\d{2}-\d{2}$/.test(t)) {
      return t.replace(/-/g, '');
    }
    if (/^\d{8}$/.test(t)) {
      return t;
    }
    return null;
  }
}
