import { Injectable } from '@angular/core';

export type ShortageSeverity = 'critical' | 'high' | 'medium' | 'low';

export interface PartShortageSignal {
  readonly partNumber: string;
  readonly plant: string;
  readonly supplier: string;
  readonly onHandQty: number;
  readonly demandQty: number;
  readonly leadTimeDays: number;
  readonly qualityRiskScore: number;
  readonly logisticsRiskScore: number;
}

export interface ShortagePrediction {
  readonly partNumber: string;
  readonly shortageProbability: number;
  readonly severity: ShortageSeverity;
  readonly recommendedActions: ReadonlyArray<string>;
  readonly recommendedPaths: ReadonlyArray<string>;
}

export interface SpmFeedback {
  readonly partNumber: string;
  readonly approvedPath: string;
  readonly comments: string;
  readonly approvedBy: string;
  readonly approvedAtUtc: string;
}

@Injectable({
  providedIn: 'root'
})
export class ShortageInsightsService {
  private readonly feedbackKey: string = 'fabric-iq-spm-feedback';

  evaluateSignals(signals: ReadonlyArray<PartShortageSignal>): ReadonlyArray<ShortagePrediction> {
    return signals.map((signal: PartShortageSignal) => {
      const inventoryGapRatio: number = Math.max(
        0,
        (signal.demandQty - signal.onHandQty) / Math.max(signal.demandQty, 1)
      );
      const normalizedLeadTime: number = Math.min(signal.leadTimeDays / 45, 1);
      const qualityRisk: number = Math.min(signal.qualityRiskScore / 100, 1);
      const logisticsRisk: number = Math.min(signal.logisticsRiskScore / 100, 1);

      const probability: number = Number(
        (
          inventoryGapRatio * 0.46 +
          normalizedLeadTime * 0.24 +
          qualityRisk * 0.16 +
          logisticsRisk * 0.14
        ).toFixed(2)
      );

      const severity: ShortageSeverity = this.mapSeverity(probability);

      return {
        partNumber: signal.partNumber,
        shortageProbability: probability,
        severity,
        recommendedActions: this.getActionPlan(severity),
        recommendedPaths: this.getRecoveryPaths(severity)
      };
    });
  }

  storeFeedback(entry: SpmFeedback): void {
    const currentFeedback: ReadonlyArray<SpmFeedback> = this.getFeedback();
    localStorage.setItem(this.feedbackKey, JSON.stringify([entry, ...currentFeedback]));
  }

  getFeedback(): ReadonlyArray<SpmFeedback> {
    const rawData: string | null = localStorage.getItem(this.feedbackKey);
    if (!rawData) {
      return [];
    }

    try {
      return JSON.parse(rawData) as ReadonlyArray<SpmFeedback>;
    } catch {
      return [];
    }
  }

  private mapSeverity(probability: number): ShortageSeverity {
    if (probability >= 0.8) {
      return 'critical';
    }
    if (probability >= 0.65) {
      return 'high';
    }
    if (probability >= 0.45) {
      return 'medium';
    }
    return 'low';
  }

  private getActionPlan(severity: ShortageSeverity): ReadonlyArray<string> {
    switch (severity) {
      case 'critical':
        return [
          'Escalate to Supplier Business Manager within 2 hours.',
          'Trigger emergency purchase order review and premium freight option.',
          'Run daily variance check against forecast and backlog.'
        ];
      case 'high':
        return [
          'Confirm supplier commit date and reserve available stock.',
          'Re-sequence production order priorities for constrained work centers.',
          'Increase shortage monitoring cadence to every shift.'
        ];
      case 'medium':
        return [
          'Validate planned order conversion window and lot sizing.',
          'Monitor open order slippage and quality hold signals.',
          'Evaluate alternate supplier split for the next 14 days.'
        ];
      default:
        return [
          'Keep standard replenishment policy active.',
          'Review trend weekly and verify no hidden pegging changes.',
          'Maintain current safety stock profile.'
        ];
    }
  }

  private getRecoveryPaths(severity: ShortageSeverity): ReadonlyArray<string> {
    switch (severity) {
      case 'critical':
        return [
          'Path A: Expedite from qualified alternate supplier.',
          'Path B: Reallocate inventory across plants and split lots.',
          'Path C: Temporary engineering substitution with waiver approval.'
        ];
      case 'high':
        return [
          'Path A: Advance existing PO and secure logistics slot.',
          'Path B: Pull ahead safety stock from distribution buffer.',
          'Path C: Use controlled demand shaping for non-critical orders.'
        ];
      case 'medium':
        return [
          'Path A: Add supplier check-ins and commit delta tracking.',
          'Path B: Increase planning freeze horizon for affected SKU group.',
          'Path C: Raise part-level alert threshold in daily control tower.'
        ];
      default:
        return [
          'Path A: Continue baseline procurement and planning cadence.',
          'Path B: Keep part in passive watch list for anomaly shifts.'
        ];
    }
  }
}
