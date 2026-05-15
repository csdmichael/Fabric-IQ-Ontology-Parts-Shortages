import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { AppConfigService } from './app-config.service';
import { PartShortageSignal, SpmFeedback } from './shortage-insights.service';

export interface PromptCategory {
  readonly category: string;
  readonly prompts: ReadonlyArray<string>;
}

export interface DataflowStep {
  readonly id: string;
  readonly title: string;
  readonly summary: string;
  readonly details: ReadonlyArray<string>;
}

export interface MlProblemSummary {
  readonly title: string;
  readonly objective: string;
  readonly algorithm: string;
  readonly outputs: ReadonlyArray<string>;
}

export interface FeatureImportance {
  readonly feature: string;
  readonly score: number;
}

export interface CoefficientPoint {
  readonly xFeature: string;
  readonly yFeature: string;
  readonly coefficient: number;
}

export interface TrainingMetric {
  readonly model: string;
  readonly metric: string;
  readonly value: number;
  readonly target?: number;
}

export interface AgentStage {
  readonly stage: string;
  readonly tool: string;
  readonly purpose: string;
  readonly latencyMs: number;
}

export interface FeedbackCyclePoint {
  readonly week: string;
  readonly precision: number;
  readonly recall: number;
  readonly approvedRate: number;
}

export interface InsightPrediction {
  readonly partNumber: string;
  readonly risk: number;
  readonly forecastRate: number;
  readonly recommendation: string;
  readonly impactDays: number;
}

export interface PowerBiAsset {
  readonly title: string;
  readonly description: string;
  readonly embedUrl: string;
}

export interface IngestionVolumePoint {
  readonly label: string;
  readonly value: number;
}

export interface IngestionQualityPoint {
  readonly source: string;
  readonly sla: number;
}

@Injectable({
  providedIn: 'root'
})
export class IntegrationDataService {
  private readonly http: HttpClient = inject(HttpClient);
  private readonly configService: AppConfigService = inject(AppConfigService);

  async getShortageSignals(): Promise<ReadonlyArray<PartShortageSignal>> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return [];
    }

    try {
      const apiResult = await firstValueFrom(
        this.http.get<ReadonlyArray<PartShortageSignal>>(config.integrations.endpoints.shortageSignals)
      );
      return apiResult ?? [];
    } catch {
      return [];
    }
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

    if (!config.integrations.useApi) {
      return [];
    }

    try {
      const apiResult = await firstValueFrom(
        this.http.get<ReadonlyArray<PromptCategory>>(config.integrations.endpoints.dataAgentPrompts)
      );
      return apiResult ?? [];
    } catch {
      return [];
    }
  }

  async getDataflowSteps(): Promise<ReadonlyArray<DataflowStep>> {
    return this.queryLakehouseTopic<DataflowStep>('dataflowSteps');
  }

  async getMlProblems(): Promise<ReadonlyArray<MlProblemSummary>> {
    return this.queryLakehouseTopic<MlProblemSummary>('mlProblems');
  }

  async getIngestionVolume(): Promise<ReadonlyArray<IngestionVolumePoint>> {
    return this.queryLakehouseTopic<IngestionVolumePoint>('ingestionVolume');
  }

  async getIngestionQuality(): Promise<ReadonlyArray<IngestionQualityPoint>> {
    return this.queryLakehouseTopic<IngestionQualityPoint>('ingestionQuality');
  }

  async getFeatureImportance(): Promise<ReadonlyArray<FeatureImportance>> {
    return this.queryLakehouseTopic<FeatureImportance>('featureImportance');
  }

  async getCoefficientMatrix(): Promise<ReadonlyArray<CoefficientPoint>> {
    return this.queryLakehouseTopic<CoefficientPoint>('coefficientMatrix');
  }

  async getTrainingMetrics(): Promise<ReadonlyArray<TrainingMetric>> {
    return this.queryLakehouseTopic<TrainingMetric>('trainingMetrics');
  }

  async getAgentStages(): Promise<ReadonlyArray<AgentStage>> {
    return this.queryLakehouseTopic<AgentStage>('agentStages');
  }

  async getRecentFeedback(partNumber?: string): Promise<ReadonlyArray<SpmFeedback>> {
    return this.queryLakehouseTopic<SpmFeedback>('recentFeedback', partNumber);
  }

  async getPredictionsInsights(): Promise<ReadonlyArray<InsightPrediction>> {
    return this.queryLakehouseTopic<InsightPrediction>('predictionsInsights');
  }

  async getFeedbackLearning(partNumber?: string): Promise<ReadonlyArray<FeedbackCyclePoint>> {
    return this.queryLakehouseTopic<FeedbackCyclePoint>('feedbackLearning', partNumber);
  }

  async getPowerBiAssets(partNumber?: string): Promise<ReadonlyArray<PowerBiAsset>> {
    return this.queryLakehouseTopic<PowerBiAsset>('powerBiAssets', partNumber);
  }

  private resolveTopic(topicKey: string): string {
    const config = this.configService.runtimeConfig;
    return config.integrations.topics?.[topicKey as keyof NonNullable<typeof config.integrations.topics>] ?? topicKey;
  }

  private async queryLakehouseTopic<T>(topicKey: string, partNumber?: string): Promise<ReadonlyArray<T>> {
    const topic = this.resolveTopic(topicKey);
    return this.queryLakehouseByTopic<T>(topic, partNumber);
  }

  private async queryLakehouseByTopic<T>(topic: string, partNumber?: string): Promise<ReadonlyArray<T>> {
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
