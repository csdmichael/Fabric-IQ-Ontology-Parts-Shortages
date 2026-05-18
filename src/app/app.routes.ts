import { Routes } from '@angular/router';

export const routes: Routes = [
  {
    path: '',
    redirectTo: 'home',
    pathMatch: 'full'
  },
  {
    path: 'home',
    loadComponent: () =>
      import('./pages/home/home.page').then((module) => module.HomePage)
  },
  {
    path: 'shortages-cockpit',
    loadComponent: () =>
      import('./pages/shortages-cockpit/shortages-cockpit.page').then((module) => module.ShortagesCockpitPage)
  },
  {
    path: 'data-ingestion',
    loadComponent: () =>
      import('./pages/data-ingestion/data-ingestion.page').then((module) => module.DataIngestionPage)
  },
  {
    path: 'feature-engineering',
    loadComponent: () =>
      import('./pages/feature-engineering/feature-engineering.page').then((module) => module.FeatureEngineeringPage)
  },
  {
    path: 'model-training',
    loadComponent: () =>
      import('./pages/model-training/model-training.page').then((module) => module.ModelTrainingPage)
  },
  {
    path: 'ml-performance',
    loadComponent: () =>
      import('./pages/ml-performance/ml-performance.page').then((module) => module.MlPerformancePage)
  },
  {
    path: 'predictions-insights',
    loadComponent: () =>
      import('./pages/predictions-insights/predictions-insights.page').then((module) => module.PredictionsInsightsPage)
  },
  {
    path: 'agent-orchestration',
    loadComponent: () =>
      import('./pages/agent-orchestration/agent-orchestration.page').then((module) => module.AgentOrchestrationPage)
  },
  {
    path: 'ai-agents',
    loadComponent: () =>
      import('./pages/ai-agents/ai-agents.page').then((module) => module.AiAgentsPage)
  },
  {
    path: 'visualization-layer',
    loadComponent: () =>
      import('./pages/visualization-layer/visualization-layer.page').then((module) => module.VisualizationLayerPage)
  },
  {
    path: 'feedback-learning',
    loadComponent: () =>
      import('./pages/feedback-learning/feedback-learning.page').then((module) => module.FeedbackLearningPage)
  },
  {
    path: 'powerbi-reports',
    loadComponent: () =>
      import('./pages/powerbi-reports/powerbi-reports.page').then((module) => module.PowerBiReportsPage)
  },
  {
    path: 'data-sources/onelake-tables',
    loadComponent: () =>
      import('./pages/data-sources/onelake-tables.page').then((module) => module.OneLakeTablesPage)
  },
  {
    path: 'data-sources/ontology-explorer',
    loadComponent: () =>
      import('./pages/data-sources/ontology-explorer.page').then((module) => module.OntologyExplorerPage)
  },
  {
    path: 'prompts',
    loadComponent: () =>
      import('./pages/prompts/prompts.page').then((module) => module.PromptsPage)
  },
  {
    path: 'packaging',
    loadComponent: () =>
      import('./pages/packaging/packaging.page').then((module) => module.PackagingPage)
  },
  {
    path: 'fabric-data-agent',
    loadComponent: () =>
      import('./pages/fabric-data-agent/fabric-data-agent.page').then((module) => module.FabricDataAgentPage)
  },
  {
    path: 'recommendation-copilot',
    loadComponent: () =>
      import('./pages/recommendation-copilot/recommendation-copilot.page').then((module) => module.RecommendationCopilotPage)
  }
];
