import { Routes } from '@angular/router';

export const routes: Routes = [
  {
    path: '',
    redirectTo: 'dashboard',
    pathMatch: 'full'
  },
  {
    path: 'dashboard',
    loadComponent: () =>
      import('./pages/dashboard/dashboard.page').then((module) => module.DashboardPage)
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
  }
];
