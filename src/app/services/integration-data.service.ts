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

export interface ChatAssistantResponse {
  readonly response: string;
  readonly sessionId?: string;
  readonly traceId?: string;
  readonly timestamp?: string;
}

export interface ChatAssistantExecution {
  readonly prompt: string;
  readonly response: string;
  readonly sessionId?: string;
  readonly traceId?: string;
  readonly timestamp: string;
  readonly source: 'api' | 'fallback';
}

export interface OneLakeTableSummary {
  readonly tableName: string;
  readonly fileName: string;
  readonly description: string;
  readonly rowCount: number;
  readonly columns: ReadonlyArray<string>;
  readonly updatedAtUtc: string;
}

export interface OneLakeTableRowsResponse {
  readonly tableName: string;
  readonly page: number;
  readonly pageSize: number;
  readonly totalRows: number;
  readonly totalPages: number;
  readonly columns: ReadonlyArray<string>;
  readonly rows: ReadonlyArray<Record<string, string>>;
}

export interface OneLakeTableImportResponse {
  readonly status: string;
  readonly tableName: string;
  readonly mode: 'replace' | 'append';
  readonly rowsInUpload: number;
  readonly rowsInserted: number;
  readonly rowsIgnored: number;
  readonly finalRowCount: number;
}

export interface OntologyTripleRow {
  readonly tripleId: string;
  readonly subject: string;
  readonly predicate: string;
  readonly object: string;
  readonly objectType: string;
  readonly ontologyName: string;
}

export interface OntologyBrowseResponse {
  readonly page: number;
  readonly pageSize: number;
  readonly totalRows: number;
  readonly totalPages: number;
  readonly rows: ReadonlyArray<OntologyTripleRow>;
}

export interface OntologySearchResponse {
  readonly query: string;
  readonly totalMatches: number;
  readonly uniqueSubjects: number;
  readonly uniquePredicates: number;
  readonly uniqueObjects: number;
  readonly rows: ReadonlyArray<OntologyTripleRow>;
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

    if (config.integrations.useApi) {
      try {
        const apiResult = await firstValueFrom(
          this.http.get<ReadonlyArray<PromptCategory>>(config.integrations.endpoints.dataAgentPrompts)
        );
        if (apiResult?.length) {
          return apiResult;
        }
      } catch {
        // Fallback to local prompt catalog below.
      }
    }

    const fallbackPath = config.integrations.fallbackAssets?.dataAgentPrompts;
    if (!fallbackPath) {
      return [];
    }

    try {
      const fallbackResult = await firstValueFrom(
        this.http.get<ReadonlyArray<PromptCategory>>(fallbackPath)
      );
      return fallbackResult ?? [];
    } catch {
      return [];
    }
  }

  async executeChatAssistantPrompt(prompt: string, sessionId?: string): Promise<ChatAssistantExecution> {
    const config = this.configService.runtimeConfig;
    const timestamp = new Date().toISOString();

    if (!config.integrations.useApi) {
      return {
        prompt,
        response: 'API mode is disabled. Enable integrations.useApi and configure integrations.endpoints.chatAssistant.',
        timestamp,
        source: 'fallback'
      };
    }

    try {
      const apiResult = await firstValueFrom(
        this.http.post<ChatAssistantResponse>(config.integrations.endpoints.chatAssistant, {
          prompt,
          sessionId,
          provider: 'foundry',
          modelDeployment: config.aiAgent.modelDeployment,
          projectEndpoint: config.aiAgent.foundryProjectEndpoint,
          authMode: config.aiAgent.authMode
        })
      );

      return {
        prompt,
        response: apiResult?.response ?? 'No response returned by assistant endpoint.',
        sessionId: apiResult?.sessionId ?? sessionId,
        traceId: apiResult?.traceId,
        timestamp: apiResult?.timestamp ?? timestamp,
        source: 'api'
      };
    } catch {
      return {
        prompt,
        response: 'Chat assistant endpoint is unavailable. Verify API route, managed identity, and Foundry private endpoint connectivity.',
        sessionId,
        timestamp,
        source: 'fallback'
      };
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

  async getOneLakeTables(): Promise<ReadonlyArray<OneLakeTableSummary>> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return [];
    }

    try {
      const value = await firstValueFrom(
        this.http.get<ReadonlyArray<OneLakeTableSummary>>(`${config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', '/onelake/tables')}`)
      );
      return value ?? [];
    } catch {
      return [];
    }
  }

  async getOneLakeTableRows(tableName: string, page: number, pageSize: number): Promise<OneLakeTableRowsResponse | null> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return null;
    }

    const params: URLSearchParams = new URLSearchParams({
      page: String(page),
      pageSize: String(pageSize)
    });

    try {
      const value = await firstValueFrom(
        this.http.get<OneLakeTableRowsResponse>(
          `${config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', `/onelake/tables/${encodeURIComponent(tableName)}/rows`)}?${params.toString()}`
        )
      );
      return value ?? null;
    } catch {
      return null;
    }
  }

  getOneLakeTableDownloadUrl(tableName: string): string {
    const config = this.configService.runtimeConfig;
    return config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', `/onelake/tables/${encodeURIComponent(tableName)}/download`);
  }

  async importOneLakeTableCsv(tableName: string, file: File, mode: 'replace' | 'append'): Promise<OneLakeTableImportResponse | null> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return null;
    }

    const formData = new FormData();
    formData.append('file', file, file.name);
    formData.append('mode', mode);

    try {
      const value = await firstValueFrom(
        this.http.post<OneLakeTableImportResponse>(
          config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', `/onelake/tables/${encodeURIComponent(tableName)}/import`),
          formData
        )
      );
      return value ?? null;
    } catch {
      return null;
    }
  }

  async browseOntologyTriples(
    page: number,
    pageSize: number,
    predicate?: string,
    subjectContains?: string
  ): Promise<OntologyBrowseResponse | null> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return null;
    }

    const params: URLSearchParams = new URLSearchParams({
      page: String(page),
      pageSize: String(pageSize)
    });
    if (predicate?.trim()) {
      params.set('predicate', predicate.trim());
    }
    if (subjectContains?.trim()) {
      params.set('subjectContains', subjectContains.trim());
    }

    try {
      const value = await firstValueFrom(
        this.http.get<OntologyBrowseResponse>(
          `${config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', '/ontology/browse')}?${params.toString()}`
        )
      );
      return value ?? null;
    } catch {
      return null;
    }
  }

  async searchOntologyTriples(query: string, limit = 100): Promise<OntologySearchResponse | null> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi || !query.trim()) {
      return null;
    }

    const params: URLSearchParams = new URLSearchParams({
      q: query.trim(),
      limit: String(limit)
    });

    try {
      const value = await firstValueFrom(
        this.http.get<OntologySearchResponse>(
          `${config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', '/ontology/search')}?${params.toString()}`
        )
      );
      return value ?? null;
    } catch {
      return null;
    }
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

      if (apiResult && apiResult.length > 0) {
        return apiResult;
      }
      return this.getFallbackTopicData<T>(topic);
    } catch {
      return this.getFallbackTopicData<T>(topic);
    }
  }

  private getFallbackTopicData<T>(topic: string): ReadonlyArray<T> {
    if (topic === 'predictionsInsights') {
      const fallback: ReadonlyArray<InsightPrediction> = [
        { partNumber: 'MAT-AXL-4421', risk: 0.82, forecastRate: 0.74, recommendation: 'Path A', impactDays: 9 },
        { partNumber: 'MAT-VLV-1098', risk: 0.78, forecastRate: 0.71, recommendation: 'Path B', impactDays: 11 },
        { partNumber: 'MAT-PMP-6015', risk: 0.93, forecastRate: 0.88, recommendation: 'Path A', impactDays: 7 },
        { partNumber: 'MAT-CBL-7702', risk: 0.46, forecastRate: 0.39, recommendation: 'Path D', impactDays: 17 }
      ];
      return fallback as ReadonlyArray<T>;
    }

    if (topic === 'powerBiAssets') {
      const fallback: ReadonlyArray<PowerBiAsset> = [
        {
          title: 'Shortages Executive Report',
          description: 'Executive shortage trend, severity split, and recovery-path visualization.',
          embedUrl: 'https://app.powerbi.com/'
        },
        {
          title: 'SPM Feedback and Resolution Dashboard',
          description: 'Feedback closure, approval velocity, and path-outcome quality metrics.',
          embedUrl: 'https://app.powerbi.com/'
        },
        {
          title: 'Ontology Explorer Demo',
          description: 'Ontology relationships and shortage context graph over materialized ontology triples.',
          embedUrl: 'https://app.powerbi.com/'
        }
      ];
      return fallback as ReadonlyArray<T>;
    }

    if (topic === 'feedbackLearning') {
      const fallback: ReadonlyArray<FeedbackCyclePoint> = [
        { week: 'W-3', precision: 0.88, recall: 0.81, approvedRate: 0.74 },
        { week: 'W-2', precision: 0.9, recall: 0.83, approvedRate: 0.76 },
        { week: 'W-1', precision: 0.92, recall: 0.84, approvedRate: 0.79 }
      ];
      return fallback as ReadonlyArray<T>;
    }

    return [];
  }
}
