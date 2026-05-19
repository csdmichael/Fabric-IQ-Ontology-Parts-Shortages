import { CanActivateFn, Router, UrlTree } from '@angular/router';
import { inject } from '@angular/core';

import { AppConfigService } from '../services/app-config.service';
import { AuthService } from '../services/auth.service';
import { SiteSection, UserManagementService } from '../services/user-management.service';

/**
 * Returns a CanActivateFn that allows the route only when the signed-in user
 * has access to ALL of the provided sections. If the directory has not been
 * loaded yet, a best-effort refresh is attempted before deciding.
 *
 * When auth is disabled in runtime config the guard is a no-op (returns true).
 * When the user is signed in but lacks the section it redirects to the home
 * page they DO have access to (or /login if no role information is available).
 */
export const requireSections = (...required: ReadonlyArray<SiteSection>): CanActivateFn => {
  return async (_route, _state): Promise<boolean | UrlTree> => {
    const configService = inject(AppConfigService);
    const auth = inject(AuthService);
    const userMgmt = inject(UserManagementService);
    const router = inject(Router);

    const authConfig = configService.runtimeConfig.auth;
    if (!authConfig?.enabled) {
      return true;
    }
    if (!auth.isAuthenticated()) {
      return router.createUrlTree(['/login']);
    }

    let role = userMgmt.currentRole();
    if (!role) {
      role = await userMgmt.refreshCurrentRole();
    }

    const sections = role?.sections ?? [];
    const hasAll = required.every((section) => sections.includes(section));
    if (hasAll) {
      return true;
    }

    // Redirect to the first section the user CAN see.
    if (sections.includes('business')) {
      return router.createUrlTree(['/shortages-cockpit']);
    }
    if (sections.includes('docs')) {
      return router.createUrlTree(['/docs/home']);
    }
    if (sections.includes('admin')) {
      return router.createUrlTree(['/admin/data-ingestion']);
    }
    return router.createUrlTree(['/login']);
  };
};
