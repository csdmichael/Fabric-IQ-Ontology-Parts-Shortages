import { Injectable } from '@angular/core';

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

export interface InsightPrediction {
  readonly partNumber: string;
  readonly risk: number;
  readonly forecastRate: number;
  readonly recommendation: string;
  readonly impactDays: number;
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

export interface PowerBiAsset {
  readonly title: string;
  readonly description: string;
  readonly embedUrl: string;
}

@Injectable({
  providedIn: 'root'
})
export class PipelineJourneyService {
  getDataflowSteps(): ReadonlyArray<DataflowStep> {
    return [
      {
        id: 'ingest',
        title: 'Data Ingestion',
        summary: 'Fabric OneLake ingests ERP, supplier, quality, and logistics feeds.',
        details: [
          'Streaming and batch ingestion from source systems into OneLake landing zones.',
          'Data contracts enforce schema and freshness expectations before promotion.',
          'Warehouse curation creates model-ready shortage, supplier, and feedback entities.'
        ]
      },
      {
        id: 'feature',
        title: 'Feature Engineering',
        summary: 'Signals are transformed into model features for risk and planning.',
        details: [
          'Lag features and rolling windows capture shortage persistence.',
          'Supplier and logistics risk indicators are normalized and joined by part and plant.',
          'Feature quality checks remove null-heavy and low-variance predictors.'
        ]
      },
      {
        id: 'train',
        title: 'Model Training',
        summary: 'Three ML problem tracks train in coordinated notebooks.',
        details: [
          'Forecasting: GradientBoostingRegressor predicts shortage-rate horizon.',
          'Classification: RandomForest models predict shortage risk and severity tier.',
          'Recommendation: policy and outcome models rank top actions by expected success.'
        ]
      },
      {
        id: 'serve',
        title: 'Predictions & Insights',
        summary: 'Scores and recommendations are published for operators and reports.',
        details: [
          'Model outputs are persisted into Fabric tables for UI and Power BI consumers.',
          'Operational KPIs and confidence levels are tracked alongside recommendations.',
          'Business users review top risks and initiate mitigation paths.'
        ]
      },
      {
        id: 'agent',
        title: 'AI Agent Orchestration',
        summary: 'Agent workflows combine retrieval, policy checks, and explanation generation.',
        details: [
          'Agent retrieves context from Fabric semantic and operational stores.',
          'Guardrails enforce confidence threshold and human-approval gates.',
          'Action plans and reasoned summaries are generated for decision support.'
        ]
      },
      {
        id: 'learn',
        title: 'Feedback & Continuous Learning',
        summary: 'SPM feedback loops update training data and improve models over time.',
        details: [
          'Approved or rejected action paths are captured with outcomes.',
          'Weekly retraining evaluates precision, recall, and business impact drift.',
          'Model versions are promoted only when quality gates are met.'
        ]
      }
    ];
  }

  getMlProblems(): ReadonlyArray<MlProblemSummary> {
    return [
      {
        title: 'Forecasting',
        objective: 'Predict next-horizon shortage rate by plant and horizon window.',
        algorithm: 'GradientBoostingRegressor',
        outputs: ['Shortage-rate forecast', 'Trend confidence', 'Lead-time sensitivity']
      },
      {
        title: 'Classification',
        objective: 'Predict shortage risk and severity bucket for operational prioritization.',
        algorithm: 'RandomForestClassifier (binary and multiclass)',
        outputs: ['Risk probability', 'Severity class', 'Feature contribution profile']
      },
      {
        title: 'Recommendation',
        objective: 'Recommend highest-value mitigation path based on expected success.',
        algorithm: 'Policy + outcome RandomForest ranking ensemble',
        outputs: ['Top-k actions', 'Expected success probability', 'Business impact estimate']
      }
    ];
  }

  getFeatureImportance(): ReadonlyArray<FeatureImportance> {
    return [
      { feature: 'inventory_gap_ratio', score: 0.27 },
      { feature: 'lag_7_shortage_rate', score: 0.18 },
      { feature: 'supplier_on_time_variance', score: 0.16 },
      { feature: 'lead_time_days', score: 0.13 },
      { feature: 'quality_risk_score', score: 0.11 },
      { feature: 'logistics_risk_score', score: 0.09 },
      { feature: 'demand_volatility', score: 0.06 }
    ];
  }

  getCoefficientMatrix(): ReadonlyArray<CoefficientPoint> {
    return [
      { xFeature: 'inventory_gap_ratio', yFeature: 'lag_7_shortage_rate', coefficient: 0.72 },
      { xFeature: 'inventory_gap_ratio', yFeature: 'lead_time_days', coefficient: 0.58 },
      { xFeature: 'lag_7_shortage_rate', yFeature: 'supplier_on_time_variance', coefficient: 0.64 },
      { xFeature: 'lead_time_days', yFeature: 'logistics_risk_score', coefficient: 0.49 },
      { xFeature: 'quality_risk_score', yFeature: 'supplier_on_time_variance', coefficient: 0.61 },
      { xFeature: 'demand_volatility', yFeature: 'inventory_gap_ratio', coefficient: 0.52 },
      { xFeature: 'demand_volatility', yFeature: 'lag_7_shortage_rate', coefficient: 0.47 }
    ];
  }

  getTrainingMetrics(): ReadonlyArray<TrainingMetric> {
    return [
      { model: 'Forecasting', metric: 'MAE', value: 0.074 },
      { model: 'Forecasting', metric: 'RMSE', value: 0.109 },
      { model: 'Forecasting', metric: 'R2', value: 0.71, target: 0.65 },
      { model: 'Risk Binary', metric: 'Accuracy', value: 0.94, target: 0.95 },
      { model: 'Risk Severity', metric: 'F1 Weighted', value: 0.89, target: 0.85 },
      { model: 'Recommender Policy', metric: 'Accuracy', value: 0.91, target: 0.9 },
      { model: 'Recommender Outcome', metric: 'F1', value: 0.87, target: 0.84 }
    ];
  }

  getPredictionsInsights(): ReadonlyArray<InsightPrediction> {
    return [
      {
        partNumber: 'MAT-AXL-4421',
        risk: 0.87,
        forecastRate: 0.82,
        recommendation: 'Path A: Expedite from qualified alternate supplier.',
        impactDays: 11
      },
      {
        partNumber: 'MAT-PMP-6015',
        risk: 0.84,
        forecastRate: 0.79,
        recommendation: 'Path B: Reallocate inventory across plants and split lots.',
        impactDays: 9
      },
      {
        partNumber: 'MAT-VLV-1098',
        risk: 0.73,
        forecastRate: 0.67,
        recommendation: 'Path A: Advance existing PO and secure logistics slot.',
        impactDays: 7
      },
      {
        partNumber: 'MAT-CBL-7702',
        risk: 0.39,
        forecastRate: 0.34,
        recommendation: 'Path A: Continue baseline procurement and planning cadence.',
        impactDays: 2
      }
    ];
  }

  getAgentStages(): ReadonlyArray<AgentStage> {
    return [
      { stage: 'Context Retrieval', tool: 'Fabric Warehouse Query Tool', purpose: 'Fetch shortage and supplier context', latencyMs: 380 },
      { stage: 'Feature Summary', tool: 'Feature Attribution Tool', purpose: 'Explain risk drivers and confidence', latencyMs: 210 },
      { stage: 'Policy Guardrail', tool: 'Risk Threshold Validator', purpose: 'Require human approval for high-risk actions', latencyMs: 90 },
      { stage: 'Action Planning', tool: 'Recommendation Ranking Tool', purpose: 'Generate top-k mitigation paths', latencyMs: 260 },
      { stage: 'Narrative Response', tool: 'Reasoning Prompt Template', purpose: 'Deliver operator-facing explanation', latencyMs: 300 }
    ];
  }

  getFeedbackCycle(): ReadonlyArray<FeedbackCyclePoint> {
    return [
      { week: 'W1', precision: 0.76, recall: 0.69, approvedRate: 0.71 },
      { week: 'W2', precision: 0.79, recall: 0.73, approvedRate: 0.74 },
      { week: 'W3', precision: 0.82, recall: 0.75, approvedRate: 0.78 },
      { week: 'W4', precision: 0.85, recall: 0.79, approvedRate: 0.8 },
      { week: 'W5', precision: 0.88, recall: 0.83, approvedRate: 0.84 },
      { week: 'W6', precision: 0.9, recall: 0.86, approvedRate: 0.87 }
    ];
  }

  getPowerBiAssets(): ReadonlyArray<PowerBiAsset> {
    return [
      {
        title: 'Fabric IQ Executive Dashboard',
        description: 'Portfolio risk, shortage heatmap, and mitigation trend summary.',
        embedUrl: 'https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/warehouses/4ed01805-71a4-4ca6-8aaf-4af7518db6c6?experience=power-bi'
      },
      {
        title: 'Shortage Operations Drilldown',
        description: 'Part-level risk, forecast trajectory, and recommendation outcomes.',
        embedUrl: 'https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/reports'
      }
    ];
  }
}
