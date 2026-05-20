/**
 * Fabric IQ UI host (Node.js / Express).
 *
 * Responsibilities:
 *   1. Serve the compiled Angular SPA from dist/<app>/browser as static files.
 *   2. Proxy /api/* to the backend FastAPI service. When the API is behind a
 *      private endpoint, this proxy bridges the public-facing UI to the
 *      private API via App Service Regional VNet Integration.
 *   3. Fall back to index.html for unknown routes so Angular's client router
 *      can handle deep links.
 *
 * Environment variables:
 *   PORT                  Port to bind (App Service sets this automatically).
 *   API_PRIVATE_FQDN      Full URL of the API (e.g. https://fabriciq-shortages-api-b3.privatelink.azurewebsites.net
 *                         or https://fabriciq-shortages-api-b3.azurewebsites.net before private endpoint).
 *   STATIC_DIR            Optional override for the static directory. Defaults
 *                         to the standard Angular dist path.
 *
 * No Microsoft 365 secrets or Cosmos credentials are read here — this process
 * only serves static files and forwards JSON requests.
 */

const path = require('path');
const fs = require('fs');
const express = require('express');
const { createProxyMiddleware } = require('http-proxy-middleware');

const PORT = parseInt(process.env.PORT || '8080', 10);

// Resolve the proxy target and validate it. We have repeatedly hit cases where
// CI accidentally sets API_PRIVATE_FQDN to the literal string "-" (used as a
// placeholder when the GitHub secret is unset) or to a bare hostname without a
// scheme. http-proxy-middleware crashes deep in requires-port with a cryptic
// "Cannot read properties of null (reading 'split')" when the target lacks a
// valid http(s)://host. Treat such values as "no proxy configured" so the SPA
// still loads and we surface a clean 502 instead of a 500 stack trace.
function resolveApiTarget() {
  const raw = (process.env.API_PRIVATE_FQDN || process.env.API_BASE_URL || '').trim();
  if (!raw || raw === '-' || raw === 'null' || raw === 'undefined') {
    return '';
  }
  try {
    const u = new URL(raw);
    if (!/^https?:$/.test(u.protocol) || !u.host) {
      console.warn(`[fabriciq-ui] WARNING: API target "${raw}" has no usable host/scheme — ignoring.`);
      return '';
    }
    return raw.replace(/\/$/, '');
  } catch (err) {
    console.warn(`[fabriciq-ui] WARNING: API target "${raw}" is not a valid URL (${err.message}) — ignoring.`);
    return '';
  }
}

const API_TARGET = resolveApiTarget();

// Resolve the static directory. Search common locations so the same server.js
// works both locally (after `npm run build`) and on Azure App Service (where
// the build artifact is copied next to server.js).
const candidateStaticDirs = [
  process.env.STATIC_DIR,
  path.join(__dirname, 'dist', 'fabric-iq-ontology-parts-shortages', 'browser'),
  path.join(__dirname, 'browser'),
  path.join(__dirname, 'wwwroot'),
  path.join(__dirname, 'public')
].filter(Boolean);

let staticDir = null;
for (const candidate of candidateStaticDirs) {
  if (fs.existsSync(path.join(candidate, 'index.html'))) {
    staticDir = candidate;
    break;
  }
}

if (!staticDir) {
  console.error('[fabriciq-ui] No static directory with index.html found. Searched:', candidateStaticDirs);
  process.exit(1);
}

console.log(`[fabriciq-ui] Serving static files from ${staticDir}`);
if (API_TARGET) {
  console.log(`[fabriciq-ui] Proxying /api/* to ${API_TARGET}`);
} else {
  console.warn('[fabriciq-ui] WARNING: API_PRIVATE_FQDN is not set. /api/* requests will return 502.');
}

const app = express();

// Disable etag on dynamic responses so the proxy doesn't cache 401s/etc.
app.set('etag', false);

// Health probe used by App Service for warmup/liveness.
app.get('/healthz', (_req, res) => {
  res.json({ status: 'ok', apiConfigured: Boolean(API_TARGET) });
});

// Proxy /api/* to the backend. Strip the /api prefix so the backend sees the
// real route (FastAPI router does NOT include /api itself).
if (API_TARGET) {
  app.use(
    '/api',
    createProxyMiddleware({
      target: API_TARGET,
      changeOrigin: true,
      xfwd: true,
      pathRewrite: { '^/api': '' },
      proxyTimeout: 30000,
      timeout: 30000,
      onError(err, _req, res) {
        console.error('[fabriciq-ui] proxy error:', err.message);
        if (!res.headersSent) {
          res.status(502).json({ error: 'api_unreachable', detail: err.message });
        }
      }
    })
  );
}

// Static files. Angular emits hashed bundles (e.g. main-XYRYUUVL.js) that are
// safe to cache long-term. Files whose filename is NOT content-hashed — most
// importantly assets/config/*.json, which can change without their filename
// changing — must NOT be cached as `immutable`, or a stale runtime config
// will be served to browsers/CDNs for up to a year (the symptom that caused
// the bad tenantId="-" to persist after redeploy).
app.use(
  express.static(staticDir, {
    index: false,
    setHeaders: (res, filePath) => {
      const normalized = filePath.replace(/\\/g, '/');
      const isHtml = normalized.endsWith('index.html');
      const isRuntimeConfig = normalized.includes('/assets/config/') && normalized.endsWith('.json');
      // Treat any non-hashed asset (e.g. favicon, manifest, JSON config) as
      // mutable. Angular CLI hashed bundles have an 8+ char hash before the
      // extension: `name-AB12CD34.ext`.
      const hashedAssetPattern = /-[A-Z0-9]{8,}\.[a-z0-9]+$/i;
      const isImmutableHashedAsset = hashedAssetPattern.test(normalized);

      if (isHtml || isRuntimeConfig || !isImmutableHashedAsset) {
        res.setHeader('Cache-Control', 'no-cache, no-store, must-revalidate');
      } else {
        res.setHeader('Cache-Control', 'public, max-age=31536000, immutable');
      }
    }
  })
);

// SPA fallback — every unknown GET returns index.html so the Angular router
// can handle it client-side. Excludes /api which is matched above.
app.get('*', (_req, res) => {
  res.setHeader('Cache-Control', 'no-cache, no-store, must-revalidate');
  res.sendFile(path.join(staticDir, 'index.html'));
});

app.listen(PORT, () => {
  console.log(`[fabriciq-ui] Listening on port ${PORT}`);
});
