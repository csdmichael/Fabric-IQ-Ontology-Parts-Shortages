import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { AppConfigService } from './app-config.service';
import { DataAvailabilityService } from './data-availability.service';
import { PartShortageSignal, SpmFeedback } from './shortage-insights.service';

export interface PromptCategory {
  readonly category: string;
  readonly prompts: ReadonlyArray<string>;
}

export type AgentChatSuggestionKey =
  | 'fabric-data-agent'
  | 'recommendation-copilot'
  | 'foundry-orchestrator';

export interface AgentChatSuggestionCatalog {
  readonly chatSuggestions: Readonly<Record<AgentChatSuggestionKey, ReadonlyArray<string>>>;
  readonly packagingSamples: Readonly<Record<AgentChatSuggestionKey, ReadonlyArray<string>>>;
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
  readonly task?: string;
  readonly modelVersionId?: string;
  readonly rank?: number;
}

export interface CoefficientPoint {
  readonly xFeature: string;
  readonly yFeature: string;
  readonly coefficient: number;
  readonly task?: string;
  readonly modelVersionId?: string;
}

export interface SelectedFeature {
  readonly name: string;
  readonly dataType: string;
  readonly source: string;
  readonly transformation: string;
  readonly importance: number;
  readonly retained: boolean;
  readonly model: string;
  readonly task?: string;
  readonly modelVersionId?: string;
  readonly reason?: string;
}

export interface TrainingMetric {
  readonly model: string;
  readonly metric: string;
  readonly value: number;
  readonly target?: number;
  readonly task?: string;
  readonly modelVersionId?: string;
  readonly split?: string;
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
  readonly task?: string;
  readonly modelVersionId?: string;
  readonly sampleSize?: number;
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
  readonly task?: string;
  readonly modelVersionId?: string;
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

export interface ShortageBySeverityRow {
  readonly shortageId: string;
  readonly partNumber: string;
  readonly description: string;
  readonly plant: string;
  readonly supplier: string;
  readonly supplierCode: string;
  readonly severity: string; // Critical | High | Medium | Low
  readonly severityBand: string; // BRICKRED | RED | ORANGE | YELLOW | GREEN
  readonly severityColor: string;
  readonly severityWeight: number;
  readonly slaHours: number;
  readonly shortageQty: number;
  readonly supplyQty: number;
  readonly demandQty: number;
  readonly gapQty: number;
  readonly leadTimeDays: number;
  readonly needDateIso: string;
  readonly daysUntilNeeded: number;
  readonly isOpen: boolean;
  readonly doneCode: string;
  readonly riskScore: number;
  readonly recommendedPath: string;
  readonly recommendationExplanation: string;
  readonly recommendationSource: 'ml' | 'heuristic' | string;
  readonly expectedImpactUsd: number;
}

export type SupplierRiskBand = 'healthy' | 'watch' | 'critical' | string;

export interface SupplierHealthRow {
  readonly supplier: string;
  /** Sample SAP supplier number (`lifnr`) from `dbo.zspm_shortages`. One
   * trade name often rolls up multiple plant-level codes — use
   * `supplierCodesCount` for the total. Optional for backwards
   * compatibility with older API builds. */
  readonly supplierCode?: string;
  /** Number of distinct `lifnr` codes mapped to this supplier name. */
  readonly supplierCodesCount?: number;
  /** Number of matched PO lines underlying the OTD percentage. Useful for
   * judging confidence — a 100% OTD over 2 lines is weaker evidence than
   * the same number over 20 lines. */
  readonly otdSampleSize?: number;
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
  readonly category?: 'shortages-executive' | 'shortages-criticality' | 'feedback-spm' | 'ontology' | string;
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
  readonly citations?: ReadonlyArray<ChatAssistantCitation> | null;
}

export interface ChatAssistantCitation {
  readonly tool: string;
  readonly table: string;
  readonly tables?: ReadonlyArray<string>;
  readonly sql?: string;
  readonly rowCount?: number | null;
  readonly columns?: ReadonlyArray<string>;
  readonly sampleRow?: Readonly<Record<string, unknown>> | null;
  readonly preview?: string;
}

export interface ChatAssistantExecution {
  readonly prompt: string;
  readonly response: string;
  readonly sessionId?: string;
  readonly traceId?: string;
  readonly timestamp: string;
  readonly source: 'api' | 'fallback';
  /** Per-tool-call trace captured by the Foundry agent. Each entry includes
   * the OneLake SQL the Fabric Data Agent executed, the row count, and a
   * preview of the sample row that grounded the answer. */
  readonly citations?: ReadonlyArray<ChatAssistantCitation>;
}

export type OneLakeTableCategory = 'input' | 'output' | 'config' | 'system';

export interface OneLakeTableSummary {
  readonly tableName: string;
  readonly fileName: string;
  readonly description: string;
  readonly rowCount: number;
  readonly columns: ReadonlyArray<string>;
  readonly updatedAtUtc: string;
  readonly tableCategory: OneLakeTableCategory;
  readonly sourceDomain?: string;
  readonly dataSource?: string;
}

export interface OneLakeTableRowsResponse {
  readonly tableName: string;
  readonly page: number;
  readonly pageSize: number;
  readonly totalRows: number;
  readonly totalPages: number;
  readonly columns: ReadonlyArray<string>;
  readonly rows: ReadonlyArray<Record<string, string>>;
  /** Echo of the keyword the backend used to filter rows (empty when no
   *  filter was applied). Powers the active-filter chip in Data Explorer. */
  readonly searchKeyword?: string;
  /** Echo of the per-column filters the backend applied, keyed by the
   *  canonical (case-corrected) column name. Powers the per-column
   *  active-filter chips in Data Explorer. */
  readonly columnFilters?: Readonly<Record<string, string>>;
  /** Echo of the date-window predicate the backend actually applied.
   *  ``dateColumn`` is the canonical (case-corrected) column name used in
   *  the WHERE clause, or ``null`` when no filter was applied. ``dateFrom``
   *  and ``dateTo`` are the validated YYYYMMDD strings or ``null``. The UI
   *  uses these to render the active date-window chip. */
  readonly dateColumn?: string | null;
  readonly dateFrom?: string | null;
  readonly dateTo?: string | null;
}

/** Optional YYYYMMDD bounds passed to lakehouse queries that operate on the
 *  multi-million-row shortage tables. Pushing the window into SQL lets the
 *  API stay well under the gateway 230 s timeout even at 30M+ row scale.
 *  ``dateColumn`` only applies to ``getOneLakeTableRows`` which queries
 *  arbitrary tables; the dedicated topic getters always filter on each
 *  table's canonical shortage-date column server-side. */
export interface LakehouseDateRange {
  readonly dateFrom?: string | null;
  readonly dateTo?: string | null;
  readonly dateColumn?: string | null;
}

/** Paginated rows of a table filtered by a single column = value clause.
 *  Powers the Admin > Data Explorer master/detail drill-down so we can
 *  show every related row (PO lines for a supplier, NCIs for a material,
 *  forecast rows for a plant, etc.) without enumerating every join up
 *  front. The backend validates ``filterColumn`` against the table schema
 *  and binds ``filterValue`` as a parameter so this is injection-safe. */
export interface OneLakeTableRelatedRowsResponse extends OneLakeTableRowsResponse {
  readonly filterColumn: string;
  readonly filterValue: string;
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

export interface OneLakeTableSearchHit {
  readonly tableName: string;
  readonly physicalName: string;
  readonly matchedColumns: ReadonlyArray<string>;
  readonly rowCount: number;
  readonly rows: ReadonlyArray<Record<string, string>>;
}

export interface OneLakeTableSearchResponse {
  readonly keyword: string;
  readonly limitPerTable: number;
  readonly tablesScanned: number;
  readonly totalMatches: number;
  readonly results: ReadonlyArray<OneLakeTableSearchHit>;
}

export type CosmosTableContainer = 'users' | 'audit' | 'agentchat';
export type CosmosTableCategory = 'users' | 'audit' | 'config' | 'output' | 'system';

export interface CosmosTableSummary {
  readonly tableName: string;
  readonly container: CosmosTableContainer;
  readonly partitionKey: string;
  readonly description: string;
  readonly rowCount: number;
  readonly columns: ReadonlyArray<string>;
  readonly category: CosmosTableCategory;
  readonly dataSource: string;
  readonly updatedAtUtc: string;
}

export interface CosmosTableRowsResponse {
  readonly tableName: string;
  readonly container: CosmosTableContainer;
  readonly page: number;
  readonly pageSize: number;
  readonly totalRows: number;
  readonly totalPages: number;
  readonly columns: ReadonlyArray<string>;
  readonly rows: ReadonlyArray<Record<string, string>>;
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

// Fail-fast OneLake policy: all row data MUST come from the live OneLake SQL
// endpoint via the API. The structural fallback below only supplies metadata
// (column names, descriptions, category) when the API endpoint itself is
// unreachable so the OneLake browser page can still render empty placeholder
// rows. There are NO synthetic data rows anywhere in this service.

interface OneLakeTableMeta {
  readonly description: string;
  readonly tableCategory: OneLakeTableCategory;
  readonly sampleColumns: ReadonlyArray<string>;
}

interface OnelakeTableDescriptor {
  readonly tableName: string;
  readonly displayOrder?: number;
  readonly domain?: string;
  readonly dataSource?: string;
  readonly category?: string;
  readonly description?: string;
}

interface OnelakeTableCatalogConfig {
  readonly schemaVersion?: number;
  readonly dataSource?: string;
  readonly tables?: ReadonlyArray<OnelakeTableDescriptor>;
}

// Output tables = tables where ML algorithms and analytics pipelines write their results.
// Input tables are sourced from ECC, MDM, SCM, ENG, PLAN, QUALITY systems and are read-only
// from this UI's perspective.
//
// Kept in sync with api/main.py:OUTPUT_TABLE_NAMES so the chip counts match
// regardless of which side filled in the category.
const OUTPUT_TABLE_NAMES: ReadonlySet<string> = new Set([
  'ml.pred_shortage_risk',
  'ml.pred_action_recommendation',
  'ml.pred_demand_forecast',
  'ml.pred_shortage_insights',
  'ml.ml_model_registry',
  'ml.ml_feature_importance',
  'ml.ml_coefficient_matrix',
  'ml.ml_selected_features',
  'ml.ml_training_metrics',
  'ml.ml_performance',
  'ml.ml_efficiency'
]);

// Prefix-based fallback so the OneLake Tables admin page still renders
// ml.* / mlcfg.* / audit.* under the right chip when the canonical
// JSON catalog (assets/config/onelake-table-descriptions.json) failed to
// load or the API response is missing tableCategory.
function categoryFromTableName(rawName: string): OneLakeTableCategory {
  const name = rawName.trim().toLowerCase();
  if (!name) {
    return 'input';
  }
  if (OUTPUT_TABLE_NAMES.has(name)) {
    return 'output';
  }
  const namespace = name.includes('.') ? name.split('.', 1)[0] : name.split('_', 1)[0];
  if (namespace === 'mlout') {
    return 'output';
  }
  if (namespace === 'mlcfg') {
    return 'config';
  }
  if (namespace === 'audit' || name === 'login_audit_log') {
    return 'system';
  }
  if (name.startsWith('pred_') || name.startsWith('ml_model_') || name.startsWith('ml_feature_') ||
      name.startsWith('ml_coefficient_') || name.startsWith('ml_selected_') ||
      name.startsWith('ml_training_') || name.startsWith('ml_performance') ||
      name.startsWith('ml_efficiency')) {
    return 'output';
  }
  if (name.startsWith('ml_config_')) {
    return 'config';
  }
  return 'input';
}

const ALL_ONELAKE_TABLES: ReadonlyArray<OneLakeTableMeta & { tableName: string }> = [
  { tableName: 'ecc.ekko', description: 'Purchase order header from SAP ECC (EKKO).', tableCategory: 'input', sampleColumns: ['ebeln'] },
  { tableName: 'ecc.marc', description: 'Plant-specific material data from SAP ECC (MARC).', tableCategory: 'input', sampleColumns: ['matnr', 'werks', 'eisbe', 'minbe', 'mabst', 'ekgrp'] },
  { tableName: 'ecc.mbew', description: 'Material valuation data from SAP ECC (MBEW).', tableCategory: 'input', sampleColumns: ['matnr', 'bwkey', 'lbkum'] },
  { tableName: 'ecc.mdkp', description: 'MRP documents (MDKP) from SAP ECC.', tableCategory: 'input', sampleColumns: ['dtart', 'dtnum', 'matnr', 'plwrk', 'dsdat'] },
  { tableName: 'ecc.mdtb', description: 'MRP table for requirements (MDTB) from SAP ECC.', tableCategory: 'input', sampleColumns: ['dtnum', 'wrk02', 'mng01', 'dat01', 'dtpos', 'plumi', 'delnr', 'delps', 'delet', 'umdat', 'delkz', 'baart'] },
  { tableName: 'ecc.resb', description: 'Reservation and dependent requirements (RESB) from SAP ECC.', tableCategory: 'input', sampleColumns: ['matnr', 'aufnr', 'plnum', 'rsnum', 'rspos', 'lgort', 'bdart', 'wempf'] },
  { tableName: 'ecc.vbap', description: 'Sales order item data (VBAP) from SAP ECC.', tableCategory: 'input', sampleColumns: ['pstyv', 'vbeln', 'posnr'] },
  { tableName: 'ecc.zmmforecast', description: 'Custom SAP ECC demand forecast table (ZMMFORECAST).', tableCategory: 'input', sampleColumns: ['matnr', 'werks', 'cons', 'eisbe'] },
  { tableName: 'ecc.zpp_lpr_mch_detl', description: 'Custom production planning LPR machine detail records.', tableCategory: 'input', sampleColumns: ['inactive', 'knum', 'milestone', 'milestone_date'] },
  { tableName: 'ecc.zpp_lpr_mch_head', description: 'Custom production planning LPR machine header records.', tableCategory: 'input', sampleColumns: ['knum', 'fcid', 'vbeln_vauf', 'configtype'] },
  { tableName: 'ecc.zpp_lpr_mch_item', description: 'Custom production planning LPR machine item records.', tableCategory: 'input', sampleColumns: ['knum', 'parentknum', 'ben', 'pom', 'product', 'vbelp', 'serialnum', 'ship_compl', 'zposition', 'inactive'] },
  { tableName: 'ecc.zpp_lpr_pom', description: 'Custom production planning LPR production order material table.', tableCategory: 'input', sampleColumns: ['pom', 'description'] },
  { tableName: 'ecc.zpp_lpr_product', description: 'Custom production planning LPR product-level rollup table.', tableCategory: 'input', sampleColumns: ['product'] },
  { tableName: 'ecc.zspm_shortages', description: 'Shortage records from ECC source extract used as input to downstream risk and recommendation workflows.', tableCategory: 'input', sampleColumns: ['zshortno', 'matnr', 'lifnr', 'werks', 'shrt_qty', 'zneed_dt', 'eindt', 'ztype', 'gap'] },
  { tableName: 'ecc.zsupp_code_mstr', description: 'Custom SAP ECC supplier code master data.', tableCategory: 'input', sampleColumns: ['zcode', 'zdesc'] },
  { tableName: 'eng.zt_iplm_part_pr', description: 'Engineering part project record from the integrated PLM system.', tableCategory: 'input', sampleColumns: ['part_name', 'pr_name'] },
  { tableName: 'eng.zt_iplm_problem_report', description: 'Engineering problem reports linked to parts and quality issues.', tableCategory: 'input', sampleColumns: ['name', 'state', 'priority', 'reason'] },
  { tableName: 'mdm.supplier', description: 'Supplier master data: vendor owners, commodity leads, and engineering ownership.', tableCategory: 'input', sampleColumns: ['supplier_code', 'supplier_business_mgr_text', 'sqad_grp_lead_text', 'commodity_head_text'] },
  { tableName: 'quality.rpt_nci_legacy', description: 'Non-conformance items (legacy system) at part-lot level for quality risk scoring.', tableCategory: 'input', sampleColumns: ['iqms_id', 'part_number', 'date_opened', 'is_closed'] },
  { tableName: 'scm.rpt_purchase_orders', description: 'Supply chain purchase order report with open, confirmed, and delivery details.', tableCategory: 'input', sampleColumns: ['po_number', 'po_line', 'po_final_create_date', 'po_line_creation_date', 'buyer_group', 'buyer_group_name', 'loekz', 'open_qty'] },
  { tableName: 'ml.pred_shortage_risk', description: 'Per-part shortage risk scores written by the risk classifier notebook.', tableCategory: 'output', sampleColumns: ['part_number', 'plant', 'risk_score', 'risk_band', 'scored_at'] },
  { tableName: 'ml.pred_action_recommendation', description: 'Recommended Path A/B/C/D action per part with expected impact.', tableCategory: 'output', sampleColumns: ['part_number', 'plant', 'recommended_path', 'expected_impact_usd', 'rationale', 'scored_at'] },
  { tableName: 'ml.pred_demand_forecast', description: 'Forecasted weekly demand and on-hand projections per part.', tableCategory: 'output', sampleColumns: ['part_number', 'plant', 'forecast_week', 'forecast_qty', 'forecast_low', 'forecast_high', 'scored_at'] },
  { tableName: 'ml.pred_shortage_insights', description: 'Composite scoring rollup: risk, supplier health, quality, logistics, and recommended action per part.', tableCategory: 'output', sampleColumns: ['part_number', 'risk_score', 'supplier_health_score', 'quality_risk_score', 'logistics_risk_score', 'recommended_path', 'scored_at'] },
  { tableName: 'audit.login_audit_log', description: 'Append-only sign-in audit log — one row per email/OTP/Entra step with success or failure outcome. Powers the Admin Operations → Login Audit dashboard.', tableCategory: 'system', sampleColumns: ['eventId', 'eventType', 'occurredAtUtc', 'email', 'provider', 'success', 'message', 'clientIp', 'userAgent', 'sessionHint'] }
];

@Injectable({
  providedIn: 'root'
})
export class IntegrationDataService {
  private readonly http: HttpClient = inject(HttpClient);
  private readonly configService: AppConfigService = inject(AppConfigService);
  private readonly availability: DataAvailabilityService = inject(DataAvailabilityService);
  private onelakeCatalogPromise: Promise<ReadonlyMap<string, OnelakeTableDescriptor>> | null = null;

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

  /**
   * Load chat suggestions for the 3 agent pages and the packaging-page sample
   * prompts from a static JSON asset. Returns empty catalogs on failure so
   * callers can safely default to an empty array.
   */
  async getAgentChatSuggestions(): Promise<AgentChatSuggestionCatalog> {
    const emptyCatalog: AgentChatSuggestionCatalog = {
      chatSuggestions: {
        'fabric-data-agent': [],
        'recommendation-copilot': [],
        'foundry-orchestrator': []
      },
      packagingSamples: {
        'fabric-data-agent': [],
        'recommendation-copilot': [],
        'foundry-orchestrator': []
      }
    };

    const fallbackPath =
      this.configService.runtimeConfig.integrations.fallbackAssets?.agentChatSuggestions;
    if (!fallbackPath) {
      return emptyCatalog;
    }

    try {
      const result = await firstValueFrom(
        this.http.get<AgentChatSuggestionCatalog>(fallbackPath)
      );
      return result ?? emptyCatalog;
    } catch {
      return emptyCatalog;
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
        source: 'api',
        citations: Array.isArray(apiResult?.citations) ? apiResult!.citations! : undefined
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

  async getShortageKpis(dateRange?: LakehouseDateRange): Promise<ReadonlyArray<ShortageKpi>> {
    return this.queryLakehouseTopic<ShortageKpi>('shortageKpi', undefined, dateRange);
  }

  async getShortageSeverity(dateRange?: LakehouseDateRange): Promise<ReadonlyArray<ShortageSeverityCount>> {
    return this.queryLakehouseTopic<ShortageSeverityCount>('shortageSeverity', undefined, dateRange);
  }

  async getShortagesByPlant(dateRange?: LakehouseDateRange): Promise<ReadonlyArray<ShortageByPlant>> {
    return this.queryLakehouseTopic<ShortageByPlant>('shortagesByPlant', undefined, dateRange);
  }

  async getShortageTrend(dateRange?: LakehouseDateRange): Promise<ReadonlyArray<ShortageTrendPoint>> {
    return this.queryLakehouseTopic<ShortageTrendPoint>('shortageTrend', undefined, dateRange);
  }

  async getTopAtRiskParts(dateRange?: LakehouseDateRange): Promise<ReadonlyArray<TopAtRiskPart>> {
    return this.queryLakehouseTopic<TopAtRiskPart>('topAtRiskParts', undefined, dateRange);
  }

  async getShortagesBySeverity(dateRange?: LakehouseDateRange): Promise<ReadonlyArray<ShortageBySeverityRow>> {
    return this.queryLakehouseTopic<ShortageBySeverityRow>('shortagesBySeverity', undefined, dateRange);
  }

  async getSupplierHealth(dateRange?: LakehouseDateRange): Promise<ReadonlyArray<SupplierHealthRow>> {
    return this.queryLakehouseTopic<SupplierHealthRow>('supplierHealth', undefined, dateRange);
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
    const catalog = await this.loadOnelakeTableCatalog();
    if (!config.integrations.useApi) {
      return this.getFallbackOneLakeTables(catalog);
    }

    for (const endpoint of this.getApiEndpointCandidates(
      config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', '/onelake/tables')
    )) {
      try {
        const value = await firstValueFrom(this.http.get<ReadonlyArray<OneLakeTableSummary>>(endpoint));
        if (Array.isArray(value)) {
          // Trust the API response even if it's empty — the live OneLake
          // SQL endpoint is the source of truth. Empty arrays mean the
          // lakehouse really has no tables yet, not that we should hide it
          // behind synthetic placeholder data.
          return value.map((t) => this.overlayCatalog(this.annotateTableCategory(t), catalog));
        }
      } catch {
        // Try next endpoint candidate.
      }
    }

    return this.getFallbackOneLakeTables(catalog);
  }

  async getOneLakeTableRows(
    tableName: string,
    page: number,
    pageSize: number,
    searchKeyword: string = '',
    columnFilters: Readonly<Record<string, string>> = {},
    dateRange?: LakehouseDateRange
  ): Promise<OneLakeTableRowsResponse | null> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return this.getFallbackOneLakeTableRows(tableName, page, pageSize);
    }

    const params: URLSearchParams = new URLSearchParams({
      page: String(page),
      pageSize: String(pageSize)
    });
    const needle = (searchKeyword || '').trim();
    if (needle.length >= 2) {
      // Only forward the keyword when it's long enough to be useful so the
      // backend can short-circuit empty / single-char searches without an
      // expensive cross-column LIKE scan.
      params.set('searchKeyword', needle);
    }
    // Per-column filters travel as repeated ``cf=<col>=<value>`` query
    // parameters. Empty values are dropped so toggling a filter off and
    // back on with no value doesn't accidentally match empty cells.
    if (columnFilters) {
      for (const [col, value] of Object.entries(columnFilters)) {
        const trimmed = (value ?? '').toString().trim();
        if (!col || !trimmed) {
          continue;
        }
        params.append('cf', `${col}=${trimmed}`);
      }
    }
    // Optional YYYYMMDD window. The API validates ``dateColumn`` against the
    // table's actual columns and silently drops the predicate when absent so
    // a stale Data Explorer filter can't 400.
    const dateFrom = (dateRange?.dateFrom ?? '').trim();
    const dateTo = (dateRange?.dateTo ?? '').trim();
    const dateColumn = (dateRange?.dateColumn ?? '').trim();
    if (dateFrom) {
      params.set('dateFrom', dateFrom);
    }
    if (dateTo) {
      params.set('dateTo', dateTo);
    }
    if (dateColumn) {
      params.set('dateColumn', dateColumn);
    }

    for (const endpoint of this.getApiEndpointCandidates(
      `${config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', `/onelake/tables/${encodeURIComponent(tableName)}/rows`)}?${params.toString()}`
    )) {
      try {
        const value = await firstValueFrom(this.http.get<OneLakeTableRowsResponse>(endpoint));
        if (value && Array.isArray(value.rows)) {
          // Trust the API response shape even when there are zero rows so
          // newly-created ML output tables render correctly until the
          // notebooks populate them.
          return value;
        }
      } catch {
        // Try next endpoint candidate.
      }
    }

    return this.getFallbackOneLakeTableRows(tableName, page, pageSize);
  }

  getOneLakeTableDownloadUrl(tableName: string): string {
    const config = this.configService.runtimeConfig;
    return config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', `/onelake/tables/${encodeURIComponent(tableName)}/download`);
  }

  /**
   * Fetch a paginated slice of ``tableName`` filtered by
   * ``filterColumn = filterValue``. Returns ``null`` when the backend
   * cannot be reached so the caller can render an empty state instead of
   * a stale offline preview (this lookup is meaningless without live data).
   */
  async getOneLakeTableRelatedRows(
    tableName: string,
    filterColumn: string,
    filterValue: string,
    page: number,
    pageSize: number
  ): Promise<OneLakeTableRelatedRowsResponse | null> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return null;
    }
    const params: URLSearchParams = new URLSearchParams({
      filterColumn,
      filterValue: filterValue ?? '',
      page: String(page),
      pageSize: String(pageSize)
    });
    for (const endpoint of this.getApiEndpointCandidates(
      `${config.integrations.endpoints.lakehouseQuery.replace(
        '/lakehouse/query',
        `/onelake/tables/${encodeURIComponent(tableName)}/related`
      )}?${params.toString()}`
    )) {
      try {
        const value = await firstValueFrom(this.http.get<OneLakeTableRelatedRowsResponse>(endpoint));
        if (value && Array.isArray(value.rows)) {
          return value;
        }
      } catch {
        // Try next endpoint candidate.
      }
    }
    return null;
  }

  async searchOneLakeTables(keyword: string, limitPerTable: number = 25): Promise<OneLakeTableSearchResponse | null> {
    const trimmed = (keyword ?? '').trim();
    if (trimmed.length < 2) {
      return null;
    }
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return null;
    }
    const params = new URLSearchParams({
      keyword: trimmed,
      limitPerTable: String(limitPerTable)
    });
    for (const endpoint of this.getApiEndpointCandidates(
      `${config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', '/onelake/tables/search')}?${params.toString()}`
    )) {
      try {
        const value = await firstValueFrom(this.http.get<OneLakeTableSearchResponse>(endpoint));
        if (value && Array.isArray(value.results)) {
          return value;
        }
      } catch {
        // Try next endpoint candidate.
      }
    }
    return null;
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

  async getCosmosTables(): Promise<ReadonlyArray<CosmosTableSummary>> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return [];
    }

    for (const endpoint of this.getApiEndpointCandidates(
      config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', '/cosmos/tables')
    )) {
      try {
        const value = await firstValueFrom(
          this.http.get<ReadonlyArray<CosmosTableSummary>>(endpoint)
        );
        if (Array.isArray(value)) {
          return value;
        }
      } catch {
        // Try next endpoint candidate.
      }
    }
    return [];
  }

  async getCosmosTableRows(
    tableName: string,
    page: number,
    pageSize: number
  ): Promise<CosmosTableRowsResponse | null> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return null;
    }

    const params: URLSearchParams = new URLSearchParams({
      page: String(page),
      pageSize: String(pageSize)
    });

    for (const endpoint of this.getApiEndpointCandidates(
      `${config.integrations.endpoints.lakehouseQuery.replace(
        '/lakehouse/query',
        `/cosmos/tables/${encodeURIComponent(tableName)}/rows`
      )}?${params.toString()}`
    )) {
      try {
        const value = await firstValueFrom(
          this.http.get<CosmosTableRowsResponse>(endpoint)
        );
        if (value && Array.isArray(value.rows)) {
          return value;
        }
      } catch {
        // Try next endpoint candidate.
      }
    }
    return null;
  }

  getCosmosTableDownloadUrl(tableName: string): string {
    const config = this.configService.runtimeConfig;
    return config.integrations.endpoints.lakehouseQuery.replace(
      '/lakehouse/query',
      `/cosmos/tables/${encodeURIComponent(tableName)}/download`
    );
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

  private annotateTableCategory(table: OneLakeTableSummary): OneLakeTableSummary {
    const supplied = (table.tableCategory ?? '').toString().trim().toLowerCase();
    if (supplied === 'input' || supplied === 'output' || supplied === 'config' || supplied === 'system') {
      return { ...table, tableCategory: supplied as OneLakeTableCategory };
    }
    return { ...table, tableCategory: categoryFromTableName(table.tableName) };
  }

  private overlayCatalog(
    table: OneLakeTableSummary,
    catalog: ReadonlyMap<string, OnelakeTableDescriptor>
  ): OneLakeTableSummary {
    const entry = catalog.get(table.tableName.trim().toLowerCase());
    if (!entry) {
      return table;
    }
    return {
      ...table,
      description: entry.description?.trim() || table.description,
      tableCategory: (entry.category as OneLakeTableCategory) || table.tableCategory,
      sourceDomain: entry.domain || table.sourceDomain,
      dataSource: entry.dataSource || table.dataSource
    };
  }

  private loadOnelakeTableCatalog(): Promise<ReadonlyMap<string, OnelakeTableDescriptor>> {
    if (this.onelakeCatalogPromise) {
      return this.onelakeCatalogPromise;
    }
    this.onelakeCatalogPromise = firstValueFrom(
      this.http.get<OnelakeTableCatalogConfig>('assets/config/onelake-table-descriptions.json')
    )
      .then((cfg) => {
        const map = new Map<string, OnelakeTableDescriptor>();
        const tables = cfg?.tables ?? [];
        for (const entry of tables) {
          if (!entry?.tableName) {
            continue;
          }
          map.set(entry.tableName.trim().toLowerCase(), entry);
        }
        return map as ReadonlyMap<string, OnelakeTableDescriptor>;
      })
      .catch(() => new Map<string, OnelakeTableDescriptor>() as ReadonlyMap<string, OnelakeTableDescriptor>);
    return this.onelakeCatalogPromise;
  }

  private getFallbackOneLakeTables(
    catalog?: ReadonlyMap<string, OnelakeTableDescriptor>
  ): ReadonlyArray<OneLakeTableSummary> {
    const updatedAtUtc = new Date().toISOString();
    return ALL_ONELAKE_TABLES.map((meta) => {
      const base: OneLakeTableSummary = {
        tableName: meta.tableName,
        fileName: `${meta.tableName}.csv`,
        description: meta.description,
        rowCount: 0,
        columns: meta.sampleColumns,
        updatedAtUtc,
        tableCategory: meta.tableCategory
      };
      return catalog ? this.overlayCatalog(base, catalog) : base;
    });
  }

  private getFallbackOneLakeTableRows(tableName: string, page: number, pageSize: number): OneLakeTableRowsResponse | null {
    const key = tableName.trim().toLowerCase();
    const meta = ALL_ONELAKE_TABLES.find((t) => t.tableName === key);
    if (!meta) {
      return null;
    }
    const safePageSize = Math.max(1, pageSize);
    const safePage = Math.max(1, page);
    return {
      tableName: key,
      page: safePage,
      pageSize: safePageSize,
      totalRows: 0,
      totalPages: 1,
      columns: meta.sampleColumns,
      rows: []
    };
  }

  private getFallbackOntologyRows(): ReadonlyArray<OntologyTripleRow> {
    return [
      { tripleId: 'triple-fallback-001', subject: 'entity:ShortageEvent', predicate: 'fiq:boundTo', object: 'lakehouseTable:zspm_shortages', objectType: 'iri', ontologyName: 'on_part_shortages' },
      { tripleId: 'triple-fallback-002', subject: 'entity:ShortageEvent', predicate: 'fiq:forMaterial', object: 'entity:MaterialPlant', objectType: 'iri', ontologyName: 'on_part_shortages' },
      { tripleId: 'triple-fallback-003', subject: 'entity:ShortageEvent', predicate: 'fiq:fromSupplier', object: 'entity:Supplier', objectType: 'iri', ontologyName: 'on_part_shortages' }
    ];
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

  private async queryLakehouseTopic<T>(
    topicKey: string,
    partNumber?: string,
    dateRange?: LakehouseDateRange
  ): Promise<ReadonlyArray<T>> {
    const topic = this.resolveTopic(topicKey);
    return this.queryLakehouseByTopic<T>(topic, partNumber, dateRange);
  }

  private async queryLakehouseByTopic<T>(
    topic: string,
    partNumber?: string,
    dateRange?: LakehouseDateRange
  ): Promise<ReadonlyArray<T>> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      // Per the locked architecture, the UI must never substitute hardcoded
      // fallback rows. If API integration is intentionally disabled we surface
      // an explicit availability event and return an empty list so the page
      // renders its empty/error state.
      this.availability.report(
        {
          topic,
          status: 0,
          code: 'API_DISABLED',
          message: 'API integration is disabled by configuration; live OneLake data is unavailable.'
        },
        () => {
          void this.queryLakehouseByTopic<T>(topic, partNumber);
        }
      );
      return [];
    }

    const params: URLSearchParams = new URLSearchParams({ topic });
    if (partNumber) {
      params.set('partNumber', partNumber);
    }
    // Forward YYYYMMDD bounds when provided. The API silently drops them on
    // topics whose underlying tables don't carry a date column, so it's
    // safe to always pass through.
    const dateFrom = (dateRange?.dateFrom ?? '').trim();
    const dateTo = (dateRange?.dateTo ?? '').trim();
    if (dateFrom) {
      params.set('dateFrom', dateFrom);
    }
    if (dateTo) {
      params.set('dateTo', dateTo);
    }

    const candidates = this.getApiEndpointCandidates(
      `${config.integrations.endpoints.lakehouseQuery}?${params.toString()}`
    );

    let lastError: HttpErrorResponse | unknown = null;
    for (const endpoint of candidates) {
      try {
        const apiResult = await firstValueFrom(this.http.get<ReadonlyArray<T>>(endpoint));
        // Successful call (including a legitimately empty result) — clear any
        // prior outage flag and return the API answer as-is. Empty pages are a
        // real signal from OneLake, not a reason to substitute mock data.
        this.availability.clear(topic);
        return apiResult ?? [];
      } catch (err) {
        lastError = err;
        // Try next endpoint candidate before giving up.
      }
    }

    this.reportTopicFailure(topic, lastError, () => {
      void this.queryLakehouseByTopic<T>(topic, partNumber, dateRange);
    });
    return [];
  }

  private reportTopicFailure(topic: string, err: unknown, retry: () => void): void {
    const http = err instanceof HttpErrorResponse ? err : undefined;
    const detail = (http?.error && typeof http.error === 'object' ? http.error : {}) as {
      code?: string;
      message?: string;
      detail?: string | { code?: string; message?: string };
    };
    const nested = typeof detail.detail === 'object' && detail.detail !== null ? detail.detail : undefined;
    const code = detail.code ?? nested?.code;
    const message =
      detail.message ??
      nested?.message ??
      (typeof detail.detail === 'string' ? detail.detail : undefined) ??
      http?.message;
    this.availability.report(
      {
        topic,
        status: http?.status,
        code,
        message
      },
      retry
    );
  }

  private getApiEndpointCandidates(endpoint: string): ReadonlyArray<string> {
    const trimmed = endpoint.trim();
    if (!trimmed) {
      return [];
    }
    const candidates: string[] = [trimmed];
    if (trimmed.startsWith('/')) {
      const absoluteBase = this.configService.runtimeConfig.aiAgent.endpoint.trim().replace(/\/$/, '');
      if (absoluteBase) {
        candidates.push(`${absoluteBase}${trimmed}`);
      }
    }
    return [...new Set(candidates)];
  }
}
