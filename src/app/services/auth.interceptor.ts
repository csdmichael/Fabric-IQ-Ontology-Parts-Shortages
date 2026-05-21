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
 *   - on 403 with the structured "user_not_allowed" detail emitted by api/auth.py
 *     (App-Owner allow-list block), navigates to /access-denied with the
 *     contact email so the user gets a clear next step.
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
      if (err instanceof HttpErrorResponse && isApiRequest && !isPublicAuthRoute) {
        if (err.status === 401) {
          auth.rememberReturnUrl(router.url);
          auth.logout(true);
        } else if (err.status === 403) {
          const detail = readUserNotAllowedDetail(err);
          if (detail) {
            const params = new URLSearchParams();
            if (detail.email) params.set('email', detail.email);
            if (detail.contactEmail) params.set('contact', detail.contactEmail);
            router.navigateByUrl(`/access-denied?${params.toString()}`);
          }
        }
      }
      return throwError(() => err);
    })
  );
};

interface UserNotAllowedDetail {
  code: string;
  message?: string;
  contactEmail?: string;
  email?: string;
}

function readUserNotAllowedDetail(err: HttpErrorResponse): UserNotAllowedDetail | null {
  const body = err.error;
  if (!body) {
    return null;
  }
  // FastAPI HTTPException wraps the detail under `detail`.
  const detail = (body as { detail?: unknown }).detail ?? body;
  if (detail && typeof detail === 'object' && (detail as UserNotAllowedDetail).code === 'user_not_allowed') {
    return detail as UserNotAllowedDetail;
  }
  return null;
}
