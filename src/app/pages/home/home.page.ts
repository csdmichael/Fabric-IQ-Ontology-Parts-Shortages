import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject } from '@angular/core';
import {
  IonBadge,
  IonAccordion,
  IonAccordionGroup,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonContent,
  IonGrid,
  IonCol,
  IonRow,
  IonModal,
  IonItem,
  IonLabel,
  IonSegment,
  IonSegmentButton
} from '@ionic/angular/standalone';
import { DataflowStep, IntegrationDataService } from '../../services/integration-data.service';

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
    IonCardHeader,
    IonCardTitle,
    IonCardContent,
    IonAccordionGroup,
    IonAccordion,
    IonItem,
    IonLabel,
    IonSegment,
    IonSegmentButton
  ],
  templateUrl: './home.page.html',
  styleUrl: './home.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class HomePage implements OnInit {
  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);

  protected activeTab: HomeTab = 'architecture';
  protected isArchitectureZoomOpen = false;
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
      title: 'Problem 1: Forecasting next-horizon shortage rate',
      recommendedAlgorithm: 'Weighted ensemble (GradientBoostingRegressor + RandomForestRegressor)',
      objective: 'Predict the next-period shortage rate from plant, supplier, and material context using non-linear interactions.',
      rationale: [
        'Ensemble blending improves robustness by combining complementary bias-variance behavior across boosted trees and forests.',
        'Time-aware validation using TimeSeriesSplit reduces leakage for horizon-based forecasting decisions.'
      ],
      comparison: [
        {
          algorithmFamily: 'Weighted ensemble (GradientBoostingRegressor + RandomForestRegressor)',
          useCaseFit: 'Tabular, multi-driver shortage forecasting with non-linear effects',
          pros: 'Strong flexibility and robust blended performance across engineered operational features',
          cons: 'Lower native temporal interpretability than pure statistical time-series models',
          selectionNote: 'Best fit for mixed operational and planner features',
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
      title: 'Problem 2: Risk classification (binary + severity)',
      recommendedAlgorithm: 'Dual RandomForestClassifier models',
      objective: 'Classify shortage occurrence and severity class with calibrated probabilities and robust feature handling.',
      rationale: [
        'Random forests handle mixed feature types and noisy operational signals with stable performance.',
        'Class weighting and feature-importance outputs align to enterprise risk governance needs.'
      ],
      comparison: [
        {
          algorithmFamily: 'Dual RandomForestClassifier (binary + severity)',
          useCaseFit: 'Mixed-type risk prediction with class imbalance',
          pros: 'Stable non-linear performance with explainable feature importance and class-weight support',
          cons: 'Can be heavier than linear baselines for latency-sensitive workloads',
          selectionNote: 'Balanced model quality and interpretability for operations',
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
      title: 'Problem 3: Prescriptive recommendation ranking',
      recommendedAlgorithm: 'Two-model decomposition (policy propensity + calibrated outcome success)',
      objective: 'Rank mitigation actions using a composite score that multiplies action propensity by expected success.',
      rationale: [
        'Separating policy and outcome models improves explainability and allows calibrated probability governance.',
        'Scoring aligns with business weighting for success, time-to-impact, and cost fitness.'
      ],
      comparison: [
        {
          algorithmFamily: 'Two-model decomposition (policy + outcome)',
          useCaseFit: 'Human-in-loop action recommendation with explainable components',
          pros: 'Explicit action likelihood and success confidence for auditable approvals',
          cons: 'Requires calibration and maintenance across two linked models',
          selectionNote: 'Best fit for SPM decision governance',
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
  protected readonly applicationLinks: ReadonlyArray<ApplicationLink> = [
    {
      title: 'Fabric Workspace',
      description: 'Open the Fabric IQ Parts Shortages workspace in Power BI/Fabric.',
      href: 'https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/list?ctid=b158173c-91f6-4f99-b5e9-aa9bcb463863&experience=power-bi'
    },
    {
      title: 'API Swagger Documentation',
      description: 'Open live FastAPI Swagger docs for shortages endpoints.',
      href: 'https://fabriciq-shortages-api-b3.azurewebsites.net/docs'
    },
    {
      title: 'GitHub README',
      description: 'Open repository README with architecture, workflows, and runbooks.',
      href: 'https://github.com/csdmichael/Fabric-IQ-Ontology-Parts-Shortages#readme'
    }
  ];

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

  async ngOnInit(): Promise<void> {
    this.dataflowSteps = await this.integrationService.getDataflowSteps();
  }
}
