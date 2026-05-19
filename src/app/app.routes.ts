import { Route, Routes } from '@angular/router';
import { authGuard } from './guards/auth.guard';

type PageKey =
  | 'home'
  | 'shortages-cockpit'
  | 'data-ingestion'
  | 'feature-engineering'
  | 'model-training'
  | 'ml-performance'
  | 'predictions-insights'
  | 'agent-orchestration'
  | 'ai-agents'
  | 'visualization-layer'
  | 'feedback-learning'
  | 'powerbi-reports'
  | 'onelake-tables'
  | 'ontology-explorer'
  | 'prompts'
  | 'packaging'
  | 'fabric-data-agent'
  | 'recommendation-copilot';

const pageLoaders: Record<PageKey, NonNullable<Route['loadComponent']>> = {
  home: () => import('./pages/home/home.page').then((module) => module.HomePage),
  'shortages-cockpit': () =>
    import('./pages/shortages-cockpit/shortages-cockpit.page').then((module) => module.ShortagesCockpitPage),
  'data-ingestion': () =>
    import('./pages/data-ingestion/data-ingestion.page').then((module) => module.DataIngestionPage),
  'feature-engineering': () =>
    import('./pages/feature-engineering/feature-engineering.page').then((module) => module.FeatureEngineeringPage),
  'model-training': () =>
    import('./pages/model-training/model-training.page').then((module) => module.ModelTrainingPage),
  'ml-performance': () =>
    import('./pages/ml-performance/ml-performance.page').then((module) => module.MlPerformancePage),
  'predictions-insights': () =>
    import('./pages/predictions-insights/predictions-insights.page').then((module) => module.PredictionsInsightsPage),
  'agent-orchestration': () =>
    import('./pages/agent-orchestration/agent-orchestration.page').then((module) => module.AgentOrchestrationPage),
  'ai-agents': () => import('./pages/ai-agents/ai-agents.page').then((module) => module.AiAgentsPage),
  'visualization-layer': () =>
    import('./pages/visualization-layer/visualization-layer.page').then((module) => module.VisualizationLayerPage),
  'feedback-learning': () =>
    import('./pages/feedback-learning/feedback-learning.page').then((module) => module.FeedbackLearningPage),
  'powerbi-reports': () =>
    import('./pages/powerbi-reports/powerbi-reports.page').then((module) => module.PowerBiReportsPage),
  'onelake-tables': () =>
    import('./pages/data-sources/onelake-tables.page').then((module) => module.OneLakeTablesPage),
  'ontology-explorer': () =>
    import('./pages/data-sources/ontology-explorer.page').then((module) => module.OntologyExplorerPage),
  prompts: () => import('./pages/prompts/prompts.page').then((module) => module.PromptsPage),
  packaging: () => import('./pages/packaging/packaging.page').then((module) => module.PackagingPage),
  'fabric-data-agent': () =>
    import('./pages/fabric-data-agent/fabric-data-agent.page').then((module) => module.FabricDataAgentPage),
  'recommendation-copilot': () =>
    import('./pages/recommendation-copilot/recommendation-copilot.page').then((module) => module.RecommendationCopilotPage)
};

const createRoute = (path: string, page: PageKey): Route => ({
  path,
  loadComponent: pageLoaders[page],
  canActivate: [authGuard]
});

export const routes: Routes = [
  {
    path: 'login',
    loadComponent: () => import('./pages/login/login.page').then((m) => m.LoginPageComponent)
  },
  {
    path: 'auth/callback',
    loadComponent: () => import('./pages/login/auth-callback.page').then((m) => m.AuthCallbackPageComponent)
  },
  {
    path: '',
    redirectTo: 'shortages-cockpit',
    pathMatch: 'full'
  },
  {
    path: 'docs',
    redirectTo: 'docs/home',
    pathMatch: 'full'
  },
  {
    path: 'admin',
    redirectTo: 'admin/data-ingestion',
    pathMatch: 'full'
  },
  createRoute('shortages-cockpit', 'shortages-cockpit'),
  createRoute('powerbi-reports', 'powerbi-reports'),
  createRoute('ai-agents', 'ai-agents'),
  createRoute('fabric-data-agent', 'fabric-data-agent'),
  createRoute('recommendation-copilot', 'recommendation-copilot'),
  createRoute('prompts', 'prompts'),
  createRoute('docs/home', 'home'),
  createRoute('docs/data-sources/onelake-tables', 'onelake-tables'),
  createRoute('docs/data-sources/ontology-explorer', 'ontology-explorer'),
  createRoute('admin/data-ingestion', 'data-ingestion'),
  createRoute('admin/feature-engineering', 'feature-engineering'),
  createRoute('admin/model-training', 'model-training'),
  createRoute('admin/ml-performance', 'ml-performance'),
  createRoute('admin/predictions-insights', 'predictions-insights'),
  createRoute('admin/agent-orchestration', 'agent-orchestration'),
  createRoute('admin/packaging', 'packaging'),
  createRoute('admin/visualization-layer', 'visualization-layer'),
  createRoute('admin/feedback-learning', 'feedback-learning'),
  {
    path: 'home',
    redirectTo: 'docs/home',
    pathMatch: 'full'
  },
  {
    path: 'data-sources/onelake-tables',
    redirectTo: 'docs/data-sources/onelake-tables',
    pathMatch: 'full'
  },
  {
    path: 'data-sources/ontology-explorer',
    redirectTo: 'docs/data-sources/ontology-explorer',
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
    redirectTo: 'shortages-cockpit'
  }
];
