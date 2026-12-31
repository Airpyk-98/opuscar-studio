import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import express from 'express';
import { initializeApp, getApps } from 'firebase-admin/app';
import { getAuth } from 'firebase-admin/auth';
import { getFirestore } from 'firebase-admin/firestore';
import { createRemoteJWKSet, jwtVerify } from 'jose';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const firebaseConfig = JSON.parse(
  fs.readFileSync(path.join(__dirname, 'firebase-applet-config.json'), 'utf8')
);

const GITHUB_OWNER = 'Airpyk-98';
const GITHUB_REPO = 'opuscar-studio';
const GITHUB_WORKFLOW = 'render-video.yml';
const HF_DATASET_REPO = 'pearlyoscar/opuscar-studio-videos';

const adminApp = getApps().length
  ? getApps()[0]
  : initializeApp({ projectId: firebaseConfig.projectId });
const adminAuth = getAuth(adminApp);
const adminDb = getFirestore(adminApp, firebaseConfig.firestoreDatabaseId);

const githubJwks = createRemoteJWKSet(
  new URL('https://token.actions.githubusercontent.com/.well-known/jwks')
);

const app = express();
app.set('trust proxy', true);

// Same-origin reverse proxy for Firebase Auth handler & SDK helpers (official Firebase pattern)
// Prevents ERR_CONNECTION_REFUSED on mobile ISPs/networks that block *.firebaseapp.com
const FIREBASE_AUTH_ORIGIN = `https://${firebaseConfig.authDomain}`;
app.use(['/__/auth', '/__/firebase'], express.raw({ type: '*/*', limit: '2mb' }), async (req, res) => {
  try {
    const targetUrl = `${FIREBASE_AUTH_ORIGIN}${req.originalUrl}`;
    const fwdHeaders = {};
    for (const key of ['accept', 'accept-language', 'content-type', 'cookie', 'user-agent']) {
      if (req.headers[key]) fwdHeaders[key] = req.headers[key];
    }
    const init = {
      method: req.method,
      headers: fwdHeaders,
      redirect: 'manual',
    };
    if (!['GET', 'HEAD'].includes(req.method) && req.body && req.body.length > 0) {
      init.body = req.body;
    }
    const upstream = await fetch(targetUrl, init);
    res.status(upstream.status);
    const skipHeaders = new Set([
      'content-encoding',
      'content-length',
      'transfer-encoding',
      'connection',
      'keep-alive',
      'strict-transport-security',
    ]);
    upstream.headers.forEach((value, key) => {
      if (!skipHeaders.has(key.toLowerCase())) {
        res.setHeader(key, value);
      }
    });
    const setCookies = typeof upstream.headers.getSetCookie === 'function'
      ? upstream.headers.getSetCookie()
      : [];
    if (setCookies.length > 0) {
      res.setHeader('set-cookie', setCookies);
    }
    const buf = Buffer.from(await upstream.arrayBuffer());
    return res.send(buf);
  } catch (err) {
    console.error('Firebase auth proxy error:', err.message);
    return res.status(502).send('Authentication proxy temporarily unavailable.');
  }
});

app.use((_req, res, next) => {
  res.setHeader('Cross-Origin-Opener-Policy', 'same-origin-allow-popups');
  next();
});

app.use(express.json({ limit: '2mb' }));

function nowIso() {
  return new Date().toISOString();
}

function getBaseOrigin(req) {
  const proto = (req.headers['x-forwarded-proto'] || req.protocol || 'https').split(',')[0].trim();
  const host = (req.headers['x-forwarded-host'] || req.headers.host || '').split(',')[0].trim();
  return `${proto}://${host}`;
}

async function verifyUser(req, res, next) {
  try {
    const authHeader = req.headers.authorization || '';
    const token = authHeader.startsWith('Bearer ') ? authHeader.slice(7).trim() : '';
    if (!token) {
      return res.status(401).json({ error: 'Authentication required. Please sign in first.' });
    }
    const decoded = await adminAuth.verifyIdToken(token);
    req.user = decoded;
    return next();
  } catch (err) {
    console.error('Firebase ID token verification failed:', err.message);
    return res.status(401).json({ error: 'Invalid or expired sign-in session. Please sign in again.' });
  }
}

async function verifyGithubOidc(req, res, next) {
  try {
    const authHeader = req.headers.authorization || '';
    const token = authHeader.startsWith('Bearer ') ? authHeader.slice(7).trim() : '';
    if (!token) {
      return res.status(401).json({ error: 'Missing GitHub Actions OIDC bearer token.' });
    }
    const { payload } = await jwtVerify(token, githubJwks, {
      issuer: 'https://token.actions.githubusercontent.com',
    });
    const expectedRepo = `${GITHUB_OWNER}/${GITHUB_REPO}`;
    if (payload.repository !== expectedRepo) {
      return res.status(403).json({ error: `Unauthorized repository claim: ${payload.repository}` });
    }
    req.oidc = payload;
    return next();
  } catch (err) {
    console.error('GitHub OIDC verification failed:', err.message);
    return res.status(401).json({ error: 'Invalid GitHub Actions OIDC token.' });
  }
}

function initialPlanSteps(dispatchMode) {
  const ts = nowIso();
  return [
    {
      id: 'init',
      label: 'Initialize Runner & Pre-Cached Lemo-Opuscar Stack',
      status: dispatchMode === 'instant' ? 'in_progress' : 'pending',
      detail: dispatchMode === 'instant' ? 'Workflow dispatched to GitHub Actions' : 'Waiting for automatic runner pickup',
      updatedAt: ts,
    },
    { id: 'skill', label: 'Load Lemo-Opuscar Style Guide & Rules', status: 'pending', detail: '', updatedAt: ts },
    { id: 'script', label: 'Plan Title, Script & Shot Timeline', status: 'pending', detail: '', updatedAt: ts },
    { id: 'tts', label: 'Generate Offline Voiceover (Kokoro-82M)', status: 'pending', detail: '', updatedAt: ts },
    { id: 'compose', label: 'Hermes Agent: Author Deterministic Film Code', status: 'pending', detail: '', updatedAt: ts },
    { id: 'verify', label: 'Syntax Check & Render Key Stills', status: 'pending', detail: '', updatedAt: ts },
    { id: 'review', label: 'Visual Consistency & Correctness Review', status: 'pending', detail: '', updatedAt: ts },
    { id: 'audio', label: 'Mix Voiceover & Ducked Soundtrack', status: 'pending', detail: '', updatedAt: ts },
    { id: 'render', label: 'Capture Frames & Compact Web MP4 (-14 LUFS)', status: 'pending', detail: '', updatedAt: ts },
    { id: 'upload', label: 'Upload Final MP4 & Poster to Hugging Face', status: 'pending', detail: '', updatedAt: ts },
  ];
}

// Health check
app.get('/api/health', (_req, res) => {
  res.json({
    ok: true,
    service: 'opuscar-studio',
    githubRepo: `${GITHUB_OWNER}/${GITHUB_REPO}`,
    hfDatasetRepo: HF_DATASET_REPO,
    timestamp: nowIso(),
  });
});

// Same-origin cached proxy for full-resolution official Lemo-Opuscar style posters (used only on tap-to-zoom)
const stylePosterCache = new Map();
app.get('/api/style-poster/:slug', async (req, res) => {
  const slug = String(req.params.slug || '').trim().toLowerCase();
  if (!/^[a-z0-9-]+$/.test(slug) || slug.length > 64) {
    return res.status(400).send('Invalid style slug');
  }
  const cached = stylePosterCache.get(slug);
  if (cached) {
    res.setHeader('Content-Type', 'image/jpeg');
    res.setHeader('Cache-Control', 'public, max-age=86400');
    return res.send(cached);
  }
  try {
    const upstream = await fetch(
      `https://raw.githubusercontent.com/lemomo-ai/lemo-opuscar/main/styles/${slug}/poster.jpg`,
      { signal: AbortSignal.timeout(12000), headers: { 'User-Agent': 'OpuscarStudio/1.0' } }
    );
    if (!upstream.ok) {
      return res.redirect(302, `/style-thumbs/${slug}.webp`);
    }
    const buf = Buffer.from(await upstream.arrayBuffer());
    if (stylePosterCache.size >= 24) {
      const oldestKey = stylePosterCache.keys().next().value;
      if (oldestKey) stylePosterCache.delete(oldestKey);
    }
    stylePosterCache.set(slug, buf);
    res.setHeader('Content-Type', 'image/jpeg');
    res.setHeader('Cache-Control', 'public, max-age=86400');
    return res.send(buf);
  } catch {
    return res.redirect(302, `/style-thumbs/${slug}.webp`);
  }
});

// --- Encrypted Account Credentials Vault (server-only /userCredentials/{uid}) ---

function deriveVaultKey(uid) {
  return crypto.scryptSync(
    `${firebaseConfig.projectId}:${firebaseConfig.projectNumber}:${uid}`,
    'opuscar-vault-v1',
    32
  );
}

function encryptSecret(plain, uid) {
  if (!plain) return '';
  const key = deriveVaultKey(uid);
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
  const enc = Buffer.concat([cipher.update(plain, 'utf8'), cipher.final()]);
  const tag = cipher.getAuthTag();
  return `${iv.toString('base64')}.${tag.toString('base64')}.${enc.toString('base64')}`;
}

function decryptSecret(blob, uid) {
  if (!blob || typeof blob !== 'string') return '';
  try {
    const [ivB64, tagB64, dataB64] = blob.split('.');
    if (!ivB64 || !tagB64 || !dataB64) return '';
    const key = deriveVaultKey(uid);
    const decipher = crypto.createDecipheriv('aes-256-gcm', key, Buffer.from(ivB64, 'base64'));
    decipher.setAuthTag(Buffer.from(tagB64, 'base64'));
    const dec = Buffer.concat([decipher.update(Buffer.from(dataB64, 'base64')), decipher.final()]);
    return dec.toString('utf8');
  } catch {
    return '';
  }
}

function maskSecret(plain) {
  if (!plain) return '';
  if (plain.length <= 8) return '••••••••';
  return `${plain.slice(0, 6)}••••${plain.slice(-4)}`;
}

function cleanKeyInput(val) {
  let s = String(val || '').trim().replace(/^["']|["']$/g, '');
  if (s.toLowerCase().startsWith('bearer ')) s = s.slice(7).trim();
  return s.replace(/\s+/g, '').slice(0, 512);
}

async function loadAccountCredentials(uid) {
  const snap = await adminDb.collection('userCredentials').doc(uid).get();
  if (!snap.exists) {
    return { apiKey: '', kieApiKey: '', githubToken: '', updatedAt: '' };
  }
  const d = snap.data() || {};
  return {
    apiKey: decryptSecret(d.apiKeyEnc, uid),
    kieApiKey: decryptSecret(d.kieApiKeyEnc, uid),
    githubToken: decryptSecret(d.githubTokenEnc, uid),
    updatedAt: d.updatedAt || '',
  };
}

function buildCredSummary(creds) {
  return {
    hasApiKey: Boolean(creds.apiKey),
    apiKeyPreview: maskSecret(creds.apiKey),
    hasKieApiKey: Boolean(creds.kieApiKey),
    kieApiKeyPreview: maskSecret(creds.kieApiKey),
    hasGithubToken: Boolean(creds.githubToken),
    githubTokenPreview: maskSecret(creds.githubToken),
    updatedAt: creds.updatedAt || '',
  };
}

async function saveAccountCredentials(uid, updates) {
  const existing = await loadAccountCredentials(uid);
  const next = {
    apiKey: updates.clearApiKey ? '' : (updates.apiKey ? cleanKeyInput(updates.apiKey) : existing.apiKey),
    kieApiKey: updates.clearKieApiKey ? '' : (updates.kieApiKey ? cleanKeyInput(updates.kieApiKey) : existing.kieApiKey),
    githubToken: updates.clearGithubToken ? '' : (updates.githubToken ? cleanKeyInput(updates.githubToken) : existing.githubToken),
    updatedAt: nowIso(),
  };
  await adminDb.collection('userCredentials').doc(uid).set({
    ownerId: uid,
    apiKeyEnc: encryptSecret(next.apiKey, uid),
    kieApiKeyEnc: encryptSecret(next.kieApiKey, uid),
    githubTokenEnc: encryptSecret(next.githubToken, uid),
    updatedAt: next.updatedAt,
  });
  return next;
}

app.get('/api/account/credentials', verifyUser, async (req, res) => {
  try {
    const creds = await loadAccountCredentials(req.user.uid);
    return res.json(buildCredSummary(creds));
  } catch (err) {
    return res.status(500).json({ error: err.message });
  }
});

app.post('/api/account/credentials', verifyUser, async (req, res) => {
  try {
    const body = req.body || {};
    const saved = await saveAccountCredentials(req.user.uid, {
      apiKey: body.apiKey,
      kieApiKey: body.kieApiKey,
      githubToken: body.githubToken,
      clearApiKey: Boolean(body.clearApiKey),
      clearKieApiKey: Boolean(body.clearKieApiKey),
      clearGithubToken: Boolean(body.clearGithubToken),
    });
    return res.json({ saved: true, ...buildCredSummary(saved) });
  } catch (err) {
    return res.status(500).json({ error: err.message });
  }
});

// Verify Kie.ai API key & credits (also saves verified key to account)
app.post('/api/kie/check', verifyUser, async (req, res) => {
  const saved = await loadAccountCredentials(req.user.uid);
  const rawInput = cleanKeyInput(req.body?.kieApiKey);
  const kieApiKey = rawInput || saved.kieApiKey;
  if (!kieApiKey || kieApiKey.length < 8) {
    return res.status(400).json({ valid: false, error: 'Please enter a valid Kie.ai API key.' });
  }
  try {
    const resp = await fetch('https://api.kie.ai/api/v1/chat/credit', {
      method: 'GET',
      headers: { Authorization: `Bearer ${kieApiKey}` },
    });
    const text = await resp.text();
    let parsed = null;
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
    if (resp.status === 401 || resp.status === 403 || parsed?.code === 401) {
      return res.status(400).json({ valid: false, error: 'Kie.ai rejected this API key (401 Unauthorized).' });
    }
    const updated = rawInput ? await saveAccountCredentials(req.user.uid, { kieApiKey: rawInput }) : saved;
    if (resp.ok && parsed && (parsed.code === 200 || parsed.data !== undefined)) {
      return res.json({
        valid: true,
        credits: parsed.data ?? null,
        credentials: buildCredSummary(updated),
        message: 'Kie.ai API key verified & saved to your account.',
      });
    }
    return res.json({
      valid: true,
      credits: null,
      credentials: buildCredSummary(updated),
      message: 'Kie.ai key saved to your account (live balance check unavailable).',
    });
  } catch (err) {
    const updated = rawInput ? await saveAccountCredentials(req.user.uid, { kieApiKey: rawInput }) : saved;
    return res.json({
      valid: true,
      credits: null,
      credentials: buildCredSummary(updated),
      message: 'Kie.ai key saved to your account.',
    });
  }
});

// Verify GitHub PAT has instant workflow_dispatch permission on Airpyk-98/opuscar-studio
app.post('/api/github/check', verifyUser, async (req, res) => {
  const saved = await loadAccountCredentials(req.user.uid);
  const rawInput = cleanKeyInput(req.body?.githubToken);
  const token = rawInput || saved.githubToken;
  if (!token || token.length < 10) {
    return res.status(400).json({ valid: false, error: 'Please enter a GitHub token first.' });
  }
  try {
    const resp = await fetch(`https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}`, {
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'opuscar-studio',
      },
    });
    if (resp.status === 401) {
      return res.status(400).json({ valid: false, error: 'GitHub rejected this token (401 Bad credentials). Check for typos or expiration.' });
    }
    if (!resp.ok) {
      const txt = (await resp.text().catch(() => '')).slice(0, 180);
      return res.status(400).json({ valid: false, error: `GitHub returned HTTP ${resp.status}: ${txt}` });
    }
    const repo = await resp.json();
    const scopes = resp.headers.get('x-oauth-scopes') || '';
    const isClassic = token.startsWith('ghp_') || Boolean(scopes);
    const hasPush = Boolean(repo?.permissions?.push || repo?.permissions?.admin || repo?.permissions?.maintain);
    if (!hasPush) {
      return res.status(400).json({
        valid: false,
        error: `This token only has read access to ${GITHUB_OWNER}/${GITHUB_REPO} (GitHub will return 403 on dispatch). Use a token owned by ${GITHUB_OWNER} with Actions: Read and write (fine-grained) or repo + workflow (classic).`,
      });
    }
    if (isClassic && !/\brepo\b/.test(scopes) && !/\bworkflow\b/.test(scopes)) {
      return res.status(400).json({
        valid: false,
        error: `Classic token is missing "workflow" / "repo" scopes (found: "${scopes || 'none'}").`,
      });
    }
    const updated = rawInput ? await saveAccountCredentials(req.user.uid, { githubToken: rawInput }) : saved;
    return res.json({
      valid: true,
      credentials: buildCredSummary(updated),
      message: `Verified write access to ${GITHUB_OWNER}/${GITHUB_REPO} and saved for instant <2s triggers.`,
    });
  } catch (err) {
    return res.status(400).json({ valid: false, error: `Could not verify GitHub token: ${err.message}` });
  }
});

function isResponsesApiUrl(baseUrl) {
  const u = String(baseUrl || '').trim().toLowerCase().replace(/\/+$/, '');
  if (u.endsWith('/responses')) return true;
  if (
    u.includes('api.kie.ai/openai') ||
    u.includes('api.kie.ai/codex') ||
    u.includes('api.kie.ai/grok') ||
    u.includes('api.kie.ai/xai')
  ) {
    return !u.endsWith('/chat/completions');
  }
  return false;
}

function resolveLlmEndpoint(baseUrl) {
  const cleanBase = String(baseUrl || 'https://integrate.api.nvidia.com/v1').trim().replace(/\/+$/, '');
  const useResponses = isResponsesApiUrl(cleanBase);
  if (useResponses) {
    return {
      useResponses: true,
      endpoint: cleanBase.endsWith('/responses') ? cleanBase : `${cleanBase}/responses`,
    };
  }
  return {
    useResponses: false,
    endpoint: cleanBase.endsWith('/chat/completions') ? cleanBase : `${cleanBase}/chat/completions`,
  };
}

function extractBodyApiError(rawText) {
  const trimmed = String(rawText || '').trim();
  if (!trimmed) return '';
  // Handle single JSON object or first SSE data line
  let candidate = trimmed;
  if (trimmed.startsWith('data:')) {
    const firstData = trimmed
      .split('\n')
      .map((l) => l.trim())
      .find((l) => l.startsWith('data:') && l !== 'data: [DONE]');
    if (!firstData) return '';
    candidate = firstData.slice(5).trim();
  }
  if (!candidate.startsWith('{')) return '';
  try {
    const obj = JSON.parse(candidate);
    if (obj && typeof obj.code === 'number' && obj.code !== 200) {
      return `Provider code ${obj.code}: ${obj.msg || obj.message || JSON.stringify(obj).slice(0, 200)}`;
    }
    if (obj && obj.error) {
      const msg = typeof obj.error === 'string' ? obj.error : (obj.error.message || JSON.stringify(obj.error));
      return `Provider error: ${String(msg).slice(0, 240)}`;
    }
    if (obj && obj.type === 'response.failed' && obj.response?.error) {
      return `Response failed: ${String(obj.response.error.message || JSON.stringify(obj.response.error)).slice(0, 240)}`;
    }
  } catch {
    return '';
  }
  return '';
}

async function probeLlmModelFirstToken({ baseUrl, apiKey, modelId, timeoutMs = 15000 }) {
  const { useResponses, endpoint } = resolveLlmEndpoint(baseUrl);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const startedAt = Date.now();
  try {
    const payload = useResponses
      ? {
          model: modelId,
          stream: true,
          input: [
            {
              role: 'user',
              content: [{ type: 'input_text', text: 'Reply OK' }],
            },
          ],
          reasoning: { effort: 'low' },
        }
      : {
          model: modelId,
          messages: [{ role: 'user', content: 'Reply OK' }],
          max_tokens: 16,
          stream: true,
        };

    const resp = await fetch(endpoint, {
      method: 'POST',
      signal: controller.signal,
      headers: {
        Authorization: `Bearer ${apiKey}`,
        'Content-Type': 'application/json',
        Accept: 'text/event-stream, application/json',
        'User-Agent': 'OpuscarStudio/1.0',
      },
      body: JSON.stringify(payload),
    });
    const headerMs = Date.now() - startedAt;
    if (!resp.ok) {
      const text = (await resp.text().catch(() => '')).slice(0, 260);
      return {
        ok: false,
        status: resp.status,
        latencyMs: headerMs,
        error: `HTTP ${resp.status} for "${modelId}": ${text}`,
      };
    }
    // Wait for first non-empty payload chunk & check for Kie.ai HTTP-200 JSON error bodies
    let firstText = '';
    if (resp.body && typeof resp.body.getReader === 'function') {
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      try {
        while (!firstText.trim()) {
          const { value, done } = await reader.read();
          if (done) break;
          if (value && value.length > 0) {
            firstText += decoder.decode(value, { stream: true });
          }
        }
      } finally {
        reader.cancel().catch(() => {});
      }
    } else {
      firstText = await resp.text();
    }
    const latencyMs = Date.now() - startedAt;
    const bodyErr = extractBodyApiError(firstText);
    if (bodyErr) {
      return { ok: false, status: 400, latencyMs, error: `${bodyErr} ("${modelId}")` };
    }
    return { ok: true, status: resp.status, latencyMs };
  } catch (err) {
    const latencyMs = Date.now() - startedAt;
    const isTimeout = err?.name === 'AbortError' || err?.name === 'TimeoutError' || String(err?.message || '').toLowerCase().includes('abort');
    return {
      ok: false,
      timeout: isTimeout,
      latencyMs,
      error: isTimeout
        ? `Model "${modelId}" stalled with 0 bytes for >${Math.round(timeoutMs / 1000)}s. Pick another model (or tap "Test Working Models" in API & Keys).`
        : `Connection failed to ${endpoint}: ${err.message}`,
    };
  } finally {
    clearTimeout(timer);
  }
}

function resolveProviderApiKey(baseUrl, rawInput, saved) {
  if (rawInput) return rawInput;
  if (String(baseUrl || '').includes('api.kie.ai')) {
    if (saved.kieApiKey) return saved.kieApiKey;
    if (saved.apiKey && !saved.apiKey.startsWith('nvapi-')) return saved.apiKey;
    return '';
  }
  return saved.apiKey || '';
}

// Verify NVIDIA NIM / Kie.ai / OpenAI-compatible API key & model live (streaming first-token check + 20s stall detection)
app.post('/api/llm/check', verifyUser, async (req, res) => {
  const saved = await loadAccountCredentials(req.user.uid);
  const baseUrl = String(req.body?.baseUrl || 'https://integrate.api.nvidia.com/v1').trim().replace(/\/+$/, '');
  const modelId = String(req.body?.modelId || 'nvidia/nemotron-3.5-lightning-30b-a3b').trim();
  const rawInput = cleanKeyInput(req.body?.apiKey);
  const apiKey = resolveProviderApiKey(baseUrl, rawInput, saved);

  if (!apiKey || apiKey.length < 8) {
    return res.status(400).json({ valid: false, error: 'Please enter an API key first.' });
  }
  if (baseUrl.includes('integrate.api.nvidia.com') && !apiKey.startsWith('nvapi-')) {
    return res.status(400).json({
      valid: false,
      error: `NVIDIA NIM keys start with "nvapi-". Your key starts with "${apiKey.slice(0, 6)}...". Switch Provider Preset if this is a Kie.ai, OpenAI, DeepSeek, or OpenRouter key.`,
    });
  }

  const probe = await probeLlmModelFirstToken({ baseUrl, apiKey, modelId, timeoutMs: 20000 });
  if (probe.ok) {
    const savePatch = rawInput
      ? (baseUrl.includes('api.kie.ai') ? { apiKey: rawInput, kieApiKey: saved.kieApiKey || rawInput } : { apiKey: rawInput })
      : null;
    const updated = savePatch ? await saveAccountCredentials(req.user.uid, savePatch) : saved;
    const slowNote =
      probe.latencyMs > 10000
        ? ' (Slow endpoint — consider a faster model for smoother renders.)'
        : '';
    return res.json({
      valid: true,
      workingModel: modelId,
      latencyMs: probe.latencyMs,
      credentials: buildCredSummary(updated),
      message: `Connected in ${(probe.latencyMs / 1000).toFixed(1)}s! "${modelId}" streamed cleanly and your key is saved.${slowNote}`,
    });
  }
  return res.status(400).json({
    valid: false,
    latencyMs: probe.latencyMs,
    error: probe.error,
  });
});

// User-triggered parallel probe across candidate models to find which endpoints respond fastest right now
app.post('/api/llm/probe-fast', verifyUser, async (req, res) => {
  const saved = await loadAccountCredentials(req.user.uid);
  const baseUrl = String(req.body?.baseUrl || 'https://integrate.api.nvidia.com/v1').trim().replace(/\/+$/, '');
  const rawInput = cleanKeyInput(req.body?.apiKey);
  const apiKey = resolveProviderApiKey(baseUrl, rawInput, saved);

  if (!apiKey || apiKey.length < 8) {
    return res.status(400).json({ error: 'Please enter and save an API key first.' });
  }
  if (baseUrl.includes('integrate.api.nvidia.com') && !apiKey.startsWith('nvapi-')) {
    return res.status(400).json({ error: 'NVIDIA NIM requires an "nvapi-..." API key.' });
  }

  const requested = Array.isArray(req.body?.models)
    ? req.body.models.map((m) => String(m || '').trim()).filter(Boolean).slice(0, 8)
    : [];
  const candidates =
    requested.length > 0
      ? requested
      : baseUrl.includes('api.kie.ai')
      ? ['deepseek-v4-1-flash', 'kimi-k3']
      : [
          'nvidia/nemotron-3.5-lightning-30b-a3b',
          'nvidia/nemotron-3.5-super-vl-120b-a12b',
          'google/gemma-3-12b-it',
          'qwen/qwen4-35b-a3b',
          'minimaxai/minimax-m3.1-flash',
          'moonshotai/kimi-k3.1-pro',
          'z-ai/glm-5.3-flash',
        ];

  const probes = await Promise.all(
    candidates.map(async (modelId) => {
      const r = await probeLlmModelFirstToken({ baseUrl, apiKey, modelId, timeoutMs: 12000 });
      return {
        modelId,
        ok: r.ok,
        latencyMs: r.latencyMs,
        error: r.ok ? '' : (r.timeout ? 'Stalled (>12s)' : (r.error || 'Failed').slice(0, 120)),
      };
    })
  );

  probes.sort((a, b) => {
    if (a.ok !== b.ok) return a.ok ? -1 : 1;
    return a.latencyMs - b.latencyMs;
  });

  return res.json({ results: probes });
});

// Fetch live available chat models from user's configured OpenAI-compatible provider
app.post('/api/llm/models', verifyUser, async (req, res) => {
  const saved = await loadAccountCredentials(req.user.uid);
  const baseUrl = String(req.body?.baseUrl || 'https://integrate.api.nvidia.com/v1').trim().replace(/\/+$/, '');
  const apiKey = resolveProviderApiKey(baseUrl, cleanKeyInput(req.body?.apiKey), saved);
  const modelsUrl = baseUrl.endsWith('/chat/completions')
    ? baseUrl.replace(/\/chat\/completions$/, '/models')
    : baseUrl.endsWith('/responses')
    ? baseUrl.replace(/\/responses$/, '/models')
    : `${baseUrl}/models`;
  try {
    const headers = { Accept: 'application/json', 'User-Agent': 'OpuscarStudio/1.0' };
    if (apiKey) headers.Authorization = `Bearer ${apiKey}`;
    const resp = await fetch(modelsUrl, { headers, signal: AbortSignal.timeout(12000) });
    if (!resp.ok) {
      return res.status(400).json({ error: `Provider /models returned HTTP ${resp.status}.` });
    }
    const data = await resp.json();
    const skipRx = /embed|rerank|guard|clip|pii|translate|detector|whisper|tts|audio|image|flux|dall-e|moderation/i;
    const list = (data.data || [])
      .map((m) => String(m.id || ''))
      .filter((id) => id && !skipRx.test(id))
      .sort((a, b) => a.localeCompare(b));
    return res.json({ models: list.slice(0, 80) });
  } catch (err) {
    return res.status(400).json({ error: `Could not fetch live models: ${err.message}` });
  }
});

// Create job in Firestore + dispatch GitHub Actions workflow
app.post('/api/jobs/run', verifyUser, async (req, res) => {
  try {
    const body = req.body || {};
    const mode = ['ai_auto', 'title_only', 'title_and_script'].includes(body.mode)
      ? body.mode
      : 'ai_auto';
    const inputTitle = String(body.inputTitle || '').trim().slice(0, 240);
    const inputScript = String(body.inputScript || '').trim().slice(0, 45000);
    const inputPrompt = String(body.inputPrompt || '').trim().slice(0, 4000);

    if (mode === 'title_only' && !inputTitle) {
      return res.status(400).json({ error: 'Please enter a video title for Title Only mode.' });
    }
    if (mode === 'title_and_script' && (!inputTitle || !inputScript)) {
      return res.status(400).json({ error: 'Please enter both a title and a script.' });
    }

    const styleSlug = String(body.styleSlug || 'stick-explainer').trim().slice(0, 64);
    const styleName = String(body.styleName || 'Stick-figure Explainer').trim().slice(0, 120);
    const styleCategory = String(body.styleCategory || 'Sketch & Board').trim().slice(0, 80);
    const styleNeedsImageGen = Boolean(body.styleNeedsImageGen);
    const aspectRatio = ['16:9', '9:16', '1:1', '4:5'].includes(body.aspectRatio)
      ? body.aspectRatio
      : '16:9';
    const durationSec = Math.max(10, Math.min(1200, Number(body.durationSec) || 30));
    const quality = ['720p24', '1080p24', '1080p30', '1080p60'].includes(body.quality)
      ? body.quality
      : '1080p24';
    const voiceMode = ['auto', 'music_only', 'silent'].includes(body.voiceMode) ? body.voiceMode : 'auto';
    const rawTtsVoice = String(body.ttsVoice || 'af_heart').trim().slice(0, 32);
    const ttsVoice = /^[a-z]{2}_[a-z0-9_]+$/.test(rawTtsVoice) ? rawTtsVoice : 'af_heart';
    const providerName = String(body.providerName || 'NVIDIA NIM').trim().slice(0, 64);
    const baseUrl = String(body.baseUrl || 'https://integrate.api.nvidia.com/v1').trim().slice(0, 256);
    const modelId = String(body.modelId || 'nvidia/nemotron-3.5-lightning-30b-a3b').trim().slice(0, 140);

    // Load saved account credentials & auto-save any newly provided keys
    const rawApiKey = cleanKeyInput(body.apiKey);
    const rawKieApiKey = cleanKeyInput(body.kieApiKey);
    const rawGithubToken = cleanKeyInput(body.githubToken);
    const accountCreds = (rawApiKey || rawKieApiKey || rawGithubToken)
      ? await saveAccountCredentials(req.user.uid, {
          apiKey: rawApiKey || undefined,
          kieApiKey: rawKieApiKey || undefined,
          githubToken: rawGithubToken || undefined,
        })
      : await loadAccountCredentials(req.user.uid);

    const kieApiKey = rawKieApiKey || accountCreds.kieApiKey;
    const apiKey = resolveProviderApiKey(baseUrl, rawApiKey, accountCreds);
    const githubToken = rawGithubToken || accountCreds.githubToken;
    const kieImageMode = ['required_only', 'always', 'off'].includes(body.kieImageMode)
      ? body.kieImageMode
      : 'required_only';
    const kieEnabled = Boolean(
      body.kieEnabled &&
        kieApiKey &&
        (kieImageMode === 'always' || (kieImageMode === 'required_only' && styleNeedsImageGen))
    );
    const kieModelId = String(body.kieModelId || '').trim().slice(0, 140);
    const kieModelPrice = String(body.kieModelPrice || '').trim().slice(0, 64);

    if (mode !== 'title_and_script' && !apiKey) {
      return res.status(400).json({
        error: 'AI Full Auto and Title Only require an AI API key. Add and save your key under API & Keys first.',
      });
    }

    // Fast pre-flight first-token check before booting a GitHub Actions runner or logging a doomed job
    if (mode !== 'title_and_script') {
      if (baseUrl.includes('integrate.api.nvidia.com') && !apiKey.startsWith('nvapi-')) {
        return res.status(400).json({
          error: `NVIDIA NIM requires an "nvapi-..." key, but your saved key starts with "${apiKey.slice(0, 6)}...". Update your key or provider under API & Keys.`,
        });
      }
      const preflight = await probeLlmModelFirstToken({ baseUrl, apiKey, modelId, timeoutMs: 15000 });
      if (!preflight.ok) {
        return res.status(400).json({
          error: `Pre-flight check stopped before starting runner: ${preflight.error}`,
        });
      }
    }

    const jobId = `job_${Date.now().toString(36)}_${crypto.randomBytes(4).toString('hex')}`;
    const ts = nowIso();
    const appOrigin = getBaseOrigin(req);

    // 1. Write transient secrets to server-only jobSecrets/{jobId} (purged immediately on OIDC claim)
    await adminDb.collection('jobSecrets').doc(jobId).set({
      jobId,
      ownerId: req.user.uid,
      baseUrl,
      apiKey,
      kieApiKey: kieEnabled ? kieApiKey : '',
      claimed: false,
      createdAt: ts,
    });

    // 2. Write initial job record to Firestore BEFORE dispatching GitHub Actions
    let dispatchMode = 'queue';
    let dispatchError = '';
    const initialLog = {
      ts,
      level: 'info',
      stage: 'queued',
      message: `Task logged (${styleName} · ${aspectRatio} · ${durationSec}s · ${quality}${voiceMode === 'auto' ? ` · Kokoro ${ttsVoice}` : ''}). Preparing GitHub Actions dispatch...`,
    };

    const jobDoc = {
      ownerId: req.user.uid,
      ownerEmail: req.user.email || '',
      ownerName: req.user.name || req.user.email || 'Creator',
      mode,
      inputTitle,
      inputScript,
      inputPrompt,
      resolvedTitle: inputTitle || (inputPrompt ? inputPrompt.slice(0, 90) : `${styleName} Production`),
      resolvedScript: inputScript,
      styleSlug,
      styleName,
      styleCategory,
      aspectRatio,
      durationSec,
      quality,
      voiceMode,
      ttsVoice,
      providerName,
      baseUrl,
      modelId,
      kieEnabled: kieEnabled && Boolean(kieApiKey),
      kieModelId: kieEnabled ? kieModelId : '',
      kieModelPrice: kieEnabled ? kieModelPrice : '',
      status: 'queued',
      progress: 4,
      currentStage: 'Task logged · Dispatching to production runner',
      planSteps: initialPlanSteps('queue'),
      recentLogs: [initialLog],
      githubRunId: '',
      githubRunUrl: `https://github.com/${GITHUB_OWNER}/${GITHUB_REPO}/actions/workflows/${GITHUB_WORKFLOW}`,
      dispatchMode: 'queue',
      videoUrl: '',
      downloadUrl: '',
      posterUrl: '',
      hfRepo: HF_DATASET_REPO,
      hfPath: '',
      fileSizeBytes: 0,
      errorMessage: '',
      createdAt: ts,
      updatedAt: ts,
      completedAt: '',
    };

    await adminDb.collection('jobs').doc(jobId).set(jobDoc);

    // 3. Instant GitHub Actions workflow_dispatch if GitHub PAT provided in session
    if (githubToken) {
      try {
        const ghRes = await fetch(
          `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/actions/workflows/${GITHUB_WORKFLOW}/dispatches`,
          {
            method: 'POST',
            headers: {
              Authorization: `Bearer ${githubToken}`,
              Accept: 'application/vnd.github+json',
              'X-GitHub-Api-Version': '2022-11-28',
              'Content-Type': 'application/json',
              'User-Agent': 'opuscar-studio',
            },
            body: JSON.stringify({
              ref: 'main',
              inputs: {
                job_id: jobId,
                app_url: appOrigin,
              },
            }),
          }
        );

        if (ghRes.status === 204 || ghRes.ok) {
          dispatchMode = 'instant';
          const ts2 = nowIso();
          await adminDb.collection('jobs').doc(jobId).update({
            status: 'dispatched',
            progress: 8,
            dispatchMode: 'instant',
            currentStage: 'Dispatched to GitHub Actions · Booting runner',
            planSteps: initialPlanSteps('instant'),
            recentLogs: [
              initialLog,
              {
                ts: ts2,
                level: 'success',
                stage: 'dispatched',
                message: 'GitHub Actions workflow triggered instantly! Runner is starting up...',
              },
            ],
            updatedAt: ts2,
          });
        } else {
          const errText = await ghRes.text();
          dispatchError = `GitHub dispatch returned ${ghRes.status}: ${errText.slice(0, 180)}`;
        }
      } catch (err) {
        dispatchError = `Instant dispatch error: ${err.message}`;
      }
    }

    if (dispatchMode === 'queue') {
      const ts2 = nowIso();
      await adminDb.collection('jobs').doc(jobId).update({
        recentLogs: [
          initialLog,
          {
            ts: ts2,
            level: dispatchError ? 'warn' : 'info',
            stage: 'queued',
            message: dispatchError
              ? `${dispatchError} — queued for automatic GitHub Actions OIDC pickup (runs every 5 min).`
              : 'Queued for automatic GitHub Actions OIDC runner pickup (or add a GitHub PAT in Settings for instant <2s trigger).',
          },
        ],
        updatedAt: ts2,
      });
    }

    return res.status(201).json({
      jobId,
      status: dispatchMode === 'instant' ? 'dispatched' : 'queued',
      dispatchMode,
      dispatchError: dispatchError || undefined,
    });
  } catch (err) {
    console.error('Error creating job:', err);
    return res.status(500).json({ error: err.message || 'Failed to start production job.' });
  }
});

// Sync active job against GitHub Actions public workflow runs API
app.post('/api/jobs/:jobId/sync', verifyUser, async (req, res) => {
  try {
    const jobRef = adminDb.collection('jobs').doc(req.params.jobId);
    const snap = await jobRef.get();
    if (!snap.exists) {
      return res.status(404).json({ error: 'Job not found.' });
    }
    const job = snap.data();
    if (job.ownerId !== req.user.uid) {
      return res.status(403).json({ error: 'Forbidden.' });
    }

    const ghRes = await fetch(
      `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/actions/workflows/${GITHUB_WORKFLOW}/runs?per_page=8`,
      {
        headers: {
          Accept: 'application/vnd.github+json',
          'User-Agent': 'opuscar-studio',
        },
      }
    );
    if (!ghRes.ok) {
      return res.json({ synced: false, status: job.status });
    }
    const ghData = await ghRes.json();
    const runs = ghData.workflow_runs || [];
    const matched = job.githubRunId
      ? runs.find((r) => String(r.id) === String(job.githubRunId))
      : null;

    if (
      matched &&
      matched.status === 'completed' &&
      !['completed', 'failed'].includes(job.status)
    ) {
      const ts = nowIso();
      const conclusion = matched.conclusion || 'failure';
      const logs = Array.isArray(job.recentLogs) ? job.recentLogs.slice(-79) : [];
      logs.push({
        ts,
        level: conclusion === 'success' ? 'info' : 'error',
        stage: 'sync',
        message: `GitHub Actions run #${matched.run_number} ended with conclusion: ${conclusion}.`,
      });
      await jobRef.update({
        status: conclusion === 'success' ? job.status : 'failed',
        currentStage: `Runner ${conclusion}`,
        errorMessage: conclusion === 'success' ? job.errorMessage : `GitHub Actions run ended with status: ${conclusion}`,
        recentLogs: logs,
        updatedAt: ts,
      });
    }

    return res.json({
      synced: true,
      githubRun: matched
        ? { id: matched.id, status: matched.status, conclusion: matched.conclusion, html_url: matched.html_url }
        : null,
    });
  } catch (err) {
    return res.status(500).json({ error: err.message });
  }
});

// Retry / Resume a failed or queued job from its last saved checkpoint
app.post('/api/jobs/:jobId/retry', verifyUser, async (req, res) => {
  try {
    const jobId = String(req.params.jobId || '').trim();
    const jobRef = adminDb.collection('jobs').doc(jobId);
    const snap = await jobRef.get();
    if (!snap.exists) {
      return res.status(404).json({ error: 'Job not found.' });
    }
    const job = snap.data();
    if (job.ownerId !== req.user.uid) {
      return res.status(403).json({ error: 'Forbidden.' });
    }
    if (job.status === 'completed') {
      return res.status(400).json({ error: 'This production is already completed.' });
    }
    if (['initializing', 'planning', 'building', 'rendering', 'uploading'].includes(job.status)) {
      return res.status(400).json({
        error: `Job is currently "${job.status}". Tap Sync first if the GitHub Actions runner already exited.`,
      });
    }

    // Resolve provider baseUrl (prefer stored job.baseUrl, fall back to providerName/modelId or userSettings)
    let baseUrl = String(req.body?.baseUrl || job.baseUrl || '').trim();
    const modelId = String(req.body?.modelId || job.modelId || 'nvidia/nemotron-3.5-lightning-30b-a3b').trim();
    if (!baseUrl) {
      const pname = String(job.providerName || '').toLowerCase();
      if (pname.includes('kie') || modelId === 'deepseek-v4-1-flash' || modelId === 'kimi-k3') {
        baseUrl = 'https://api.kie.ai/openai/v1/responses';
      } else if (pname.includes('openrouter')) {
        baseUrl = 'https://openrouter.ai/api/v1';
      } else if (pname.includes('openai')) {
        baseUrl = 'https://api.openai.com/v1';
      } else if (pname.includes('deepseek')) {
        baseUrl = 'https://api.deepseek.com/v1';
      } else {
        const setSnap = await adminDb.collection('userSettings').doc(req.user.uid).get();
        baseUrl = (setSnap.exists && setSnap.data()?.baseUrl) || 'https://integrate.api.nvidia.com/v1';
      }
    }

    const accountCreds = await loadAccountCredentials(req.user.uid);
    const apiKey = resolveProviderApiKey(baseUrl, cleanKeyInput(req.body?.apiKey), accountCreds);
    const kieApiKey = cleanKeyInput(req.body?.kieApiKey) || accountCreds.kieApiKey;
    const githubToken = cleanKeyInput(req.body?.githubToken) || accountCreds.githubToken;

    const hasKieCheckpoint = Array.isArray(job.checkpointKieUrls) && job.checkpointKieUrls.length > 0;
    const hasFilmCheckpoint = Boolean(String(job.checkpointFilmJs || '').trim());
    const hasScriptCheckpoint = Boolean(
      String(job.resolvedScript || '').trim() &&
        (job.checkpointStage || ['ai_auto', 'title_only'].includes(job.mode))
    );

    const needsLlm = !hasFilmCheckpoint && job.mode !== 'title_and_script';
    if (needsLlm && !apiKey) {
      return res.status(400).json({
        error: 'An AI API key is required to resume this stage. Add and verify your key under API & Keys first.',
      });
    }
    if (needsLlm) {
      if (baseUrl.includes('integrate.api.nvidia.com') && !apiKey.startsWith('nvapi-')) {
        return res.status(400).json({
          error: `NVIDIA NIM requires an "nvapi-..." key. Update your key under API & Keys before resuming.`,
        });
      }
      const preflight = await probeLlmModelFirstToken({ baseUrl, apiKey, modelId, timeoutMs: 15000 });
      if (!preflight.ok) {
        return res.status(400).json({
          error: `Pre-flight check stopped before resuming runner: ${preflight.error}`,
        });
      }
    }

    const resumeLabel = hasKieCheckpoint
      ? 'Audio & Render (skipping LLM + Kie.ai)'
      : hasFilmCheckpoint
      ? 'Media & Render (skipping LLM)'
      : hasScriptCheckpoint
      ? 'Film Coding (keeping saved script)'
      : 'Script Planning';
    const resumeProgress = hasKieCheckpoint ? 60 : hasFilmCheckpoint ? 54 : hasScriptCheckpoint ? 34 : 4;

    const ts = nowIso();
    const appOrigin = getBaseOrigin(req);

    // Refresh transient secrets for the resumed runner claim
    await adminDb.collection('jobSecrets').doc(jobId).set({
      jobId,
      ownerId: req.user.uid,
      baseUrl,
      apiKey,
      kieApiKey: job.kieEnabled ? kieApiKey : '',
      claimed: false,
      createdAt: ts,
    });

    // Preserve completed planSteps and reset failed/in_progress steps to pending
    const existingSteps = Array.isArray(job.planSteps) && job.planSteps.length > 0
      ? job.planSteps.map((s) =>
          s.status === 'done'
            ? s
            : { ...s, status: 'pending', detail: s.id === 'init' ? 'Resuming production runner' : '', updatedAt: ts }
        )
      : initialPlanSteps('queue');

    const logs = Array.isArray(job.recentLogs) ? job.recentLogs.slice(-76) : [];
    logs.push({
      ts,
      level: 'info',
      stage: 'retry',
      message: `Resuming from checkpoint: ${resumeLabel} (${modelId})...`,
    });

    await jobRef.update({
      status: 'queued',
      progress: resumeProgress,
      baseUrl,
      modelId,
      currentStage: `Resuming from ${resumeLabel}`,
      errorMessage: '',
      planSteps: existingSteps,
      recentLogs: logs,
      updatedAt: ts,
    });

    let dispatchMode = 'queue';
    let dispatchError = '';
    if (githubToken) {
      try {
        const ghRes = await fetch(
          `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/actions/workflows/${GITHUB_WORKFLOW}/dispatches`,
          {
            method: 'POST',
            headers: {
              Authorization: `Bearer ${githubToken}`,
              Accept: 'application/vnd.github+json',
              'X-GitHub-Api-Version': '2022-11-28',
              'Content-Type': 'application/json',
              'User-Agent': 'opuscar-studio',
            },
            body: JSON.stringify({
              ref: 'main',
              inputs: {
                job_id: jobId,
                app_url: appOrigin,
              },
            }),
          }
        );
        if (ghRes.status === 204 || ghRes.ok) {
          dispatchMode = 'instant';
          const ts2 = nowIso();
          logs.push({
            ts: ts2,
            level: 'success',
            stage: 'dispatched',
            message: `Resumed on GitHub Actions instantly (${resumeLabel})! Runner is starting up...`,
          });
          await jobRef.update({
            status: 'dispatched',
            progress: Math.max(8, resumeProgress),
            dispatchMode: 'instant',
            currentStage: `Dispatched resume · ${resumeLabel}`,
            recentLogs: logs.slice(-80),
            updatedAt: ts2,
          });
        } else {
          const errText = await ghRes.text();
          dispatchError = `GitHub dispatch returned ${ghRes.status}: ${errText.slice(0, 180)}`;
        }
      } catch (err) {
        dispatchError = `Instant dispatch error: ${err.message}`;
      }
    }

    if (dispatchMode === 'queue') {
      const ts2 = nowIso();
      logs.push({
        ts: ts2,
        level: dispatchError ? 'warn' : 'info',
        stage: 'queued',
        message: dispatchError
          ? `${dispatchError} — queued for automatic pickup.`
          : 'Queued for automatic GitHub Actions runner pickup (verify a GitHub PAT in API & Keys for instant <2s starts).',
      });
      await jobRef.update({
        dispatchMode: 'queue',
        recentLogs: logs.slice(-80),
        updatedAt: ts2,
      });
    }

    return res.json({
      jobId,
      resumedFrom: resumeLabel,
      status: dispatchMode === 'instant' ? 'dispatched' : 'queued',
      dispatchMode,
      dispatchError: dispatchError || undefined,
    });
  } catch (err) {
    console.error('Error retrying job:', err);
    return res.status(500).json({ error: err.message || 'Failed to retry job.' });
  }
});

// Delete a user's job
app.delete('/api/jobs/:jobId', verifyUser, async (req, res) => {
  try {
    const jobRef = adminDb.collection('jobs').doc(req.params.jobId);
    const snap = await jobRef.get();
    if (!snap.exists) {
      return res.status(404).json({ error: 'Job not found.' });
    }
    if (snap.data().ownerId !== req.user.uid) {
      return res.status(403).json({ error: 'Forbidden.' });
    }
    await jobRef.delete();
    await adminDb.collection('jobSecrets').doc(req.params.jobId).delete().catch(() => {});
    return res.json({ deleted: true });
  } catch (err) {
    return res.status(500).json({ error: err.message });
  }
});

// --- GitHub Actions OIDC Runner Routes ---

app.post('/api/runner/peek-queue', verifyGithubOidc, async (_req, res) => {
  try {
    const qSnap = await adminDb
      .collection('jobs')
      .where('status', 'in', ['queued', 'dispatched'])
      .limit(1)
      .get();
    return res.json({ hasJob: !qSnap.empty });
  } catch (err) {
    return res.status(500).json({ error: err.message });
  }
});

async function performClaim(jobId, githubRunId, githubRunUrl) {
  const jobRef = adminDb.collection('jobs').doc(jobId);
  const jobSnap = await jobRef.get();
  if (!jobSnap.exists) return null;
  const job = jobSnap.data();

  const secRef = adminDb.collection('jobSecrets').doc(jobId);
  const secSnap = await secRef.get();
  const sec = secSnap.exists ? secSnap.data() : {};

  // Immediately scrub transient API keys after one-time claim
  if (secSnap.exists) {
    await secRef.delete().catch(() => {});
  }

  const ts = nowIso();
  const logs = Array.isArray(job.recentLogs) ? job.recentLogs.slice(-79) : [];
  logs.push({
    ts,
    level: 'success',
    stage: 'initializing',
    message: `GitHub Actions runner claimed job (Run #${githubRunId || 'live'}). Transient credentials consumed & purged.`,
  });

  await jobRef.update({
    status: 'initializing',
    progress: Math.max(10, Number(job.progress) || 10),
    currentStage: 'Runner connected · Restoring pre-cached Lemo-Opuscar stack',
    githubRunId: String(githubRunId || ''),
    githubRunUrl: String(githubRunUrl || job.githubRunUrl || ''),
    recentLogs: logs,
    updatedAt: ts,
  });

  return {
    jobId,
    mode: job.mode,
    inputTitle: job.inputTitle,
    inputScript: job.inputScript,
    inputPrompt: job.inputPrompt,
    resolvedTitle: job.resolvedTitle || '',
    resolvedScript: job.resolvedScript || '',
    checkpointStage: job.checkpointStage || '',
    checkpointKiePrompts: Array.isArray(job.checkpointKiePrompts) ? job.checkpointKiePrompts : [],
    checkpointFilmJs: job.checkpointFilmJs || '',
    checkpointKieUrls: Array.isArray(job.checkpointKieUrls) ? job.checkpointKieUrls : [],
    styleSlug: job.styleSlug,
    styleName: job.styleName,
    aspectRatio: job.aspectRatio,
    durationSec: job.durationSec,
    quality: job.quality,
    voiceMode: job.voiceMode,
    ttsVoice: job.ttsVoice || 'af_heart',
    providerName: job.providerName,
    modelId: job.modelId,
    kieEnabled: job.kieEnabled,
    kieModelId: job.kieModelId,
    baseUrl: sec.baseUrl || job.baseUrl || 'https://integrate.api.nvidia.com/v1',
    apiKey: sec.apiKey || '',
    kieApiKey: sec.kieApiKey || '',
  };
}

app.post('/api/runner/claim', verifyGithubOidc, async (req, res) => {
  try {
    const jobId = String(req.body?.jobId || '').trim();
    if (!jobId) return res.status(400).json({ error: 'jobId required' });
    const claimed = await performClaim(jobId, req.body?.githubRunId, req.body?.githubRunUrl);
    if (!claimed) return res.status(204).end();
    return res.json({ job: claimed });
  } catch (err) {
    console.error('Runner claim error:', err);
    return res.status(500).json({ error: err.message });
  }
});

app.post('/api/runner/claim-next', verifyGithubOidc, async (req, res) => {
  try {
    const qSnap = await adminDb
      .collection('jobs')
      .where('status', 'in', ['queued', 'dispatched'])
      .limit(10)
      .get();
    if (qSnap.empty) return res.status(204).end();
    const docs = qSnap.docs.sort((a, b) =>
      String(a.data().createdAt || '').localeCompare(String(b.data().createdAt || ''))
    );
    const nextDoc = docs[0];
    const claimed = await performClaim(nextDoc.id, req.body?.githubRunId, req.body?.githubRunUrl);
    if (!claimed) return res.status(204).end();
    return res.json({ job: claimed });
  } catch (err) {
    console.error('Runner claim-next error:', err);
    return res.status(500).json({ error: err.message });
  }
});

app.post('/api/runner/update', verifyGithubOidc, async (req, res) => {
  try {
    const body = req.body || {};
    const jobId = String(body.jobId || '').trim();
    if (!jobId) return res.status(400).json({ error: 'jobId required' });

    const jobRef = adminDb.collection('jobs').doc(jobId);
    const snap = await jobRef.get();
    if (!snap.exists) return res.status(404).json({ error: 'Job not found' });

    const current = snap.data();
    const patch = { updatedAt: nowIso() };

    const allowedFields = [
      'status',
      'progress',
      'currentStage',
      'planSteps',
      'resolvedTitle',
      'resolvedScript',
      'checkpointStage',
      'checkpointKiePrompts',
      'checkpointFilmJs',
      'checkpointKieUrls',
      'githubRunId',
      'githubRunUrl',
      'videoUrl',
      'downloadUrl',
      'posterUrl',
      'hfRepo',
      'hfPath',
      'fileSizeBytes',
      'errorMessage',
      'completedAt',
    ];
    for (const key of allowedFields) {
      if (body[key] !== undefined) {
        patch[key] = body[key];
      }
    }

    if (body.log && typeof body.log === 'object') {
      const logs = Array.isArray(current.recentLogs) ? [...current.recentLogs] : [];
      logs.push({
        ts: String(body.log.ts || nowIso()),
        level: String(body.log.level || 'info'),
        stage: String(body.log.stage || patch.status || current.status || 'agent'),
        message: String(body.log.message || '').slice(0, 400),
      });
      patch.recentLogs = logs.slice(-80);
    }

    await jobRef.update(patch);
    return res.json({ ok: true });
  } catch (err) {
    console.error('Runner update error:', err);
    return res.status(500).json({ error: err.message });
  }
});

// Serve built SPA static assets (with immutable cache for pre-generated 7KB WebP style thumbnails)
const distDir = path.join(__dirname, 'dist');
app.use(
  '/style-thumbs',
  express.static(path.join(distDir, 'style-thumbs'), {
    maxAge: '30d',
    immutable: true,
  })
);
app.use(express.static(distDir));
app.get('*', (_req, res) => {
  res.sendFile(path.join(distDir, 'index.html'));
});

const port = Number(process.env.PORT || 8080);
const host = process.env.K_SERVICE ? '0.0.0.0' : '127.0.0.1';
app.listen(port, host, () => {
  console.log(`Opuscar Studio running at http://localhost:${port}`);
});
