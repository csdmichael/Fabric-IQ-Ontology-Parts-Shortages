import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import {
  IonBadge,
  IonAccordion,
  IonAccordionGroup,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonContent,
  IonGrid,
  IonCol,
  IonIcon,
  IonRow,
  IonModal,
  IonItem,
  IonLabel,
  IonSegment,
  IonSegmentButton,
  IonSpinner
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import { cloudDownloadOutline } from 'ionicons/icons';
import { DataflowStep, IntegrationDataService } from '../../services/integration-data.service';
import { AppConfigService } from '../../services/app-config.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { UserGuideService } from './user-guide.service';

type HomeTab = 'architecture' | 'dataflow' | 'ml' | 'urls';

interface ApplicationLink {
  readonly title: string;
  readonly description: string;
  readonly href: string;
}

interface DiagramNode {
  readonly title: string;
  readonly caption: string;
}

interface MlAlgorithmComparisonRow {
  readonly algorithmFamily: string;
  readonly useCaseFit: string;
  readonly pros: string;
  readonly cons: string;
  readonly selectionNote: string;
  readonly chosen?: boolean;
}

interface MlAlgorithmSummaryRow {
  readonly algorithmDescription: string;
  readonly keyFeaturesAndSources: string;
  readonly outputTableName: string;
  readonly sampleOutput: string;
  readonly outputFormat: string;
}

interface HomeMlProblem {
  readonly id: string;
  readonly title: string;
  readonly recommendedAlgorithm: string;
  readonly objective: string;
  readonly rationale: ReadonlyArray<string>;
  readonly comparison: ReadonlyArray<MlAlgorithmComparisonRow>;
  readonly trainedMetrics: ReadonlyArray<{ readonly label: string; readonly value: string }>;
  readonly bestPracticesApplied: ReadonlyArray<string>;
  readonly algorithmSummary: ReadonlyArray<MlAlgorithmSummaryRow>;
}

@Component({
  selector: 'app-home-page',
  standalone: true,
  imports: [
    CommonModule,
    IonContent,
    IonGrid,
    IonRow,
    IonCol,
    IonModal,
    IonCard,
    IonBadge,
    IonButton,
    IonCardHeader,
    IonCardTitle,
    IonCardContent,
    IonAccordionGroup,
    IonAccordion,
    IonIcon,
    IonItem,
    IonLabel,
    IonSegment,
    IonSegmentButton,
    IonSpinner,
    LoadingPanelComponent
  ],
  templateUrl: './home.page.html',
  styleUrl: './home.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class HomePage implements OnInit {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly appConfigService: AppConfigService = inject(AppConfigService);
  private readonly userGuideService: UserGuideService = inject(UserGuideService);

  protected activeTab: HomeTab = 'architecture';
  protected isArchitectureZoomOpen = false;
  protected isLoading = true;
  protected readonly isGeneratingGuide = signal(false);
  protected readonly userGuideError = signal<string | null>(null);
  protected dataflowSteps: ReadonlyArray<DataflowStep> = [];
  protected readonly architectureHighlights: ReadonlyArray<string> = [
    'Fabric OneLake and Warehouse remain the system of record for shortage, supplier, inventory, and planning signals.',
    'Feature pipelines generate forecasting, risk, and recommendation datasets that are consumed by three ML tracks.',
    'The Foundry agent layer runs through private endpoints with managed identity for secure, explainable orchestration.',
    'SPM approvals and outcomes are persisted and recycled into retraining for a closed-loop learning architecture.'
  ];
  protected readonly useCaseNarrative: ReadonlyArray<string> = [
    'Supplier Business Managers need a single decision surface that predicts shortage persistence before material shortages impact production lines.',
    'Fabric IQ combines predictive and prescriptive intelligence: it forecasts risk, classifies severity, and recommends mitigation paths ranked by success probability, time fitness, and cost fitness.',
    'Every recommended path is human-governed: SPM approvals/rejections are captured with rationale and pushed into the feedback-learning cycle for model recalibration.'
  ];
  protected readonly dataflowLanes: ReadonlyArray<DiagramNode> = [
    {
      title: 'Ingest and Harmonize Sources',
      caption: 'OneLake captures ECC, MDM, SCM, and planning sources into curated lakehouse contracts.'
    },
    {
      title: 'Feature Engineering Layer',
      caption: 'Temporal, supplier, and inventory features are transformed for forecasting, classification, and recommendation pipelines.'
    },
    {
      title: 'ML Problem Track Execution',
      caption: 'Forecasting, risk severity, and action recommendation models run with validation, calibration, and artifact tracking.'
    },
    {
      title: 'Agent Orchestration and Decisions',
      caption: 'Foundry agents blend model outputs with ontology context to produce explainable decision packages for SPM review.'
    },
    {
      title: 'Feedback, Monitoring, and Retrain',
      caption: 'Approvals, outcomes, drift signals, and quality KPIs trigger threshold updates and retraining windows.'
    }
  ];
  protected readonly mlProblems: ReadonlyArray<HomeMlProblem> = [
    {
      id: 'forecasting',
      title: 'Problem 1: Forecasting next-period shortage rate (forecast_t_plus_1)',
      recommendedAlgorithm: 'CrossValidator-tuned LightGBMRegressor (SynapseML on Spark, distributed)',
      objective: 'Predict the next-period plant-level shortage rate (target = demand_qty / shortage_rate) from rolling demand, on-hand, lead-time, and lagged shortage signals to give SPMs a forward signal before material shortages impact production. Trained against the full prod data volume (30M+ shortage rows).',
      rationale: [
        'Production pipeline (fabric/notebooks/03_ml_design_demand_forecast.fabric.py) trains a single SynapseML LightGBMRegressor on Spark, wrapped in a pyspark.ml.Pipeline with Imputer (median) + StringIndexer (handleInvalid="keep") + VectorAssembler, tuned by CrossValidator over a ParamGridBuilder grid (numLeaves, learningRate, numIterations).',
        'LightGBM dominates Spark MLlib GBT / RF on this workload: histogram-binned splits scale linearly to the 30M-row feature frame; bagging + featureFraction control variance; native handling of sparse + categorical features keeps the feature engineering layer minimal.',
        'Runs ~15-25 min on a small Fabric Spark pool and scales horizontally by increasing the pool size. Latest holdout metrics are persisted to the OneLake ml.ml_training_metrics table and visible on /admin/ml-performance.'
      ],
      trainedMetrics: [
        { label: 'Training scale', value: '30M+ shortage rows; distributed Spark training' },
        { label: 'Tuning', value: 'CrossValidator over ParamGridBuilder (3-fold default; bump folds for higher accuracy)' },
        { label: 'Headline metrics', value: 'RMSE / MAE / R² logged to MLflow + OneLake ml.ml_training_metrics (latest version is the live source of truth)' },
        { label: 'Single learner per task', value: 'ensemble_weight = 1.0 (LightGBM bagging handles within-model variance reduction)' },
        { label: 'Top features', value: 'rolling_demand_*, mean_lead_time, lag_*_rate, supplier_health_score (full list in ml_feature_importance)' }
      ],
      bestPracticesApplied: [
        'spark_crossvalidator_kfold',
        'lightgbm_distributed_training',
        'pyspark_ml_pipeline_for_train_serve_consistency',
        'imputer_median_strategy',
        'stringindexer_with_handleinvalid',
        'vectorassembler_feature_pipeline',
        'mlflow_spark_run_tracking',
        'horizontal_scaling_on_fabric_spark_pool'
      ],
      algorithmSummary: [
        {
          algorithmDescription: 'SynapseML LightGBMRegressor on Spark predicts next-period shortage pressure from historical demand, supply, and lag features.',
          keyFeaturesAndSources: 'ml.ml_feature_importance.feature_name (rolling_demand_*, mean_lead_time, lag_*_rate, supplier_health_score) derived from ecc.zspm_shortages, ecc.zmmforecast, mdm.supplier.',
          outputTableName: 'ml.pred_demand_forecast',
          sampleOutput: '{ partNumber: M0100930, plant: USFR, forecastWeek: 2026-W24, forecastQty: 1840, forecastLow: 1705, forecastHigh: 1968 }',
          outputFormat: 'Delta table in OneLake SQL endpoint (row-per part/plant/week forecast).'
        }
      ],
      comparison: [
        {
          algorithmFamily: 'LightGBMRegressor (SynapseML on Spark, CrossValidator-tuned)',
          useCaseFit: 'Distributed tabular regression with rolling + lag features at 30M+ row scale',
          pros: 'Histogram splits scale linearly; native sparse/categorical handling; bagging + featureFraction reduce variance; single MLflow Spark model serves the prediction notebook',
          cons: 'Lower native temporal interpretability than classical univariate time-series models — we surface ml_feature_importance gain to compensate',
          selectionNote: 'Chosen — currently trained by 03_ml_design_demand_forecast.fabric.py',
          chosen: true
        },
        {
          algorithmFamily: 'Spark MLlib GBTRegressor',
          useCaseFit: 'Spark-native benchmark on the same feature frame',
          pros: 'Zero extra dependencies (pyspark.ml only); proven scalability',
          cons: 'Slower per-iteration than LightGBM histogram splits; weaker on sparse categorical features',
          selectionNote: 'Seeded as inactive benchmark candidates in the OneLake mlcfg.ml_config_model_selection table'
        },
        {
          algorithmFamily: 'ARIMA / SARIMA / Prophet (per-series)',
          useCaseFit: 'Classical univariate or seasonal forecasting baselines',
          pros: 'Interpretable trend / seasonality diagnostics',
          cons: 'Per-series fitting does not scale to thousands of (plant, part) panels; ignores rich exogenous features',
          selectionNote: 'Kept as benchmark families for segmented plants only'
        },
        {
          algorithmFamily: 'XGBoost on Spark (xgboost4j-spark)',
          useCaseFit: 'Alternative distributed gradient boosting',
          pros: 'Strong predictive lift on tabular data',
          cons: 'Extra cluster dependencies vs SynapseML LightGBM (pre-installed on every Fabric Spark pool)',
          selectionNote: 'Considered — dropped due to dependency overhead vs LightGBM parity'
        }
      ]
    },
    {
      id: 'classification',
      title: 'Problem 2: Risk classification (is_at_risk binary)',
      recommendedAlgorithm: 'LightGBMClassifier (SynapseML on Spark) with isUnbalance=true; single distributed model trained on full event volume',
      objective: 'Score every open shortage with a calibrated P(at-risk) probability that drives the cockpit, the at-risk parts view, and the severity bucket roll-ups. Output lands in ml.pred_shortage_risk (Lakehouse Delta) and is served directly from the OneLake SQL endpoint for the UI.',
      rationale: [
        'Production pipeline (fabric/notebooks/01_ml_design_risk_classifier.fabric.py) trains a single SynapseML LightGBMClassifier on Spark with objective="binary" and isUnbalance=true to handle class imbalance natively (no row-level resampling required).',
        'Wrapped in a pyspark.ml.Pipeline (Imputer + StringIndexer + VectorAssembler) and tuned by CrossValidator over a ParamGridBuilder grid. AUC + AUPRC + accuracy logged to MLflow Spark and to the OneLake ml.ml_training_metrics table.',
        'Single-active invariant: ensemble_weight = 1.0; Spark MLlib GBTClassifier / RandomForestClassifier / LogisticRegression alternatives are seeded as inactive benchmark candidates in ml_config_model_selection. ml_feature_importance carries gain values per feature.'
      ],
      trainedMetrics: [
        { label: 'Training scale', value: '30M+ shortage rows; distributed Spark training' },
        { label: 'Class balance', value: 'isUnbalance=true (native LightGBM handling)' },
        { label: 'Headline metrics', value: 'test_auc / test_auprc / test_acc logged to MLflow + OneLake ml.ml_training_metrics' },
        { label: 'Algorithm string in registry', value: 'LightGBMClassifier(Spark) | model_id = lgbm_spark | ensemble_weight = 1.0' },
        { label: 'Top features', value: 'shortage_probability_inputs, lead_time_days, supplier_health_score, gap_qty, demand_qty (see ml_feature_importance for live ranking)' }
      ],
      bestPracticesApplied: [
        'spark_crossvalidator_kfold',
        'lightgbm_isunbalance_for_native_class_balancing',
        'lightgbm_distributed_training',
        'pyspark_ml_pipeline_for_train_serve_consistency',
        'binary_classification_evaluator_auc_auprc',
        'mlflow_spark_run_tracking',
        'lakehouse_ml_model_registry_with_active_invariant',
        'feature_importance_via_gain'
      ],
      algorithmSummary: [
        {
          algorithmDescription: 'SynapseML LightGBMClassifier (binary, isUnbalance=true) scores probability that an open shortage remains at risk.',
          keyFeaturesAndSources: 'ml.ml_feature_importance.feature_name (lead_time_days, supplier_health_score, gap_qty, demand_qty, shortage_probability_inputs) from ecc.zspm_shortages, mdm.supplier, scm.rpt_purchase_orders.',
          outputTableName: 'ml.pred_shortage_risk',
          sampleOutput: '{ shortageId: SH000004178, partNumber: M0100930, plant: MYJB, riskBand: Critical, riskScore: 0.91 }',
          outputFormat: 'Delta table in OneLake SQL endpoint (row-per shortage event with calibrated risk score).'
        }
      ],
      comparison: [
        {
          algorithmFamily: 'LightGBMClassifier (SynapseML on Spark, binary, isUnbalance=true)',
          useCaseFit: 'Distributed binary risk scoring at 30M+ row scale with imbalanced classes',
          pros: 'Histogram splits scale linearly; native isUnbalance handling; bagging + featureFraction reduce variance; single MLflow Spark model serves the prediction notebook',
          cons: 'Less interpretable than linear baselines — mitigated by ml_feature_importance gain rankings + governance dashboards',
          selectionNote: 'Chosen — currently trained by 01_ml_design_risk_classifier.fabric.py',
          chosen: true
        },
        {
          algorithmFamily: 'Spark MLlib GBTClassifier',
          useCaseFit: 'Spark-native gradient boosting benchmark',
          pros: 'Zero extra dependencies; proven scalability',
          cons: 'No native isUnbalance equivalent; slower per-iteration than LightGBM histogram splits',
          selectionNote: 'Seeded as inactive benchmark candidate in the OneLake mlcfg.ml_config_model_selection table'
        },
        {
          algorithmFamily: 'Spark MLlib RandomForestClassifier',
          useCaseFit: 'Variance-reducing tree ensemble baseline',
          pros: 'Stable on noisy panels; explainable feature importance',
          cons: 'Lower predictive lift than gradient boosting on this feature frame',
          selectionNote: 'Seeded as inactive benchmark candidate'
        },
        {
          algorithmFamily: 'Spark MLlib LogisticRegression',
          useCaseFit: 'Linear governance baseline with signed coefficients',
          pros: 'Fast, compact, highly interpretable coefficients populate the ml_coefficient_matrix view',
          cons: 'Underfits without advanced non-linear feature engineering',
          selectionNote: 'Inactive governance baseline'
        }
      ]
    },
    {
      id: 'recommendation',
      title: 'Problem 3: Prescriptive recommendation ranking (action_recommender, 4-class policy)',
      recommendedAlgorithm: 'LightGBMClassifier (SynapseML on Spark, multiclass) over the 4 mitigation paths',
      objective: 'Recommend one of 4 mitigation paths per open shortage (A: Expedite supplier allocation, B: Pull regional buffer stock, C: Re-sequence production, D: Monitor only) with per-class confidence and a USD impact estimate. Output lands in ml.pred_action_recommendation and drives the AI Action Queue.',
      rationale: [
        'Production pipeline (fabric/notebooks/02_ml_design_action_recommender.fabric.py) trains a single multiclass SynapseML LightGBMClassifier on Spark with objective="multiclass" over the 4-path label, replacing the prior two-model policy + outcome decomposition with one distributed model that emits per-class probabilities directly.',
        'Wrapped in a pyspark.ml.Pipeline (Imputer + StringIndexer + VectorAssembler) and tuned by CrossValidator + ParamGridBuilder; weighted F1 / weighted precision / weighted recall are logged via MulticlassClassificationEvaluator and persisted to MLflow + OneLake ml.ml_training_metrics.',
        'SPM approvals / rejections from the AI Action Queue are written back via /agent/feedback and consumed by the next redesign as a continuous-retraining signal.'
      ],
      trainedMetrics: [
        { label: 'Training scale', value: '30M+ shortage rows; distributed Spark training' },
        { label: 'Headline metrics', value: 'test_f1 / test_acc / test_weighted_precision / test_weighted_recall logged to MLflow + OneLake ml.ml_training_metrics' },
        { label: 'Algorithm string in registry', value: 'LightGBMClassifier(Spark,multiclass) | model_id = lgbm_spark | ensemble_weight = 1.0' },
        { label: 'Path classes', value: 'Path A / Path B / Path C / Path D' },
        { label: 'Top policy features', value: 'shortage_probability inputs, severity buckets, lead_time_days, supplier_health_score (see ml_feature_importance for live ranking)' }
      ],
      bestPracticesApplied: [
        'multiclass_lightgbm_over_action_paths',
        'spark_crossvalidator_kfold',
        'lightgbm_distributed_training',
        'pyspark_ml_pipeline_for_train_serve_consistency',
        'multiclass_classification_evaluator_weighted_metrics',
        'mlflow_spark_run_tracking',
        'lakehouse_ml_model_registry_with_active_invariant',
        'feedback_loop_writeback_for_retraining'
      ],
      algorithmSummary: [
        {
          algorithmDescription: 'SynapseML LightGBMClassifier (multiclass) ranks mitigation paths A/B/C/D per shortage with confidence and business impact context.',
          keyFeaturesAndSources: 'ml.ml_feature_importance.feature_name (severity buckets, lead_time_days, supplier_health_score, shortage_probability inputs) from ecc.zspm_shortages + ml.pred_shortage_risk.',
          outputTableName: 'ml.pred_action_recommendation and ml.pred_shortage_insights',
          sampleOutput: '{ shortageId: SH000004178, recommendedPath: PATH A, confidence: 0.82, expectedUsdImpact: 124000, rationale: Expedite alternate source }',
          outputFormat: 'Delta tables in OneLake SQL endpoint (row-per shortage recommendation and enriched insight record).'
        }
      ],
      comparison: [
        {
          algorithmFamily: 'LightGBMClassifier(Spark,multiclass) over 4 mitigation paths',
          useCaseFit: 'Distributed multiclass action policy at 30M+ row scale with human-in-loop feedback',
          pros: 'Single model emits per-class probabilities; histogram splits scale linearly; SPM approvals flow back through /agent/feedback into retraining',
          cons: 'Less interpretable than linear baselines — mitigated by ml_feature_importance gain rankings per class',
          selectionNote: 'Chosen — currently trained by 02_ml_design_action_recommender.fabric.py',
          chosen: true
        },
        {
          algorithmFamily: 'Spark MLlib RandomForestClassifier(multiclass)',
          useCaseFit: 'Spark-native multiclass baseline',
          pros: 'Zero extra dependencies; proven scalability; explainable feature importance',
          cons: 'Lower predictive lift on imbalanced path classes; slower per-iteration',
          selectionNote: 'Seeded as inactive benchmark candidate'
        },
        {
          algorithmFamily: 'Spark MLlib LogisticRegression (multinomial)',
          useCaseFit: 'Linear multiclass governance baseline',
          pros: 'Signed coefficients per class populate the ml_coefficient_matrix view for explainability',
          cons: 'Underfits non-linear interactions across operational features',
          selectionNote: 'Inactive governance baseline'
        },
        {
          algorithmFamily: 'Contextual bandits / reinforcement learning',
          useCaseFit: 'Online adaptive policy optimization',
          pros: 'Improves long-run performance through exploration and exploitation',
          cons: 'Higher safety and governance complexity due to exploration risk',
          selectionNote: 'Future-state maturity path'
        }
      ]
    }
  ];
  protected get applicationLinks(): ReadonlyArray<ApplicationLink> {
    const cfg = this.appConfigService.runtimeConfig;
    const workspaceId = cfg?.fabric?.workspaceId ?? '';
    const tenantId = cfg?.auth?.tenantId ?? '';
    const apiBaseUrl = cfg?.auth?.apiBaseUrl ?? '';
    const githubUrl = this.appConfigService.branding?.technicalOwner?.githubUrl ?? '';
    const links: ApplicationLink[] = [
      {
        title: 'Fabric Workspace',
        description: 'Open the Fabric IQ Parts Shortages workspace in Power BI/Fabric.',
        href: `https://app.powerbi.com/groups/${workspaceId}/list?ctid=${tenantId}&experience=power-bi`
      },
      {
        title: 'API Swagger Documentation',
        description: 'Open live FastAPI Swagger docs for shortages endpoints.',
        href: `${apiBaseUrl}/docs`
      }
    ];
    if (githubUrl) {
      links.push({
        title: 'GitHub Repository',
        description: 'Open the source repository for this system.',
        href: githubUrl
      });
    }
    return links;
  }

  protected onTabChanged(event: CustomEvent): void {
    const value = event.detail.value as HomeTab | undefined;
    if (value) {
      this.activeTab = value;
    }
  }

  protected openArchitectureZoom(): void {
    this.isArchitectureZoomOpen = true;
  }

  protected closeArchitectureZoom(): void {
    this.isArchitectureZoomOpen = false;
  }

  protected async downloadUserGuide(): Promise<void> {
    if (this.isGeneratingGuide()) {
      return;
    }
    this.isGeneratingGuide.set(true);
    this.userGuideError.set(null);
    try {
      await this.userGuideService.generateAndDownload();
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to generate the users guide.';
      this.userGuideError.set(msg);
      console.error('[HomePage] Users guide generation failed', err);
    } finally {
      this.isGeneratingGuide.set(false);
    }
  }

  async ngOnInit(): Promise<void> {
    addIcons({ cloudDownloadOutline });
    try {
      this.dataflowSteps = await this.integrationService.getDataflowSteps();
    } finally {
      this.isLoading = false;
    }
  }
}
