import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { AppConfigService } from './app-config.service';
import { PartShortageSignal, SpmFeedback } from './shortage-insights.service';
import { FeedbackCyclePoint, InsightPrediction, PowerBiAsset } from './pipeline-journey.service';

export interface PromptCategory {
  readonly category: string;
  readonly prompts: ReadonlyArray<string>;
}

@Injectable({
  providedIn: 'root'
})
export class IntegrationDataService {
  private readonly http: HttpClient = inject(HttpClient);
  private readonly configService: AppConfigService = inject(AppConfigService);

  async getShortageSignals(): Promise<ReadonlyArray<PartShortageSignal>> {
    const config = this.configService.runtimeConfig;

    if (config.integrations.useApi) {
      try {
        const apiResult = await firstValueFrom(
          this.http.get<ReadonlyArray<PartShortageSignal>>(config.integrations.endpoints.shortageSignals)
        );
        if (apiResult && apiResult.length > 0) {
          return apiResult;
        }
      } catch {
        // Fallback to asset data when API is unavailable.
      }
    }

    const fallbackResult = await firstValueFrom(
      this.http.get<ReadonlyArray<PartShortageSignal>>(config.integrations.fallbackAssets.shortageSignals)
    );
    return fallbackResult ?? [];
  }

  async submitSpmFeedback(feedback: SpmFeedback): Promise<boolean> {
    const config = this.configService.runtimeConfig;

    if (!config.integrations.useApi) {
      return false;
    }

    try {
      await firstValueFrom(
        this.http.post(config.integrations.endpoints.shortageFeedback, feedback)
      );
      return true;
    } catch {
      return false;
    }
  }

  async getDataAgentPrompts(): Promise<ReadonlyArray<PromptCategory>> {
    const config = this.configService.runtimeConfig;

    if (config.integrations.useApi) {
      try {
        const apiResult = await firstValueFrom(
          this.http.get<ReadonlyArray<PromptCategory>>(config.integrations.endpoints.dataAgentPrompts)
        );
        if (apiResult && apiResult.length > 0) {
          return apiResult;
        }
      } catch {
        // Fallback to local prompt catalog when API is unavailable.
      }
    }

    const fallbackResult = await firstValueFrom(
      this.http.get<ReadonlyArray<PromptCategory>>(config.integrations.fallbackAssets.dataAgentPrompts)
    );
    return fallbackResult ?? [];
  }

  async getPredictionsInsights(): Promise<ReadonlyArray<InsightPrediction>> {
    return this.queryLakehouse<InsightPrediction>('predictionsInsights');
  }

  async getFeedbackLearning(partNumber?: string): Promise<ReadonlyArray<FeedbackCyclePoint>> {
    return this.queryLakehouse<FeedbackCyclePoint>('feedbackLearning', partNumber);
  }

  async getPowerBiAssets(partNumber?: string): Promise<ReadonlyArray<PowerBiAsset>> {
    return this.queryLakehouse<PowerBiAsset>('powerBiAssets', partNumber);
  }

  private async queryLakehouse<T>(topic: string, partNumber?: string): Promise<ReadonlyArray<T>> {
    const config = this.configService.runtimeConfig;

    if (!config.integrations.useApi) {
      return [];
    }

    try {
      const params: URLSearchParams = new URLSearchParams({ topic });
      if (partNumber) {
        params.set('partNumber', partNumber);
      }

      const apiResult = await firstValueFrom(
        this.http.get<ReadonlyArray<T>>(`${config.integrations.endpoints.lakehouseQuery}?${params.toString()}`)
      );

      return apiResult ?? [];
    } catch {
      return [];
    }
  }
}
