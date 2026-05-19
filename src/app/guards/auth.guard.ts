import { CanActivateFn, Router, UrlTree } from '@angular/router';
import { inject } from '@angular/core';

import { AppConfigService } from '../services/app-config.service';
import { AuthService } from '../services/auth.service';

/**
 * Functional route guard. Allows access when:
 *   - auth is disabled in app-config.json (auth.enabled === false)
 *   - the user already has a non-expired session
 * Otherwise stores the attempted URL and redirects to /login.
 */
export const authGuard: CanActivateFn = (_route, state): boolean | UrlTree => {
  const auth = inject(AuthService);
  const router = inject(Router);
  const configService = inject(AppConfigService);
  const authConfig = configService.runtimeConfig.auth;

  if (!authConfig?.enabled) {
    return true;
  }
  if (auth.isAuthenticated()) {
    return true;
  }
  auth.rememberReturnUrl(state.url);
  return router.createUrlTree(['/login']);
};
