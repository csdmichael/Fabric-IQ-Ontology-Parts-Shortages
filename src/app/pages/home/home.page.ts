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

interface HomeMlProblem {
  readonly id: string;
  readonly title: string;
  readonly recommendedAlgorithm: string;
  readonly objective: string;
  readonly rationale: ReadonlyArray<string>;
  readonly comparison: ReadonlyArray<MlAlgorithmComparisonRow>;
  readonly trainedMetrics: ReadonlyArray<{ readonly label: string; readonly value: string }>;
  readonly bestPracticesApplied: ReadonlyArray<string>;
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
      recommendedAlgorithm: 'CV-weighted ensemble: GradientBoostingRegressor + RandomForestRegressor (sklearn)',
      objective: 'Predict the next-period plant-level shortage rate (target = shortage_rate) from rolling demand, on-hand, lead-time, and lagged shortage signals to give SPMs a forward signal before material shortages impact production.',
      rationale: [
        'Production pipeline (fabric/notebooks/01_forecasting_pipeline.ipynb) trains both a GradientBoostingRegressor and a RandomForestRegressor independently, then blends them using weights derived from each model’s holdout CV-MAE (so the better learner gets the higher weight).',
        'GradientBoosting captures sequential lag interactions (lag_1_rate, lag_7_rate, rolling windows) while RandomForest stabilizes variance on noisy customer plants — the blend reduces overfit on the small 28/7 train/test window.',
        'Validated against the loaded customer dataset (28 train / 7 test rows, 12 engineered features) — reported in fabric/output/model_artifacts/training_metrics.json after the latest OneLake refresh.'
      ],
      trainedMetrics: [
        { label: 'MAE (holdout)', value: '0.175' },
        { label: 'RMSE (holdout)', value: '0.282' },
        { label: 'R² (holdout)', value: '0.350' },
        { label: 'Ensemble weights', value: 'GB 0.48 / RF 0.52' },
        { label: 'Top features', value: 'rolling_7_rate, mean_lead_time, rolling_14_rate, day_of_week' }
      ],
      bestPracticesApplied: [
        'time_series_cross_validation',
        'ensemble_weighting_using_cv_error',
        'grid_search_hyperparameter_tuning',
        'holdout_validation_on_latest_window',
        'pipeline_caching_for_reused_preprocessing',
        'rare_category_bucketing',
        'missing_value_imputation'
      ],
      comparison: [
        {
          algorithmFamily: 'CV-weighted ensemble (GradientBoostingRegressor + RandomForestRegressor)',
          useCaseFit: 'Tabular plant-level forecasting with rolling + lag features',
          pros: 'CV-weighted blend reduces variance on small windows; ensemble weights from training_metrics.json (GB 0.48 / RF 0.52)',
          cons: 'Lower native temporal interpretability than pure statistical time-series models',
          selectionNote: 'Chosen — currently deployed in 01_forecasting_pipeline notebook',
          chosen: true
        },
        {
          algorithmFamily: 'ARIMA/SARIMA/SARIMAX',
          useCaseFit: 'Classical univariate or seasonal forecasting baselines',
          pros: 'Interpretable trend and seasonality diagnostics',
          cons: 'Less scalable for heterogeneous panel data and rich exogenous feature sets',
          selectionNote: 'Kept as benchmark families for segmented plants'
        },
        {
          algorithmFamily: 'STL decomposition + residual model',
          useCaseFit: 'Decomposition-first business interpretation',
          pros: 'Clear separation of trend and seasonal components for planner explainability',
          cons: 'Decomposition alone is not a complete predictive model',
          selectionNote: 'Best used as diagnostics or preprocessing'
        },
        {
          algorithmFamily: 'Prophet / Holt-Winters',
          useCaseFit: 'Calendar-heavy business forecasting baselines',
          pros: 'Fast setup and interpretable seasonal trend behavior',
          cons: 'Can underfit complex non-linear multi-driver shortages',
          selectionNote: 'Useful comparison baselines for reporting'
        }
      ]
    },
    {
      id: 'classification',
      title: 'Problem 2: Risk classification (risk_binary + risk_severity)',
      recommendedAlgorithm: 'Dual class-weight-balanced RandomForestClassifier (binary + 4-class severity)',
      objective: 'Score every open shortage with (a) a binary P(high-risk) probability and (b) a 4-class severity label (low/medium/high/critical). Outputs land in dbo.pred_shortage_risk and feed the cockpit + at-risk parts views.',
      rationale: [
        'Two separate RandomForestClassifier models are trained in fabric/notebooks/02_risk_classification_pipeline.ipynb — the binary head produces calibrated P(critical-or-high), the severity head gives the operational class label.',
        'Both heads use class_weight="balanced" and grid-searched hyperparameters (n_estimators 180–340, varied max_features/min_samples_leaf) to handle the imbalanced customer dataset (18 positive vs 2 negative in the binary holdout, 4-class severity skewed toward "high").',
        'Brier score is reported alongside accuracy to monitor probability calibration; topFeatureImportance is persisted into training_metrics.json so the Feature Engineering page can surface drivers (event_day_of_week, lead_time_days, gap_qty).'
      ],
      trainedMetrics: [
        { label: 'Binary accuracy / F1', value: '0.90 / 0.95' },
        { label: 'Binary Brier score', value: '0.109' },
        { label: 'Severity accuracy / F1-weighted', value: '0.55 / 0.40' },
        { label: 'Train / test split', value: '80 / 20 rows (binary), 80 / 20 rows (severity)' },
        { label: 'Top features', value: 'event_day_of_week, lead_time_days, event_week_of_year, gap_qty, demand_qty' }
      ],
      bestPracticesApplied: [
        'grid_search_hyperparameter_tuning',
        'class_weight_balancing',
        'holdout_validation',
        'probability_calibration_check_via_brier_score',
        'top_feature_importance_reporting',
        'pipeline_caching_for_reused_preprocessing',
        'rare_category_bucketing',
        'missing_value_imputation'
      ],
      comparison: [
        {
          algorithmFamily: 'Dual RandomForestClassifier (risk_binary + risk_severity)',
          useCaseFit: 'Mixed-type risk prediction with class imbalance',
          pros: 'Class-weight balancing + grid search produced 0.95 F1 on binary head; explainable feature importance for governance',
          cons: 'Severity head currently 0.55 accuracy on the small loaded customer holdout — needs more rows to lift macro-F1',
          selectionNote: 'Chosen — currently deployed in 02_risk_classification_pipeline notebook',
          chosen: true
        },
        {
          algorithmFamily: 'Logistic regression / multinomial logistic',
          useCaseFit: 'Linear decision surfaces and transparent baselines',
          pros: 'Fast, compact, and highly interpretable coefficients',
          cons: 'Underfits without advanced non-linear feature engineering',
          selectionNote: 'Governance baseline model'
        },
        {
          algorithmFamily: 'XGBoost / LightGBM / CatBoost',
          useCaseFit: 'Large tabular datasets with complex interactions',
          pros: 'Often high predictive lift for tabular workloads',
          cons: 'Broader hyperparameter complexity and dependency governance overhead',
          selectionNote: 'Upgrade path when optimizing for predictive lift'
        },
        {
          algorithmFamily: 'SVM / MLP classifier',
          useCaseFit: 'High-dimensional feature space experiments',
          pros: 'Can capture non-linear boundaries under curated settings',
          cons: 'More tuning effort and lower explainability for business review',
          selectionNote: 'Targeted experimentation only'
        }
      ]
    },
    {
      id: 'recommendation',
      title: 'Problem 3: Prescriptive recommendation ranking (recommender_policy + recommender_outcome)',
      recommendedAlgorithm: 'Two-model decomposition: RandomForestClassifier policy (4-class path) + RandomForestClassifier outcome (binary success)',
      objective: 'Recommend one of 4 mitigation paths per open shortage and attach a calibrated success probability. Outputs land in dbo.pred_action_recommendation and drive the AI Action Queue.',
      rationale: [
        'Policy model (fabric/notebooks/03_action_recommender_pipeline.ipynb) is a 4-class RandomForestClassifier predicting the recommended Path (A: Expedite supplier allocation, B: Pull regional buffer stock, C: Re-sequence production, D: Monitor only) from severity, shortage_probability, and operational features.',
        'Outcome model is a separate binary RandomForestClassifier estimating P(success) conditional on the recommended path; Brier score is monitored to keep the probability calibrated for SPM trust.',
        'On the loaded customer dataset, the policy head distributes recommendations across 4 paths (A:57, C:19, B:13, D:11) — visible in the AI Action Queue — and SPM approvals/rejections are written back to feed continuous retraining.'
      ],
      trainedMetrics: [
        { label: 'Policy accuracy / F1-weighted', value: '1.00 / 1.00 (small holdout, 20 rows)' },
        { label: 'Outcome accuracy', value: '0.65' },
        { label: 'Outcome Brier score', value: '0.243' },
        { label: 'Path classes', value: 'Path A / Path B / Path C / Path D' },
        { label: 'Top policy features', value: 'shortage_probability, severity_high, severity_medium, severity_critical, severity_low' }
      ],
      bestPracticesApplied: [
        'two_model_decomposition_policy_plus_outcome',
        'class_weight_balancing',
        'grid_search_hyperparameter_tuning',
        'holdout_validation',
        'probability_calibration_check_via_brier_score',
        'top_feature_importance_reporting',
        'feedback_loop_writeback_for_retraining'
      ],
      comparison: [
        {
          algorithmFamily: 'Two-model decomposition (recommender_policy + recommender_outcome, both RandomForest)',
          useCaseFit: 'Human-in-loop action recommendation with explainable components',
          pros: 'Explicit action likelihood and success confidence; SPM approvals flow back into retraining',
          cons: 'Outcome head still at 0.65 accuracy on the loaded customer holdout — will improve as feedback accumulates',
          selectionNote: 'Chosen — currently deployed in 03_action_recommender_pipeline notebook',
          chosen: true
        },
        {
          algorithmFamily: 'Contextual bandits / reinforcement learning',
          useCaseFit: 'Online adaptive policy optimization',
          pros: 'Improves long-run performance through exploration and exploitation',
          cons: 'Higher safety and governance complexity due to exploration risk',
          selectionNote: 'Future-state maturity path'
        },
        {
          algorithmFamily: 'Causal uplift / treatment effect modeling',
          useCaseFit: 'Incremental impact estimation of interventions',
          pros: 'Closer to causal action effectiveness estimates',
          cons: 'Counterfactual data and assumptions increase implementation risk',
          selectionNote: 'High-value when intervention science matures'
        },
        {
          algorithmFamily: 'Learning-to-rank / OR constrained optimization',
          useCaseFit: 'Top-k ranking with explicit business constraints',
          pros: 'Optimizes ranking quality and enforces capacity or cost rules',
          cons: 'Needs richer labels, solver orchestration, and additional governance',
          selectionNote: 'Strong post-ranking enhancement layer'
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
