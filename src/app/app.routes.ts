import { Route, Routes } from '@angular/router';
import { authGuard } from './guards/auth.guard';
import { requireSections } from './guards/role.guard';
import { SiteSection } from './services/user-management.service';

type PageKey =
  | 'home'
  | 'daily-brief'
  | 'shortages-cockpit'
  | 'shortages-top-at-risk'
  | 'shortages-by-severity'
  | 'shortages-action-queue'
  | 'shortages-by-plant'
  | 'shortages-supplier-health'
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
  | 'powerbi-dashboards'
  | 'powerbi-predictions'
  | 'powerbi-feedback'
  | 'onelake-tables'
  | 'data-explorer'
  | 'cosmos-tables'
  | 'ontology-explorer'
  | 'prompts'
  | 'packaging'
  | 'fabric-data-agent'
  | 'recommendation-copilot'
  | 'ontology-graph-queries'
  | 'ontology-data-queries'
  | 'admin-users'
  | 'admin-login-audit';

const pageLoaders: Record<PageKey, NonNullable<Route['loadComponent']>> = {
  home: () => import('./pages/home/home.page').then((module) => module.HomePage),
  'daily-brief': () =>
    import('./pages/daily-brief/daily-brief.page').then((module) => module.DailyBriefPage),
  'shortages-cockpit': () =>
    import('./pages/shortages-cockpit/shortages-cockpit.page').then((module) => module.ShortagesCockpitPage),
  'shortages-top-at-risk': () =>
    import('./pages/shortages-top-at-risk/shortages-top-at-risk.page').then((module) => module.ShortagesTopAtRiskPage),
  'shortages-by-severity': () =>
    import('./pages/shortages-by-severity/shortages-by-severity.page').then((module) => module.ShortagesBySeverityPage),
  'shortages-action-queue': () =>
    import('./pages/shortages-action-queue/shortages-action-queue.page').then((module) => module.ShortagesActionQueuePage),
  'shortages-by-plant': () =>
    import('./pages/shortages-by-plant/shortages-by-plant.page').then((module) => module.ShortagesByPlantPage),
  'shortages-supplier-health': () =>
    import('./pages/shortages-supplier-health/shortages-supplier-health.page').then((module) => module.ShortagesSupplierHealthPage),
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
  'powerbi-dashboards': () =>
    import('./pages/powerbi-dashboards/powerbi-dashboards.page').then((module) => module.PowerBiDashboardsPage),
  'powerbi-predictions': () =>
    import('./pages/powerbi-predictions/powerbi-predictions.page').then((module) => module.PowerBiPredictionsPage),
  'powerbi-feedback': () =>
    import('./pages/powerbi-feedback/powerbi-feedback.page').then((module) => module.PowerBiFeedbackPage),
  'onelake-tables': () =>
    import('./pages/data-sources/onelake-tables.page').then((module) => module.OneLakeTablesPage),
  'data-explorer': () =>
    import('./pages/data-explorer/data-explorer.page').then((module) => module.DataExplorerPage),
  'cosmos-tables': () =>
    import('./pages/data-sources/cosmos-tables.page').then((module) => module.CosmosTablesPage),
  'ontology-explorer': () =>
    import('./pages/data-sources/ontology-explorer.page').then((module) => module.OntologyExplorerPage),
  prompts: () => import('./pages/prompts/prompts.page').then((module) => module.PromptsPage),
  packaging: () => import('./pages/packaging/packaging.page').then((module) => module.PackagingPage),
  'fabric-data-agent': () =>
    import('./pages/fabric-data-agent/fabric-data-agent.page').then((module) => module.FabricDataAgentPage),
  'recommendation-copilot': () =>
    import('./pages/recommendation-copilot/recommendation-copilot.page').then((module) => module.RecommendationCopilotPage),
  'ontology-graph-queries': () =>
    import('./pages/ontology-graph-queries/ontology-graph-queries.page').then((module) => module.OntologyGraphQueriesPage),
  'ontology-data-queries': () =>
    import('./pages/ontology-data-queries/ontology-data-queries.page').then((module) => module.OntologyDataQueriesPage),
  'admin-users': () =>
    import('./pages/admin-users/admin-users.page').then((module) => module.AdminUsersPage),
  'admin-login-audit': () =>
    import('./pages/admin-login-audit/admin-login-audit.page').then(
      (module) => module.AdminLoginAuditPage
    )
};

const createRoute = (path: string, page: PageKey, ...sections: SiteSection[]): Route => ({
  path,
  loadComponent: pageLoaders[page],
  canActivate: sections.length > 0 ? [authGuard, requireSections(...sections)] : [authGuard]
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
    path: 'access-denied',
    loadComponent: () =>
      import('./pages/access-denied/access-denied.page').then((m) => m.AccessDeniedPageComponent)
  },
  {
    path: 'showcase',
    loadComponent: () =>
      import('./pages/showcase/showcase.page').then((module) => module.ShowcasePage)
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
  createRoute('daily-brief', 'daily-brief', 'business'),
  createRoute('shortages-cockpit', 'shortages-cockpit', 'business'),
  createRoute('shortages-top-at-risk', 'shortages-top-at-risk', 'business'),
  createRoute('shortages-by-severity', 'shortages-by-severity', 'business'),
  createRoute('shortages-action-queue', 'shortages-action-queue', 'business'),
  createRoute('shortages-by-plant', 'shortages-by-plant', 'business'),
  createRoute('shortages-supplier-health', 'shortages-supplier-health', 'business'),
  createRoute('powerbi-reports', 'powerbi-reports', 'business'),
  createRoute('powerbi-dashboards', 'powerbi-dashboards', 'business'),
  createRoute('powerbi-predictions', 'powerbi-predictions', 'business'),
  createRoute('powerbi-feedback', 'powerbi-feedback', 'business'),
  createRoute('ai-agents', 'ai-agents', 'business'),
  createRoute('fabric-data-agent', 'fabric-data-agent', 'business'),
  createRoute('recommendation-copilot', 'recommendation-copilot', 'business'),
  createRoute('ontology-graph-queries', 'ontology-graph-queries', 'business'),
  createRoute('ontology-data-queries', 'ontology-data-queries', 'business'),
  createRoute('prompts', 'prompts', 'docs'),
  createRoute('docs/home', 'home', 'docs'),
  createRoute('docs/data-sources/ontology-explorer', 'ontology-explorer', 'docs'),
  createRoute('admin/data-ingestion', 'data-ingestion', 'admin'),
  createRoute('admin/feature-engineering', 'feature-engineering', 'admin'),
  createRoute('admin/model-training', 'model-training', 'admin'),
  createRoute('admin/ml-performance', 'ml-performance', 'admin'),
  createRoute('admin/predictions-insights', 'predictions-insights', 'admin'),
  createRoute('admin/agent-orchestration', 'agent-orchestration', 'admin'),
  createRoute('admin/packaging', 'packaging', 'admin'),
  createRoute('admin/visualization-layer', 'visualization-layer', 'admin'),
  createRoute('admin/feedback-learning', 'feedback-learning', 'admin'),
  createRoute('admin/users', 'admin-users', 'admin', 'users_admin'),
  createRoute('admin/login-audit', 'admin-login-audit', 'admin', 'users_admin'),
  createRoute('admin/onelake-tables', 'onelake-tables', 'admin'),
  createRoute('admin/data-explorer', 'data-explorer', 'admin'),
  createRoute('admin/cosmos-tables', 'cosmos-tables', 'cosmos_admin'),
  {
    path: 'home',
    redirectTo: 'docs/home',
    pathMatch: 'full'
  },
  // Legacy URLs from when these tables lived under System Design & Documentation.
  // Both pages now sit under Admin Operations only; redirect any bookmarks.
  {
    path: 'data-sources/onelake-tables',
    redirectTo: 'admin/onelake-tables',
    pathMatch: 'full'
  },
  {
    path: 'docs/data-sources/onelake-tables',
    redirectTo: 'admin/onelake-tables',
    pathMatch: 'full'
  },
  {
    path: 'docs/data-sources/cosmos-tables',
    redirectTo: 'admin/cosmos-tables',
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
