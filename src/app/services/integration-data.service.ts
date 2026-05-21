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
}

export interface ChatAssistantExecution {
  readonly prompt: string;
  readonly response: string;
  readonly sessionId?: string;
  readonly traceId?: string;
  readonly timestamp: string;
  readonly source: 'api' | 'fallback';
}

export type OneLakeTableCategory = 'input' | 'output';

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
    { zshortno: 'SH-1001', matnr: 'MAT-AXL-4421', lifnr: 'SUP-17', werks: 'USFR', shrt_qty: '120', zneed_dt: '2026-05-12', eindt: '2026-05-28', ztype: 'RED', gap: '16' },
    { zshortno: 'SH-1002', matnr: 'MAT-VLV-1098', lifnr: 'SUP-08', werks: 'MYJB', shrt_qty: '80', zneed_dt: '2026-05-10', eindt: '2026-05-19', ztype: 'YELLOW', gap: '9' },
    { zshortno: 'SH-1003', matnr: 'MAT-PMP-6015', lifnr: 'SUP-22', werks: 'USOR', shrt_qty: '240', zneed_dt: '2026-05-08', eindt: '2026-06-01', ztype: 'BRICKRED', gap: '24' }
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
// All other tables are input tables sourced from ECC, MDM, SCM, ENG, PLAN, QUALITY systems.
const OUTPUT_TABLE_NAMES: ReadonlySet<string> = new Set([
  'ecc.zspm_shortages',
  'ecc.zspm_shortages_feedback',
  'cdm.rpt_mast_snap',
  'cdm.rpt_ww_inventory_onhand_snapshot',
  'ontology_triples'
]);

const ALL_ONELAKE_TABLES: ReadonlyArray<OneLakeTableMeta & { tableName: string }> = [
  // ECC source tables (input)
  { tableName: 'ecc.afko', description: 'Production order header data from SAP ECC (AFKO).', tableCategory: 'input', sampleColumns: ['aufnr', 'werks', 'plnal', 'stlal', 'gamng', 'gasmg', 'gstrp', 'gltrp'] },
  { tableName: 'ecc.afpo', description: 'Production order item data from SAP ECC (AFPO).', tableCategory: 'input', sampleColumns: ['aufnr', 'posnr', 'matnr', 'werks', 'plnbez', 'bdmng', 'wemng'] },
  { tableName: 'ecc.aufk', description: 'Order master data from SAP ECC (AUFK).', tableCategory: 'input', sampleColumns: ['aufnr', 'auart', 'bukrs', 'werks', 'kostl', 'ernam', 'erdat'] },
  { tableName: 'ecc.b502', description: 'SAP ECC classification data (B502).', tableCategory: 'input', sampleColumns: ['objek', 'klart', 'atnam', 'atwrt', 'atflv'] },
  { tableName: 'ecc.ekko', description: 'Purchase order header from SAP ECC (EKKO).', tableCategory: 'input', sampleColumns: ['ebeln'] },
  { tableName: 'ecc.eord', description: 'Purchasing source list from SAP ECC (EORD).', tableCategory: 'input', sampleColumns: ['matnr', 'werks', 'datab', 'datbi', 'lifnr', 'ekorg', 'fxkpe'] },
  { tableName: 'ecc.jest', description: 'Individual status of objects (JEST) from SAP ECC.', tableCategory: 'input', sampleColumns: ['objnr', 'stat', 'inact', 'chgnr'] },
  { tableName: 'ecc.marc', description: 'Plant-specific material data from SAP ECC (MARC).', tableCategory: 'input', sampleColumns: ['matnr', 'werks', 'eisbe', 'minbe', 'mabst', 'ekgrp'] },
  { tableName: 'ecc.mard', description: 'Storage location data for materials (MARD) from SAP ECC.', tableCategory: 'input', sampleColumns: ['matnr', 'werks', 'lgort', 'labst', 'einme', 'umlme', 'insme'] },
  { tableName: 'ecc.mbew', description: 'Material valuation data from SAP ECC (MBEW).', tableCategory: 'input', sampleColumns: ['matnr', 'bwkey', 'lbkum'] },
  { tableName: 'ecc.mdkp', description: 'MRP documents (MDKP) from SAP ECC.', tableCategory: 'input', sampleColumns: ['dtart', 'dtnum', 'matnr', 'plwrk', 'dsdat'] },
  { tableName: 'ecc.mdtb', description: 'MRP table for requirements (MDTB) from SAP ECC.', tableCategory: 'input', sampleColumns: ['dtnum', 'wrk02', 'mng01', 'dat01', 'dtpos', 'plumi', 'delnr', 'delps', 'delet', 'umdat', 'delkz', 'baart'] },
  { tableName: 'ecc.resb', description: 'Reservation and dependent requirements (RESB) from SAP ECC.', tableCategory: 'input', sampleColumns: ['matnr', 'aufnr', 'plnum', 'rsnum', 'rspos', 'lgort', 'bdart', 'wempf'] },
  { tableName: 'ecc.t001w', description: 'Plant master data (T001W) from SAP ECC.', tableCategory: 'input', sampleColumns: ['werks', 'name1', 'land1', 'regio', 'ekorg', 'vkorg'] },
  { tableName: 'ecc.vbap', description: 'Sales order item data (VBAP) from SAP ECC.', tableCategory: 'input', sampleColumns: ['pstyv', 'vbeln', 'posnr'] },
  { tableName: 'ecc.vbuk', description: 'Sales order header status (VBUK) from SAP ECC.', tableCategory: 'input', sampleColumns: ['vbeln', 'wbstk', 'gbstk', 'fkstk', 'abstk', 'lfstk'] },
  { tableName: 'ecc.vekp', description: 'Handling unit header data (VEKP) from SAP ECC.', tableCategory: 'input', sampleColumns: ['venum', 'vhilm', 'tarag', 'tragr', 'brgew', 'ntgew', 'gewei'] },
  { tableName: 'ecc.zmcmo_lifnr', description: 'Custom SAP ECC vendor master table (ZMCMO_LIFNR).', tableCategory: 'input', sampleColumns: ['lifnr', 'name1', 'land1', 'regio', 'stras', 'ort01'] },
  { tableName: 'ecc.zmmfg_plant', description: 'Custom SAP ECC manufacturing plant configuration table.', tableCategory: 'input', sampleColumns: ['werks', 'plant_type', 'region', 'country', 'active_flag'] },
  { tableName: 'ecc.zmmforecast', description: 'Custom SAP ECC demand forecast table (ZMMFORECAST).', tableCategory: 'input', sampleColumns: ['matnr', 'werks', 'cons', 'eisbe'] },
  { tableName: 'ecc.zmmrr_peg', description: 'Custom SAP ECC requirements-to-receipt pegging table.', tableCategory: 'input', sampleColumns: ['matnr', 'werks', 'req_date', 'rec_date', 'req_qty', 'rec_qty', 'peg_type'] },
  { tableName: 'ecc.zopen_order_com', description: 'Custom SAP ECC open order commitments extract.', tableCategory: 'input', sampleColumns: ['vbeln', 'posnr', 'matnr', 'werks', 'open_qty', 'commit_date', 'lifnr'] },
  { tableName: 'ecc.zopen_order_po', description: 'Custom SAP ECC open purchase orders extract.', tableCategory: 'input', sampleColumns: ['ebeln', 'ebelp', 'matnr', 'werks', 'menge', 'eindt', 'lifnr', 'netpr'] },
  { tableName: 'ecc.zpp_lpr_mch_detl', description: 'Custom production planning LPR machine detail records.', tableCategory: 'input', sampleColumns: ['inactive', 'knum', 'milestone', 'milestone_date'] },
  { tableName: 'ecc.zpp_lpr_mch_head', description: 'Custom production planning LPR machine header records.', tableCategory: 'input', sampleColumns: ['knum', 'fcid', 'vbeln_vauf', 'configtype'] },
  { tableName: 'ecc.zpp_lpr_mch_item', description: 'Custom production planning LPR machine item records.', tableCategory: 'input', sampleColumns: ['knum', 'parentknum', 'ben', 'pom', 'product', 'vbelp', 'serialnum', 'ship_compl', 'zposition', 'inactive'] },
  { tableName: 'ecc.zpp_lpr_pom', description: 'Custom production planning LPR production order material table.', tableCategory: 'input', sampleColumns: ['pom', 'description'] },
  { tableName: 'ecc.zpp_lpr_product', description: 'Custom production planning LPR product-level rollup table.', tableCategory: 'input', sampleColumns: ['product'] },
  // ECC output/ML tables
  { tableName: 'ecc.zspm_shortages', description: 'Shortage records from ECC source extract used as input to downstream risk and recommendation workflows.', tableCategory: 'output', sampleColumns: ['zshortno', 'zmgrcd', 'ekgrp', 'eknam', 'invoh_flag', 'mrbqoh', 'fcid', 'sernr', 'matnr', 'maktx', 'name1', 'plifz', 'shrt_qty', 'zsoft', 'zhtfg', 'ebeln', 'ebelp', 'etenr', 'poqty', 'short_notes', 'sbm_comments', 'zneed_dt', 'zmudt', 'eindt', 'zsupway', 'gap', 'zdone_cd', 'supkz', 'mfg_cmmt_dt', 'werks', 'majmod_dsnam', 'customer', 'zerfg', 'vbeln', 'ztype', 'lifnr', 'posnr', 'vornr', 'tsd', 'sobsl', 'delkz', 'delnr', 'delps', 'shortdate', 'pmatnr', 'majmod', 'majmod_code', 'sup_qty', 'menge', 'seqrel', 'knum'] },
  { tableName: 'ecc.zspm_shortages_feedback', description: 'SPM human-in-the-loop feedback output: approvals, rejections, and corrections for ML-recommended paths.', tableCategory: 'output', sampleColumns: ['feedback_id', 'shortage_id', 'approved_path', 'approved_by', 'approved_at', 'outcome_status', 'comments'] },
  { tableName: 'ecc.zspo_location', description: 'Custom SAP ECC storage/shipping point location data.', tableCategory: 'input', sampleColumns: ['vstel', 'vname', 'werks', 'land1', 'regio', 'ort01'] },
  { tableName: 'ecc.zsupp_code_mstr', description: 'Custom SAP ECC supplier code master data.', tableCategory: 'input', sampleColumns: ['zcode', 'zdesc'] },
  { tableName: 'ecc.ztms_hu', description: 'Custom SAP ECC TMS handling unit data.', tableCategory: 'input', sampleColumns: ['venum', 'tdlnr', 'tknum', 'ship_date', 'arr_date', 'weight', 'volume'] },
  // MDM tables (input)
  { tableName: 'mdm.functional_location', description: 'Master data for functional locations used in plant and maintenance planning.', tableCategory: 'input', sampleColumns: ['floc_id', 'floc_name', 'plant', 'floc_type', 'superior_floc', 'active_flag'] },
  { tableName: 'mdm.material', description: 'Material master data: SKU descriptions, commodity codes, ABC classification, and lifecycle status.', tableCategory: 'input', sampleColumns: ['material_id', 'material_desc', 'commodity', 'abc_class', 'shelf_life_days', 'base_uom'] },
  { tableName: 'mdm.supplier', description: 'Supplier master data: vendor owners, commodity leads, and engineering ownership.', tableCategory: 'input', sampleColumns: ['supplier_code', 'supplier_business_mgr_text', 'sqad_grp_lead_text', 'commodity_head_text', 'commodity_sub_head_text', 'scm_lead_text', 'strat_commodity_mgr_text', 'supplier_engnr_text'] },
  // Engineering tables (input)
  { tableName: 'eng.rpt_matbom_flat', description: 'Flattened Bill of Materials (BOM) report for engineering and sourcing analysis.', tableCategory: 'input', sampleColumns: ['parent_matnr', 'child_matnr', 'plant', 'qty', 'uom', 'bom_level', 'effective_from'] },
  { tableName: 'eng.zt_iplm_part_pr', description: 'Engineering part project record from the integrated PLM system.', tableCategory: 'input', sampleColumns: ['part_name', 'pr_name'] },
  { tableName: 'eng.zt_iplm_problem_report', description: 'Engineering problem reports linked to parts and quality issues.', tableCategory: 'input', sampleColumns: ['name', 'state', 'priority', 'reason'] },
  // Planning tables (input)
  { tableName: 'plan.vw_sobom_explosion', description: 'Sales order BOM explosion view for planning capacity and shortage risk projection.', tableCategory: 'input', sampleColumns: ['vbeln', 'posnr', 'parent_matnr', 'child_matnr', 'plant', 'req_qty', 'req_date'] },
  // Quality tables (input)
  { tableName: 'quality.rpt_nce_legacy', description: 'Non-conformance events (legacy system) used for supplier quality risk enrichment.', tableCategory: 'input', sampleColumns: ['nce_id', 'lifnr', 'matnr', 'plant', 'event_date', 'severity', 'disposition'] },
  { tableName: 'quality.rpt_nci_legacy', description: 'Non-conformance items (legacy system) at part-lot level for quality risk scoring.', tableCategory: 'input', sampleColumns: ['iqms_id', 'part_number', 'date_opened', 'is_closed'] },
  // SCM tables (input)
  { tableName: 'scm.rpt_purchase_orders', description: 'Supply chain purchase order report with open, confirmed, and delivery details.', tableCategory: 'input', sampleColumns: ['po_number', 'po_line', 'po_final_create_date', 'po_line_creation_date', 'buyer_group', 'buyer_group_name', 'loekz', 'open_qty'] },
  // CDM output tables
  { tableName: 'cdm.rpt_mast_snap', description: 'Curated master data snapshot: analytics output joining material, supplier, and plant dimensions.', tableCategory: 'output', sampleColumns: ['material_id', 'material_desc', 'supplier_id', 'supplier_name', 'plant', 'risk_tier', 'snapshot_date'] },
  { tableName: 'cdm.rpt_ww_inventory_onhand_snapshot', description: 'Curated worldwide inventory on-hand snapshot: analytics pipeline output for demand planning.', tableCategory: 'output', sampleColumns: ['material_id', 'plant', 'lgort', 'on_hand_qty', 'uom', 'valuation', 'snapshot_date'] },
  // Ontology output
  { tableName: 'ontology_triples', description: 'Generated RDF-style ontology triples: output from the ontology build pipeline for AI agent reasoning.', tableCategory: 'output', sampleColumns: ['triple_id', 'subject', 'predicate', 'object', 'object_type', 'ontology_name', 'loaded_at_utc'] }
];

@Injectable({
  providedIn: 'root'
})
export class IntegrationDataService {
  private readonly http: HttpClient = inject(HttpClient);
  private readonly configService: AppConfigService = inject(AppConfigService);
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
    const catalog = await this.loadOnelakeTableCatalog();
    if (!config.integrations.useApi) {
      return this.getFallbackOneLakeTables(catalog);
    }

    for (const endpoint of this.getApiEndpointCandidates(
      config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', '/onelake/tables')
    )) {
      try {
        const value = await firstValueFrom(this.http.get<ReadonlyArray<OneLakeTableSummary>>(endpoint));
        if (value && value.length > 0) {
          return value.map((t) => this.overlayCatalog(this.annotateTableCategory(t), catalog));
        }
      } catch {
        // Try next endpoint candidate.
      }
    }

    return this.getFallbackOneLakeTables(catalog);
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

    for (const endpoint of this.getApiEndpointCandidates(
      `${config.integrations.endpoints.lakehouseQuery.replace('/lakehouse/query', `/onelake/tables/${encodeURIComponent(tableName)}/rows`)}?${params.toString()}`
    )) {
      try {
        const value = await firstValueFrom(this.http.get<OneLakeTableRowsResponse>(endpoint));
        if (value?.rows?.length) {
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

  private annotateTableCategory(table: OneLakeTableSummary): OneLakeTableSummary {
    if (table.tableCategory) {
      return table;
    }
    const cat = OUTPUT_TABLE_NAMES.has(table.tableName.trim().toLowerCase()) ? 'output' : 'input';
    return { ...table, tableCategory: cat as OneLakeTableCategory };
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
      const rows = FALLBACK_ONELAKE_ROWS[meta.tableName];
      const base: OneLakeTableSummary = {
        tableName: meta.tableName,
        fileName: `${meta.tableName}.csv`,
        description: meta.description,
        rowCount: rows ? rows.length : 0,
        columns: rows ? Object.keys(rows[0] ?? {}) : meta.sampleColumns,
        updatedAtUtc,
        tableCategory: meta.tableCategory
      };
      return catalog ? this.overlayCatalog(base, catalog) : base;
    });
  }

  private getFallbackOneLakeTableRows(tableName: string, page: number, pageSize: number): OneLakeTableRowsResponse | null {
    const key = tableName.trim().toLowerCase();
    const rows = FALLBACK_ONELAKE_ROWS[key];
    const meta = ALL_ONELAKE_TABLES.find((t) => t.tableName === key);
    if (!rows && !meta) {
      return null;
    }
    const safePageSize = Math.max(1, pageSize);
    const allRows = rows ?? [];
    const columns = allRows.length > 0 ? Object.keys(allRows[0]) : (meta?.sampleColumns ?? []);
    const totalRows = allRows.length;
    const totalPages = Math.max(1, Math.ceil(totalRows / safePageSize));
    const safePage = Math.min(Math.max(1, page), totalPages);
    const start = (safePage - 1) * safePageSize;
    const pagedRows = allRows.slice(start, start + safePageSize);
    return {
      tableName: key,
      page: safePage,
      pageSize: safePageSize,
      totalRows,
      totalPages,
      columns,
      rows: pagedRows
    };
  }

  private getFallbackOntologyRows(): ReadonlyArray<OntologyTripleRow> {
    return [
      { tripleId: 'triple-1001', subject: 'material:MAT-AXL-4421', predicate: 'rdf:type', object: 'ontology:CriticalPart', objectType: 'iri', ontologyName: 'fabric_iq_ontology' },
      { tripleId: 'triple-1002', subject: 'supplier:SUP-17', predicate: 'ontology:providesPart', object: 'material:MAT-AXL-4421', objectType: 'iri', ontologyName: 'fabric_iq_ontology' },
      { tripleId: 'triple-1003', subject: 'plant:P100', predicate: 'ontology:atRiskPart', object: 'material:MAT-PMP-6015', objectType: 'iri', ontologyName: 'fabric_iq_ontology' }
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

  private async queryLakehouseTopic<T>(topicKey: string, partNumber?: string): Promise<ReadonlyArray<T>> {
    const topic = this.resolveTopic(topicKey);
    return this.queryLakehouseByTopic<T>(topic, partNumber);
  }

  private async queryLakehouseByTopic<T>(topic: string, partNumber?: string): Promise<ReadonlyArray<T>> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return this.getFallbackTopicData<T>(topic);
    }

    const params: URLSearchParams = new URLSearchParams({ topic });
    if (partNumber) {
      params.set('partNumber', partNumber);
    }

    for (const endpoint of this.getApiEndpointCandidates(
      `${config.integrations.endpoints.lakehouseQuery}?${params.toString()}`
    )) {
      try {
        const apiResult = await firstValueFrom(this.http.get<ReadonlyArray<T>>(endpoint));
        if (apiResult && apiResult.length > 0) {
          return apiResult;
        }
        return this.getFallbackTopicData<T>(topic);
      } catch {
        // Try next endpoint candidate.
      }
    }

    return this.getFallbackTopicData<T>(topic);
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

  private getFallbackTopicData<T>(topic: string): ReadonlyArray<T> {
    if (topic === 'predictionsInsights') {
      const fallback: ReadonlyArray<InsightPrediction> = [
        { partNumber: 'MAT-AXL-4421', risk: 0.82, forecastRate: 0.74, recommendation: 'Path A: Expedite Alternate Source', impactDays: 9 },
        { partNumber: 'MAT-VLV-1098', risk: 0.78, forecastRate: 0.71, recommendation: 'Path B: Materials Pull-in / Buffer Stock', impactDays: 11 },
        { partNumber: 'MAT-PMP-6015', risk: 0.93, forecastRate: 0.88, recommendation: 'Path A: Expedite Alternate Source', impactDays: 7 },
        { partNumber: 'MAT-CBL-7702', risk: 0.46, forecastRate: 0.39, recommendation: 'Path D: Monitor / Demand Change', impactDays: 17 }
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
          title: 'Report: Shortages by Criticality',
          description: 'Business operations report listing shortages by criticality band with drill-through into recommended mitigation paths.',
          embedUrl: 'https://app.powerbi.com/',
          kind: 'report',
          category: 'shortages-criticality',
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
