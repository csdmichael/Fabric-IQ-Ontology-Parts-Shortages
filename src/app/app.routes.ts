import { Routes } from '@angular/router';

export const routes: Routes = [
  {
    path: '',
    redirectTo: 'shortages-cockpit',
    pathMatch: 'full'
  },
  {
    path: 'shortages-cockpit',
    loadComponent: () =>
      import('./pages/shortages-cockpit/shortages-cockpit.page').then((module) => module.ShortagesCockpitPage)
  },
  {
    path: 'powerbi-reports',
    loadComponent: () =>
      import('./pages/powerbi-reports/powerbi-reports.page').then((module) => module.PowerBiReportsPage)
  },
  {
    path: 'ai-agents',
    loadComponent: () =>
      import('./pages/ai-agents/ai-agents.page').then((module) => module.AiAgentsPage)
  },
  {
    path: 'prompts',
    loadComponent: () =>
      import('./pages/prompts/prompts.page').then((module) => module.PromptsPage)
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
  },
  {
    path: 'docs',
    redirectTo: 'docs/home',
    pathMatch: 'full'
  },
  {
    path: 'docs/home',
    loadComponent: () =>
      import('./pages/home/home.page').then((module) => module.HomePage)
  },
  {
    path: 'docs/data-sources/ontology-explorer',
    loadComponent: () =>
      import('./pages/data-sources/ontology-explorer.page').then((module) => module.OntologyExplorerPage)
  },
  {
    path: 'admin',
    redirectTo: 'admin/data-ingestion',
    pathMatch: 'full'
  },
  {
    path: 'admin/data-sources/onelake-tables',
    loadComponent: () =>
      import('./pages/data-sources/onelake-tables.page').then((module) => module.OneLakeTablesPage)
  },
  {
    path: 'admin/data-ingestion',
    loadComponent: () =>
      import('./pages/data-ingestion/data-ingestion.page').then((module) => module.DataIngestionPage)
  },
  {
    path: 'admin/feature-engineering',
    loadComponent: () =>
      import('./pages/feature-engineering/feature-engineering.page').then((module) => module.FeatureEngineeringPage)
  },
  {
    path: 'admin/model-training',
    loadComponent: () =>
      import('./pages/model-training/model-training.page').then((module) => module.ModelTrainingPage)
  },
  {
    path: 'admin/ml-performance',
    loadComponent: () =>
      import('./pages/ml-performance/ml-performance.page').then((module) => module.MlPerformancePage)
  },
  {
    path: 'admin/predictions-insights',
    loadComponent: () =>
      import('./pages/predictions-insights/predictions-insights.page').then((module) => module.PredictionsInsightsPage)
  },
  {
    path: 'admin/agent-orchestration',
    loadComponent: () =>
      import('./pages/agent-orchestration/agent-orchestration.page').then((module) => module.AgentOrchestrationPage)
  },
  {
    path: 'admin/packaging',
    loadComponent: () =>
      import('./pages/packaging/packaging.page').then((module) => module.PackagingPage)
  },
  {
    path: 'admin/visualization-layer',
    loadComponent: () =>
      import('./pages/visualization-layer/visualization-layer.page').then((module) => module.VisualizationLayerPage)
  },
  {
    path: 'admin/feedback-learning',
    loadComponent: () =>
      import('./pages/feedback-learning/feedback-learning.page').then((module) => module.FeedbackLearningPage)
  },
  {
    path: 'home',
    redirectTo: 'docs/home',
    pathMatch: 'full'
  },
  {
    path: 'data-sources/ontology-explorer',
    redirectTo: 'docs/data-sources/ontology-explorer',
    pathMatch: 'full'
  },
  {
    path: 'data-sources/onelake-tables',
    redirectTo: 'admin/data-sources/onelake-tables',
    pathMatch: 'full'
  },
  {
    path: 'data-ingestion',
    redirectTo: 'admin/data-ingestion',
    pathMatch: 'full'
  },
  {
    path: 'feature-engineering',
    redirectTo: 'admin/feature-engineering',
    pathMatch: 'full'
  },
  {
    path: 'model-training',
    redirectTo: 'admin/model-training',
    pathMatch: 'full'
  },
  {
    path: 'ml-performance',
    redirectTo: 'admin/ml-performance',
    pathMatch: 'full'
  },
  {
    path: 'predictions-insights',
    redirectTo: 'admin/predictions-insights',
    pathMatch: 'full'
  },
  {
    path: 'agent-orchestration',
    redirectTo: 'admin/agent-orchestration',
    pathMatch: 'full'
  },
  {
    path: 'packaging',
    redirectTo: 'admin/packaging',
    pathMatch: 'full'
  },
  {
    path: 'visualization-layer',
    redirectTo: 'admin/visualization-layer',
    pathMatch: 'full'
  },
  {
    path: 'feedback-learning',
    redirectTo: 'admin/feedback-learning',
    pathMatch: 'full'
  },
  {
    path: '**',
    redirectTo: 'shortages-cockpit',
    pathMatch: 'full'
  }
];
