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

export interface SelectedFeature {
  readonly name: string;
  readonly dataType: string;
  readonly source: string;
  readonly transformation: string;
  readonly importance: number;
  readonly retained: boolean;
  readonly model: string;
}

export interface TrainingMetric {
  readonly model: string;
  readonly metric: string;
  readonly value: number;
  readonly target?: number;
}

export interface MetricScore {
  readonly name: string;
  readonly value: number;
  readonly target: number;
  readonly lowerIsBetter: boolean;
}

export interface ScatterPoint {
  readonly x: number;
  readonly y: number;
}

export interface HistogramBin {
  readonly bin: string;
  readonly count: number;
}

export interface ConfusionMatrix {
  readonly labels: ReadonlyArray<string>;
  readonly matrix: ReadonlyArray<ReadonlyArray<number>>;
}

export interface RocPoint {
  readonly fpr: number;
  readonly tpr: number;
}

export interface TopKPoint {
  readonly k: number;
  readonly value: number;
}

export interface RecommenderPathShare {
  readonly path: string;
  readonly share: number;
  readonly approvedShare: number;
}

export interface MlProblemPerformance {
  readonly problem: 'forecasting' | 'risk_classification' | 'recommender' | string;
  readonly title: string;
  readonly taskType: 'regression' | 'classification' | 'ranking' | string;
  readonly primaryMetric: MetricScore;
  readonly secondaryMetrics: ReadonlyArray<MetricScore>;
  readonly actualVsPredicted?: ReadonlyArray<ScatterPoint>;
  readonly residualHistogram?: ReadonlyArray<HistogramBin>;
  readonly confusionMatrix?: ConfusionMatrix;
  readonly rocCurve?: ReadonlyArray<RocPoint>;
  readonly topKAccuracy?: ReadonlyArray<TopKPoint>;
  readonly pathDistribution?: ReadonlyArray<RecommenderPathShare>;
}

export interface MlProblemEfficiency {
  readonly problem: string;
  readonly title: string;
  readonly trainingTimeSec: number;
  readonly inferenceLatencyMsP50: number;
  readonly inferenceLatencyMsP95: number;
  readonly throughputPredPerSec: number;
  readonly modelSizeMb: number;
  readonly lastTrainedUtc: string;
  readonly samplesTrain: number;
  readonly samplesValidation: number;
}

export interface AgentStage {
  readonly stage: string;
  readonly tool: string;
  readonly purpose: string;
  readonly latencyMs: number;
}

export type KpiPolarity = 'good' | 'bad' | 'neutral';
export type KpiTrend = 'up' | 'down' | 'flat';
export type KpiFormat = 'integer' | 'decimal' | 'percent' | 'currency';

export interface ShortageKpi {
  readonly id: string;
  readonly label: string;
  readonly value: number;
  readonly unit: string;
  readonly delta: number;
  readonly deltaUnit: string;
  readonly trend: KpiTrend;
  readonly polarity: KpiPolarity;
  readonly target?: number;
  readonly format: KpiFormat;
}

export interface ShortageSeverityCount {
  readonly severity: string;
  readonly count: number;
  readonly color: string;
  readonly slaHours: number;
}

export interface ShortageByPlant {
  readonly plant: string;
  readonly open: number;
  readonly atRisk: number;
  readonly resolved7d: number;
}

export interface ShortageTrendPoint {
  readonly period: string;
  readonly openShortages: number;
  readonly atRisk: number;
  readonly resolved: number;
  readonly forecast: number;
}

export interface TopAtRiskPart {
  readonly partNumber: string;
  readonly description: string;
  readonly plant: string;
  readonly supplier: string;
  readonly risk: number;
  readonly forecastRate: number;
  readonly leadTimeDays: number;
  readonly onHandDays: number;
  readonly recommendedPath: string;
  readonly impactUsd: number;
}

export type SupplierRiskBand = 'healthy' | 'watch' | 'critical' | string;

export interface SupplierHealthRow {
  readonly supplier: string;
  readonly otd: number;
  readonly qualityScore: number;
  readonly openShortages: number;
  readonly leadTimeDays: number;
  readonly riskBand: SupplierRiskBand;
}

export interface ActionMixQueueRow {
  readonly path: string;
  readonly queued: number;
  readonly approved7d: number;
  readonly rejected7d: number;
  readonly successRate: number;
  readonly avgCycleHours: number;
}

export type PipelineStageStatus = 'healthy' | 'degraded' | 'failed' | string;

export interface PipelineHealthRow {
  readonly stage: string;
  readonly slaPct: number;
  readonly lastRunUtc: string;
  readonly status: PipelineStageStatus;
  readonly latencyMin: number;
  readonly freshnessMin: number;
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

export interface PowerBiVisualContract {
  readonly title: string;
  readonly chartType: string;
  readonly topic: string;
  readonly x?: string;
  readonly y?: string;
  readonly series?: ReadonlyArray<string>;
}

export interface PowerBiAsset {
  readonly title: string;
  readonly description: string;
  readonly embedUrl: string;
  readonly kind?: 'report' | 'dashboard' | 'demo';
  readonly category?: 'shortages-executive' | 'feedback-spm' | 'ontology' | string;
  readonly primaryTopic?: string | null;
  readonly visualContracts?: ReadonlyArray<PowerBiVisualContract>;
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

const FALLBACK_ONELAKE_ROWS: Readonly<Record<string, ReadonlyArray<Record<string, string>>>> = {
  'ecc.zspm_shortages': [
    { partNumber: 'MAT-AXL-4421', plant: 'P100', supplier: 'SUP-17', riskScore: '0.82', openDays: '12', severity: 'high' },
    { partNumber: 'MAT-VLV-1098', plant: 'P200', supplier: 'SUP-08', riskScore: '0.78', openDays: '9', severity: 'medium' },
    { partNumber: 'MAT-PMP-6015', plant: 'P100', supplier: 'SUP-22', riskScore: '0.93', openDays: '15', severity: 'critical' }
  ],
  'mdm.material': [
    { materialId: 'MAT-AXL-4421', description: 'Axle Bearing Assembly', baseUom: 'EA', lifecycle: 'Active', ontologyClass: 'Part' },
    { materialId: 'MAT-VLV-1098', description: 'Hydraulic Valve', baseUom: 'EA', lifecycle: 'Active', ontologyClass: 'Part' },
    { materialId: 'MAT-PMP-6015', description: 'Pressure Pump', baseUom: 'EA', lifecycle: 'Active', ontologyClass: 'Part' }
  ],
  'ontology_triples': [
    {
      tripleId: 'triple-1001',
      subject: 'material:MAT-AXL-4421',
      predicate: 'rdf:type',
      object: 'ontology:CriticalPart',
      objectType: 'iri',
      ontologyName: 'fabric_iq_ontology'
    },
    {
      tripleId: 'triple-1002',
      subject: 'supplier:SUP-17',
      predicate: 'ontology:providesPart',
      object: 'material:MAT-AXL-4421',
      objectType: 'iri',
      ontologyName: 'fabric_iq_ontology'
    },
    {
      tripleId: 'triple-1003',
      subject: 'plant:P100',
      predicate: 'ontology:atRiskPart',
      object: 'material:MAT-PMP-6015',
      objectType: 'iri',
      ontologyName: 'fabric_iq_ontology'
    }
  ]
};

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

  async getSelectedFeatures(): Promise<ReadonlyArray<SelectedFeature>> {
    return this.queryLakehouseTopic<SelectedFeature>('selectedFeatures');
  }

  async getTrainingMetrics(): Promise<ReadonlyArray<TrainingMetric>> {
    return this.queryLakehouseTopic<TrainingMetric>('trainingMetrics');
  }

  async getMlPerformance(): Promise<ReadonlyArray<MlProblemPerformance>> {
    return this.queryLakehouseTopic<MlProblemPerformance>('mlPerformance');
  }

  async getMlEfficiency(): Promise<ReadonlyArray<MlProblemEfficiency>> {
    return this.queryLakehouseTopic<MlProblemEfficiency>('mlEfficiency');
  }

  async getShortageKpis(): Promise<ReadonlyArray<ShortageKpi>> {
    return this.queryLakehouseTopic<ShortageKpi>('shortageKpi');
  }

  async getShortageSeverity(): Promise<ReadonlyArray<ShortageSeverityCount>> {
    return this.queryLakehouseTopic<ShortageSeverityCount>('shortageSeverity');
  }

  async getShortagesByPlant(): Promise<ReadonlyArray<ShortageByPlant>> {
    return this.queryLakehouseTopic<ShortageByPlant>('shortagesByPlant');
  }

  async getShortageTrend(): Promise<ReadonlyArray<ShortageTrendPoint>> {
    return this.queryLakehouseTopic<ShortageTrendPoint>('shortageTrend');
  }

  async getTopAtRiskParts(): Promise<ReadonlyArray<TopAtRiskPart>> {
    return this.queryLakehouseTopic<TopAtRiskPart>('topAtRiskParts');
  }

  async getSupplierHealth(): Promise<ReadonlyArray<SupplierHealthRow>> {
    return this.queryLakehouseTopic<SupplierHealthRow>('supplierHealth');
  }

  async getActionMixQueue(): Promise<ReadonlyArray<ActionMixQueueRow>> {
    return this.queryLakehouseTopic<ActionMixQueueRow>('actionMixQueue');
  }

  async getPipelineHealth(): Promise<ReadonlyArray<PipelineHealthRow>> {
    return this.queryLakehouseTopic<PipelineHealthRow>('pipelineHealth');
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
      return this.getFallbackOneLakeTables();
    }

    try {
      const value = await firstValueFrom(
        this.http.get<ReadonlyArray<OneLakeTableSummary>>(`${config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', '/onelake/tables')}`)
      );
      if (value && value.length > 0) {
        return value;
      }
      return this.getFallbackOneLakeTables();
    } catch {
      return this.getFallbackOneLakeTables();
    }
  }

  async getOneLakeTableRows(tableName: string, page: number, pageSize: number): Promise<OneLakeTableRowsResponse | null> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return this.getFallbackOneLakeTableRows(tableName, page, pageSize);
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
      if (value?.rows?.length) {
        return value;
      }
      return this.getFallbackOneLakeTableRows(tableName, page, pageSize);
    } catch {
      return this.getFallbackOneLakeTableRows(tableName, page, pageSize);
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
      return this.getFallbackOntologyBrowse(page, pageSize, predicate, subjectContains);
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
      if (value?.rows?.length) {
        return value;
      }
      return this.getFallbackOntologyBrowse(page, pageSize, predicate, subjectContains);
    } catch {
      return this.getFallbackOntologyBrowse(page, pageSize, predicate, subjectContains);
    }
  }

  async searchOntologyTriples(query: string, limit = 100): Promise<OntologySearchResponse | null> {
    const config = this.configService.runtimeConfig;
    if (!query.trim()) {
      return null;
    }
    if (!config.integrations.useApi) {
      return this.getFallbackOntologySearch(query, limit);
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
      if (value?.rows?.length) {
        return value;
      }
      return this.getFallbackOntologySearch(query, limit);
    } catch {
      return this.getFallbackOntologySearch(query, limit);
    }
  }

  private getFallbackOneLakeTables(): ReadonlyArray<OneLakeTableSummary> {
    const updatedAtUtc = new Date().toISOString();
    return Object.entries(FALLBACK_ONELAKE_ROWS).map(([tableName, rows]) => ({
      tableName,
      fileName: `${tableName}.csv`,
      description: 'Fallback dataset shown because OneLake API metadata is currently unavailable.',
      rowCount: rows.length,
      columns: Object.keys(rows[0] ?? {}),
      updatedAtUtc
    }));
  }

  private getFallbackOneLakeTableRows(tableName: string, page: number, pageSize: number): OneLakeTableRowsResponse | null {
    const key = tableName.trim().toLowerCase();
    const rows = FALLBACK_ONELAKE_ROWS[key];
    if (!rows) {
      return null;
    }
    const safePageSize = Math.max(1, pageSize);
    const totalRows = rows.length;
    const totalPages = Math.max(1, Math.ceil(totalRows / safePageSize));
    const safePage = Math.min(Math.max(1, page), totalPages);
    const start = (safePage - 1) * safePageSize;
    const pagedRows = rows.slice(start, start + safePageSize);
    return {
      tableName: key,
      page: safePage,
      pageSize: safePageSize,
      totalRows,
      totalPages,
      columns: Object.keys(rows[0] ?? {}),
      rows: pagedRows
    };
  }

  private getFallbackOntologyRows(): ReadonlyArray<OntologyTripleRow> {
    return (FALLBACK_ONELAKE_ROWS['ontology_triples'] ?? []).map((row) => ({
      tripleId: String(row['tripleId'] ?? ''),
      subject: String(row['subject'] ?? ''),
      predicate: String(row['predicate'] ?? ''),
      object: String(row['object'] ?? ''),
      objectType: String(row['objectType'] ?? ''),
      ontologyName: String(row['ontologyName'] ?? '')
    }));
  }

  private getFallbackOntologyBrowse(
    page: number,
    pageSize: number,
    predicate?: string,
    subjectContains?: string
  ): OntologyBrowseResponse {
    const predicateValue = predicate?.trim().toLowerCase();
    const subjectValue = subjectContains?.trim().toLowerCase();
    let filtered = this.getFallbackOntologyRows();
    if (predicateValue) {
      filtered = filtered.filter((row) => row.predicate.toLowerCase() === predicateValue);
    }
    if (subjectValue) {
      filtered = filtered.filter((row) => row.subject.toLowerCase().includes(subjectValue));
    }
    const safePageSize = Math.max(1, pageSize);
    const totalRows = filtered.length;
    const totalPages = Math.max(1, Math.ceil(totalRows / safePageSize));
    const safePage = Math.min(Math.max(1, page), totalPages);
    const start = (safePage - 1) * safePageSize;
    return {
      page: safePage,
      pageSize: safePageSize,
      totalRows,
      totalPages,
      rows: filtered.slice(start, start + safePageSize)
    };
  }

  private getFallbackOntologySearch(query: string, limit: number): OntologySearchResponse {
    const q = query.trim().toLowerCase();
    const safeLimit = Math.max(1, limit);
    const matches = this.getFallbackOntologyRows().filter(
      (row) =>
        row.subject.toLowerCase().includes(q) ||
        row.predicate.toLowerCase().includes(q) ||
        row.object.toLowerCase().includes(q)
    );
    const rows = matches.slice(0, safeLimit);
    return {
      query: query.trim(),
      totalMatches: matches.length,
      uniqueSubjects: new Set(matches.map((row) => row.subject)).size,
      uniquePredicates: new Set(matches.map((row) => row.predicate)).size,
      uniqueObjects: new Set(matches.map((row) => row.object)).size,
      rows
    };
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
          title: 'Report: Shortages Executive Report',
          description: 'Executive-level Fabric report covering shortage rate, severity split, and recovery path performance for at-risk parts.',
          embedUrl: 'https://app.powerbi.com/',
          kind: 'report',
          category: 'shortages-executive',
          primaryTopic: 'predictionsInsights',
          visualContracts: []
        },
        {
          title: 'Report: SPM Feedback and Resolution Report',
          description: 'Operational Fabric report on supplier performance manager feedback, approval velocity, and resolution path quality.',
          embedUrl: 'https://app.powerbi.com/',
          kind: 'report',
          category: 'feedback-spm',
          primaryTopic: 'feedbackLearning',
          visualContracts: []
        },
        {
          title: 'Dashboard: Shortages Executive Dashboard',
          description: 'Pinned executive dashboard with KPIs, plant exposure, and risk-by-part visuals over the part shortages semantic model.',
          embedUrl: 'https://app.powerbi.com/',
          kind: 'dashboard',
          category: 'shortages-executive',
          primaryTopic: 'predictionsInsights',
          visualContracts: []
        },
        {
          title: 'Dashboard: SPM Feedback and Resolution Dashboard',
          description: 'Operational dashboard tracking SPM approvals, resolution outcomes, and feedback loop precision/recall trend.',
          embedUrl: 'https://app.powerbi.com/',
          kind: 'dashboard',
          category: 'feedback-spm',
          primaryTopic: 'feedbackLearning',
          visualContracts: []
        },
        {
          title: 'Report: Ontology Explorer Demo',
          description: 'Demo-focused ontology relationship report over materialized ontology_triples data in the Fabric Lakehouse.',
          embedUrl: 'https://app.powerbi.com/',
          kind: 'report',
          category: 'ontology',
          primaryTopic: 'ontologyTriples',
          visualContracts: []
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
