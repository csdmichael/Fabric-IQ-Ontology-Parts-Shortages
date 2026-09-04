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

// ─────────────────────────────────────────────────────────────────────────────
// Self-healing node_modules bootstrap.
//
// On Azure App Service Linux, when Oryx build is disabled and the deploy zip
// ships `node_modules.tar.gz` instead of an extracted `node_modules/`, the
// container createst `wwwroot/node_modules` as a symlink to `/node_modules`
// that only exists when init_container.sh ran an Oryx extract. With
// ENABLE_ORYX_BUILD=false the symlink dangles and every third-party require
// throws MODULE_NOT_FOUND — the container exits 1 and the front door returns
// HTTP 503 ":( Application Error" on every URL.
//
// To make startup self-healing we extract the vendored tarball into the fast
// ephemeral `/tmp/nm` directory (NOT the slow SMB-backed wwwroot) on every
// cold start when the modules aren't already there, then prepend that path to
// the Node module resolution search list before any third-party require.
// ─────────────────────────────────────────────────────────────────────────────
(function bootstrapVendoredModules() {
  // Prefer a complete node_modules installed via `npm install` on persistent
  // /home storage (/home/site/nm_complete/node_modules) over the broken
  // vendored tarball. The tarball produced by GH Actions
  // `npm install --omit=dev` + Kudu's auto-tar packs only the top-level
  // dependencies declared in package.json — it loses ~149 transitive deps
  // that npm normally hoists, including merge-descriptors (required by
  // express/lib/express.js:17) and requires-port (required by
  // http-proxy/lib/http-proxy/common.js). Symptom: container exits code 1
  // ~60ms after bootstrap, "Cannot find module 'merge-descriptors'".
  //
  // Workflow 05 should install into /home/site/nm_complete via an SCM
  // `npm install --omit=dev` step (or be patched to ship a complete tarball).
  // Until that workflow fix lands, the SCM container can pre-populate this
  // directory and the bootstrap will pick it up automatically.
  const COMPLETE_NM = '/home/site/nm_complete/node_modules';
  const COMPLETE_SENTINEL = path.join(COMPLETE_NM, 'merge-descriptors', 'package.json');
  const HAS_COMPLETE = fs.existsSync(COMPLETE_SENTINEL);
  const NM_DIR = HAS_COMPLETE ? COMPLETE_NM : '/tmp/nm';
  const SENTINEL = path.join(NM_DIR, 'express', 'package.json');
  const TARBALL = path.join(__dirname, 'node_modules.tar.gz');
  const LOCAL_NM = path.join(__dirname, 'node_modules');
  // File-based trace to /home/LogFiles/bootstrap.log because stdout from the
  // App Service Linux Node container is unreliable on early-exit failures.
  const BOOT_LOG = '/home/LogFiles/bootstrap.log';
  const blog = (msg) => {
    const line = `[${new Date().toISOString()}] ${msg}\n`;
    try { fs.appendFileSync(BOOT_LOG, line); } catch (_e) { /* ignore */ }
    try { process.stdout.write(line); } catch (_e) { /* ignore */ }
  };
  blog(`bootstrap start pid=${process.pid} node=${process.version} cwd=${process.cwd()} __dirname=${__dirname}`);
  blog(`HAS_COMPLETE=${HAS_COMPLETE} NM_DIR=${NM_DIR}`);
  try {
    const sentinelExists = fs.existsSync(SENTINEL);
    blog(`SENTINEL=${SENTINEL} exists=${sentinelExists}`);
    if (HAS_COMPLETE) {
      blog(`using persistent complete node_modules at ${NM_DIR} — skipping tarball extraction`);
    } else if (!sentinelExists) {
      const tarballExists = fs.existsSync(TARBALL);
      blog(`TARBALL=${TARBALL} exists=${tarballExists}`);
      if (!tarballExists) {
        blog(`WARN no vendored tarball — relying on installed node_modules.`);
      } else {
        blog(`extracting ${TARBALL} -> ${NM_DIR}`);
        const t0 = Date.now();
        try { fs.rmSync(NM_DIR, { recursive: true, force: true }); } catch (e) { blog(`rmSync warn ${e.message}`); }
        fs.mkdirSync(NM_DIR, { recursive: true });
        const { execSync } = require('child_process');
        execSync(`tar -xzf "${TARBALL}" -C "${NM_DIR}"`, { stdio: 'inherit' });
        const nested = path.join(NM_DIR, 'node_modules');
        if (fs.existsSync(nested) && fs.statSync(nested).isDirectory()) {
          for (const entry of fs.readdirSync(nested)) {
            try { fs.renameSync(path.join(nested, entry), path.join(NM_DIR, entry)); } catch (_e) { /* keep going */ }
          }
          try { fs.rmdirSync(nested); } catch (_e) { /* ignore */ }
        }
        blog(`extracted in ${Date.now() - t0}ms — packages=${fs.readdirSync(NM_DIR).length} expressExists=${fs.existsSync(SENTINEL)}`);
      }
    }

    let needRelink = true;
    try {
      const st = fs.lstatSync(LOCAL_NM);
      blog(`LOCAL_NM stat: isSymlink=${st.isSymbolicLink()} isDir=${st.isDirectory()} isFile=${st.isFile()}`);
      if (st.isSymbolicLink()) {
        const target = fs.readlinkSync(LOCAL_NM);
        blog(`LOCAL_NM symlink target=${target}`);
        if (target === NM_DIR) needRelink = false;
      }
    } catch (e) { blog(`LOCAL_NM lstat: not present (${e.code || e.message})`); }
    blog(`needRelink=${needRelink} sentinelOk=${fs.existsSync(SENTINEL)}`);
    if (needRelink && fs.existsSync(SENTINEL)) {
      try {
        const st = fs.lstatSync(LOCAL_NM);
        if (st.isSymbolicLink() || st.isFile()) {
          fs.unlinkSync(LOCAL_NM);
          blog(`unlinked existing LOCAL_NM`);
        } else if (st.isDirectory()) {
          fs.rmSync(LOCAL_NM, { recursive: true, force: true });
          blog(`rm -rf'd existing LOCAL_NM directory`);
        }
      } catch (_e) { /* doesn't exist — fine */ }
      try {
        fs.symlinkSync(NM_DIR, LOCAL_NM);
        blog(`linked ${LOCAL_NM} -> ${NM_DIR}`);
      } catch (e) {
        blog(`symlink FAILED: ${e.message}; falling back to NODE_PATH only`);
      }
    }

    process.env.NODE_PATH = process.env.NODE_PATH
      ? `${NM_DIR}:${process.env.NODE_PATH}`
      : NM_DIR;
    require('module').Module._initPaths();
    blog(`NODE_PATH=${process.env.NODE_PATH}; bootstrap done`);

    // Final sanity: resolve express
    try {
      const resolved = require.resolve('express');
      blog(`require.resolve("express") = ${resolved}`);
    } catch (e) {
      blog(`require.resolve("express") FAILED: ${e.message}`);
    }

    // Verify express transitive deps are present in vendored tarball.
    // The fatal failure mode is `Cannot find module 'merge-descriptors'`
    // when npm install --omit=dev on the GH runner produced a tree that
    // assumed a node_modules layout the vendored tarball does not preserve.
    try {
      const expressPkgPath = path.join(NM_DIR, 'express', 'package.json');
      if (fs.existsSync(expressPkgPath)) {
        const expressPkg = JSON.parse(fs.readFileSync(expressPkgPath, 'utf8'));
        const expressDeps = Object.keys(expressPkg.dependencies || {});
        const missing = expressDeps.filter(d => !fs.existsSync(path.join(NM_DIR, d, 'package.json')));
        blog(`express@${expressPkg.version} deps=${expressDeps.length} missing=${missing.length}${missing.length ? ' [' + missing.join(',') + ']' : ''}`);
      }
      const hpmPkgPath = path.join(NM_DIR, 'http-proxy-middleware', 'package.json');
      if (fs.existsSync(hpmPkgPath)) {
        const hpmPkg = JSON.parse(fs.readFileSync(hpmPkgPath, 'utf8'));
        const hpmDeps = Object.keys(hpmPkg.dependencies || {});
        const hpmMissing = hpmDeps.filter(d => !fs.existsSync(path.join(NM_DIR, d, 'package.json')));
        blog(`http-proxy-middleware@${hpmPkg.version} deps=${hpmDeps.length} missing=${hpmMissing.length}${hpmMissing.length ? ' [' + hpmMissing.join(',') + ']' : ''}`);
      }
      // Walk /tmp/nm and list any top-level packages whose declared deps
      // are not present anywhere in /tmp/nm. This catches transitive
      // packaging gaps from `npm install` flattening differently than tar.
      const allPkgs = fs.readdirSync(NM_DIR).filter(d => {
        if (d.startsWith('.')) return false;
        try { return fs.statSync(path.join(NM_DIR, d)).isDirectory(); } catch { return false; }
      });
      blog(`${NM_DIR} package count=${allPkgs.length}`);
      const allMissing = new Set();
      for (const pkgName of allPkgs) {
        try {
          const pjPath = path.join(NM_DIR, pkgName, 'package.json');
          if (!fs.existsSync(pjPath)) continue;
          const pj = JSON.parse(fs.readFileSync(pjPath, 'utf8'));
          for (const dep of Object.keys(pj.dependencies || {})) {
            // Check both /tmp/nm/<dep> and nested /tmp/nm/<pkg>/node_modules/<dep>
            const topOk = fs.existsSync(path.join(NM_DIR, dep, 'package.json'));
            const nestedOk = fs.existsSync(path.join(NM_DIR, pkgName, 'node_modules', dep, 'package.json'));
            if (!topOk && !nestedOk) allMissing.add(`${dep}<-${pkgName}`);
          }
        } catch (_e) { /* skip */ }
      }
      blog(`${NM_DIR} GLOBAL missing deps count=${allMissing.size}${allMissing.size ? ' first20=[' + Array.from(allMissing).slice(0, 20).join(';') + ']' : ''}`);
    } catch (e) {
      blog(`dep audit failed: ${e.message}`);
    }

    // Attempt the actual require so the bootstrap log captures the real
    // failure point instead of silently exiting once control returns to
    // the top-level requires below.
    try {
      const expressMod = require('express');
      blog(`require("express") loaded ok (typeof=${typeof expressMod})`);
    } catch (e) {
      blog(`require("express") FAILED: ${e.message}`);
    }
    try {
      const hpmMod = require('http-proxy-middleware');
      blog(`require("http-proxy-middleware") loaded ok (keys=${Object.keys(hpmMod).join(',')})`);
    } catch (e) {
      blog(`require("http-proxy-middleware") FAILED: ${e.message}`);
    }
  } catch (err) {
    blog(`FATAL ${err && err.stack ? err.stack : String(err)}`);
  }
})();

// Global crash handler — writes uncaught errors to the same bootstrap log so
// we never again hit the "container exits 1 with no diagnostic anywhere" mode.
process.on('uncaughtException', (err) => {
  try {
    fs.appendFileSync('/home/LogFiles/bootstrap.log',
      `[${new Date().toISOString()}] UNCAUGHT ${err && err.stack ? err.stack : String(err)}\n`);
  } catch (_e) { /* ignore */ }
  try { process.stderr.write(`[fabriciq-ui] uncaught: ${err && err.stack ? err.stack : err}\n`); } catch (_e) { /* ignore */ }
  process.exit(1);
});
process.on('unhandledRejection', (err) => {
  try {
    fs.appendFileSync('/home/LogFiles/bootstrap.log',
      `[${new Date().toISOString()}] UNHANDLED_REJECTION ${err && err.stack ? err.stack : String(err)}\n`);
  } catch (_e) { /* ignore */ }
});

const express = require('express');
const { createProxyMiddleware } = require('http-proxy-middleware');

const PORT = parseInt(process.env.PORT || '8080', 10);

const SHOWCASE_VIDEO_SHARES = Object.freeze({
  'business-problem': 'https://1drv.ms/v/c/4673b287399127d4/IQCfxQCkWM6sRIao0V0GmvgcAZo30myNJH4qXYodI0OjS9U?e=YVzQHC',
  'solution-architecture': 'https://1drv.ms/v/c/4673b287399127d4/IQA4wuZ1X8G4T5TVD6xOMXh3AXnXwaDwD0zKlSOM6zXS3lY?e=uIOJry',
  'fabric-iq-ontology': 'https://1drv.ms/v/c/4673b287399127d4/IQDdRsI2DMAAR7c93slkDaq3ATl-gir-r_6HTpdtNzdMHtY?e=u1tZsM',
  'ml-algorithms': 'https://1drv.ms/v/c/4673b287399127d4/IQAqnV510hZFSIfadk20E9nUAcarb-BvMMudFbONGwM5_FM?e=DdzESB',
  'business-operations': 'https://1drv.ms/v/c/4673b287399127d4/IQC9c-Sd95JwQ5aGxGO59RNuAXNRLlVvdjEi8k2PGcSv5GY?e=5C9hds',
  'ai-assistants': 'https://1drv.ms/v/c/4673b287399127d4/IQBvYxrYreY8QrXqWod_Il1TARzApnoJakz_fat9K4zvSm4?e=O1d4Gj',
  'admin-operations': 'https://1drv.ms/v/c/4673b287399127d4/IQBZ6S17GP8HQ5vW3PWkLwFXAQuwbKL1GoCAPt6NtoCIk3g?e=iDK3NZ',
  'system-documentation': 'https://1drv.ms/v/c/4673b287399127d4/IQD11R0OHtP0Rqt378p3wPFzATjISyvAAFFNcJzePjdhjhw?e=K6G1qC',
  'fabric-agents': 'https://1drv.ms/v/c/4673b287399127d4/IQBXC3jSVzxYT4mpnFYTWHDMART05_6OONsDzGR_1Og0giw?e=hPYqv5'
});
const SHOWCASE_MEDIA_TOKEN_URL = 'https://api-badgerp.svc.ms/v1.0/token';
const SHOWCASE_MEDIA_API_ROOT = 'https://my.microsoftpersonalcontent.com/_api/v2.0';
const SHOWCASE_MEDIA_APP_ID = '073204aa-c1e0-4e66-a200-e5815a0aa93d';
const SHOWCASE_MEDIA_REQUEST_HEADERS = Object.freeze({
  Origin: 'https://onedrive.live.com',
  Referer: 'https://onedrive.live.com/'
});
const showcaseMediaCache = new Map();
let showcaseMediaBrokerToken = null;

async function readShowcaseMediaJson(url, options, operation) {
  const response = await fetch(url, {
    ...options,
    signal: AbortSignal.timeout(15000)
  });
  if (!response.ok) {
    throw new Error(`${operation} returned HTTP ${response.status}`);
  }
  return response.json();
}

async function getShowcaseMediaAuthorization() {
  const now = Date.now();
  if (showcaseMediaBrokerToken && showcaseMediaBrokerToken.expiresAt - 60000 > now) {
    return showcaseMediaBrokerToken.authorization;
  }

  const broker = await readShowcaseMediaJson(
    SHOWCASE_MEDIA_TOKEN_URL,
    {
      method: 'POST',
      headers: {
        ...SHOWCASE_MEDIA_REQUEST_HEADERS,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({ appId: SHOWCASE_MEDIA_APP_ID })
    },
    'OneDrive token request'
  );
  if (!broker.token) {
    throw new Error('OneDrive token response did not contain a token');
  }

  const authorization = `${broker.authScheme || 'Badger'} ${broker.token}`;
  const reportedExpiry = Date.parse(broker.expiryTimeUtc);
  showcaseMediaBrokerToken = {
    authorization,
    expiresAt: Number.isFinite(reportedExpiry) ? reportedExpiry : now + 5 * 60 * 1000
  };
  return authorization;
}

async function resolveShowcaseMediaUrl(shareUrl) {
  const authorization = await getShowcaseMediaAuthorization();
  const shareToken = Buffer.from(shareUrl, 'utf8').toString('base64url');
  const item = await readShowcaseMediaJson(
    `${SHOWCASE_MEDIA_API_ROOT}/shares/u!${shareToken}/driveitem?%24select=id%2CparentReference`,
    {
      method: 'POST',
      headers: {
        ...SHOWCASE_MEDIA_REQUEST_HEADERS,
        Authorization: authorization,
        Prefer: 'autoredeem',
        'Content-Type': 'text/plain;charset=UTF-8'
      },
      body: ''
    },
    'OneDrive share redemption'
  );
  const driveId = item.parentReference && item.parentReference.driveId;
  if (!item.id || !driveId) {
    throw new Error('OneDrive share response did not contain an item and drive');
  }

  const contentResponse = await fetch(
    `https://my.microsoftpersonalcontent.com/_api/v2.1/drives/${encodeURIComponent(driveId)}/items/${encodeURIComponent(item.id)}/content`,
    {
      headers: {
        ...SHOWCASE_MEDIA_REQUEST_HEADERS,
        Authorization: authorization,
        Prefer: 'autoredeem'
      },
      redirect: 'manual',
      signal: AbortSignal.timeout(15000)
    }
  );
  const location = contentResponse.headers.get('location');
  if (!location || ![301, 302, 303, 307, 308].includes(contentResponse.status)) {
    throw new Error(`OneDrive content request returned HTTP ${contentResponse.status} without a redirect`);
  }

  const target = new URL(location);
  if (target.protocol !== 'https:' || target.hostname !== 'my.microsoftpersonalcontent.com') {
    throw new Error('OneDrive content request returned an unexpected redirect host');
  }
  return target.toString();
}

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

function applyNoStoreHeaders(res) {
  // Some mobile browsers/proxies are more aggressive unless legacy headers
  // are sent with explicit max-age/expires values.
  res.setHeader('Cache-Control', 'no-cache, no-store, must-revalidate, max-age=0, s-maxage=0');
  res.setHeader('Pragma', 'no-cache');
  res.setHeader('Expires', '0');
}

// Disable etag on dynamic responses so the proxy doesn't cache 401s/etc.
app.set('etag', false);

// Force fresh responses for login entrypoints to prevent stale page shells on
// mobile browsers after UI redeploys.
app.use(['/login', '/login/*'], (_req, res, next) => {
  applyNoStoreHeaders(res);
  next();
});

// Health probe used by App Service for warmup/liveness.
app.get('/healthz', (_req, res) => {
  res.json({ status: 'ok', apiConfigured: Boolean(API_TARGET) });
});

app.get('/showcase-media/:videoId', async (req, res) => {
  const shareUrl = SHOWCASE_VIDEO_SHARES[req.params.videoId];
  if (!shareUrl) {
    res.status(404).json({ error: 'showcase_video_not_found' });
    return;
  }

  try {
    const cached = showcaseMediaCache.get(req.params.videoId);
    let mediaUrl = cached && cached.expiresAt > Date.now() ? cached.url : '';
    if (!mediaUrl) {
      mediaUrl = await resolveShowcaseMediaUrl(shareUrl);
      showcaseMediaCache.set(req.params.videoId, {
        url: mediaUrl,
        expiresAt: Date.now() + 5 * 60 * 1000
      });
    }
    res.setHeader('Cache-Control', 'private, no-store');
    res.redirect(302, mediaUrl);
  } catch (err) {
    console.error(`[fabriciq-ui] showcase media resolution failed for ${req.params.videoId}:`, err.message);
    res.status(502).json({ error: 'showcase_video_unavailable' });
  }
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
      // Foundry agent calls (chat, tool-augmented LLM) can run 30-90s, esp.
      // on cold start. The default 30s timeout would 502 these and the UI
      // would fall back to "Foundry agent endpoint is unavailable". Override
      // via PROXY_TIMEOUT_MS env var if needed.
      proxyTimeout: Number(process.env.PROXY_TIMEOUT_MS || 180000),
      timeout: Number(process.env.PROXY_TIMEOUT_MS || 180000),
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
        applyNoStoreHeaders(res);
      } else {
        res.setHeader('Cache-Control', 'public, max-age=31536000, immutable');
      }
    }
  })
);

// SPA fallback — every unknown GET returns index.html so the Angular router
// can handle it client-side. Excludes /api which is matched above.
app.get('*', (_req, res) => {
  applyNoStoreHeaders(res);
  res.sendFile(path.join(staticDir, 'index.html'));
});

app.listen(PORT, () => {
  console.log(`[fabriciq-ui] Listening on port ${PORT}`);
});
