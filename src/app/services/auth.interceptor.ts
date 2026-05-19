import { HttpInterceptorFn, HttpRequest, HttpHandlerFn, HttpErrorResponse } from '@angular/common/http';
import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, throwError } from 'rxjs';

import { AppConfigService } from './app-config.service';
import { AuthService } from './auth.service';

/**
 * Functional HTTP interceptor:
 *   - attaches the Bearer token to every API request when the user has a session
 *   - skips the public auth endpoints (/auth/otp/request, /auth/otp/verify, /auth/meta)
 *   - on 401 from the configured API, clears the session and redirects to /login
 */
export const authInterceptor: HttpInterceptorFn = (req: HttpRequest<unknown>, next: HttpHandlerFn) => {
  const auth = inject(AuthService);
  const router = inject(Router);
  const config = inject(AppConfigService).runtimeConfig.auth;
  const apiBase = (config?.apiBaseUrl ?? '').replace(/\/$/, '');

  const url = req.url;
  const isApiRequest = !!apiBase && (url.startsWith(apiBase) || url.startsWith('/'));
  const isPublicAuthRoute =
    url.includes('/auth/otp/request') ||
    url.includes('/auth/otp/verify') ||
    url.includes('/auth/meta') ||
    url.endsWith('/health');

  let outboundReq = req;
  if (isApiRequest && !isPublicAuthRoute) {
    const token = auth.accessToken;
    if (token) {
      outboundReq = req.clone({ setHeaders: { Authorization: `Bearer ${token}` } });
    }
  }

  return next(outboundReq).pipe(
    catchError((err: unknown) => {
      if (err instanceof HttpErrorResponse && err.status === 401 && isApiRequest && !isPublicAuthRoute) {
        auth.rememberReturnUrl(router.url);
        auth.logout(true);
      }
      return throwError(() => err);
    })
  );
};
