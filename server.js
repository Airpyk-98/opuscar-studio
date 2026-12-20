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
    { id: 'compose', label: 'Hermes Agent: Author Deterministic Film Code', status: 'pending', detail: '', updatedAt: ts },
    { id: 'verify', label: 'Render Style Stills & Self-Check Frames', status: 'pending', detail: '', updatedAt: ts },
    { id: 'audio', label: 'Synthesize Soundtrack & Cues', status: 'pending', detail: '', updatedAt: ts },
    { id: 'render', label: 'Capture Frames & Master Audio (-14 LUFS)', status: 'pending', detail: '', updatedAt: ts },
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

// Verify Kie.ai API key & credits (key is never stored)
app.post('/api/kie/check', verifyUser, async (req, res) => {
  const kieApiKey = typeof req.body?.kieApiKey === 'string' ? req.body.kieApiKey.trim() : '';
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
    if (resp.ok && parsed && (parsed.code === 200 || parsed.data !== undefined)) {
      return res.json({
        valid: true,
        credits: parsed.data ?? null,
        message: 'Kie.ai API key verified.',
      });
    }
    if (resp.status === 401 || resp.status === 403 || parsed?.code === 401) {
      return res.status(400).json({ valid: false, error: 'Kie.ai rejected this API key (401 Unauthorized).' });
    }
    return res.json({
      valid: true,
      credits: null,
      message: 'Kie.ai key saved for this session (live balance check unavailable).',
    });
  } catch (err) {
    return res.json({
      valid: true,
      credits: null,
      message: 'Kie.ai key saved for this session.',
    });
  }
});

// Verify NVIDIA NIM / OpenAI-compatible API key & model live (key is never stored)
app.post('/api/llm/check', verifyUser, async (req, res) => {
  const baseUrl = String(req.body?.baseUrl || 'https://integrate.api.nvidia.com/v1').trim().replace(/\/+$/, '');
  const modelId = String(req.body?.modelId || 'z-ai/glm-5.3-flash').trim();
  let apiKey = String(req.body?.apiKey || '').trim().replace(/^["']|["']$/g, '');
  if (apiKey.toLowerCase().startsWith('bearer ')) apiKey = apiKey.slice(7).trim();
  apiKey = apiKey.replace(/\s+/g, '');

  if (!apiKey || apiKey.length < 8) {
    return res.status(400).json({ valid: false, error: 'Please enter an API key first.' });
  }
  if (baseUrl.includes('integrate.api.nvidia.com') && !apiKey.startsWith('nvapi-')) {
    return res.status(400).json({
      valid: false,
      error: `NVIDIA NIM keys start with "nvapi-". Your key starts with "${apiKey.slice(0, 6)}...". Switch Provider Preset if this is an OpenAI, DeepSeek, or OpenRouter key.`,
    });
  }

  const endpoint = baseUrl.endsWith('/chat/completions') ? baseUrl : `${baseUrl}/chat/completions`;
  try {
    const resp = await fetch(endpoint, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${apiKey}`,
        'Content-Type': 'application/json',
        Accept: 'application/json',
        'User-Agent': 'OpuscarStudio/1.0',
      },
      body: JSON.stringify({
        model: modelId,
        messages: [{ role: 'user', content: 'Say OK' }],
        max_tokens: 5,
      }),
    });
    const text = await resp.text();
    if (resp.ok) {
      return res.json({
        valid: true,
        workingModel: modelId,
        message: `Connected! Model "${modelId}" responded cleanly.`,
      });
    }
    return res.status(400).json({
      valid: false,
      error: `HTTP ${resp.status} for "${modelId}": ${text.slice(0, 260)}`,
    });
  } catch (err) {
    return res.status(400).json({
      valid: false,
      error: `Connection failed to ${endpoint}: ${err.message}`,
    });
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
    const inputScript = String(body.inputScript || '').trim().slice(0, 20000);
    const inputPrompt = String(body.inputPrompt || '').trim().slice(0, 2000);

    if (mode === 'title_only' && !inputTitle) {
      return res.status(400).json({ error: 'Please enter a video title for Title Only mode.' });
    }
    if (mode === 'title_and_script' && (!inputTitle || !inputScript)) {
      return res.status(400).json({ error: 'Please enter both a title and a script.' });
    }

    const styleSlug = String(body.styleSlug || 'stick-explainer').trim().slice(0, 64);
    const styleName = String(body.styleName || 'Stick-figure Explainer').trim().slice(0, 120);
    const styleCategory = String(body.styleCategory || 'Sketch & Board').trim().slice(0, 80);
    const aspectRatio = ['16:9', '9:16', '1:1', '4:5'].includes(body.aspectRatio)
      ? body.aspectRatio
      : '16:9';
    const durationSec = Math.max(10, Math.min(180, Number(body.durationSec) || 30));
    const quality = ['720p24', '1080p24', '1080p30', '1080p60'].includes(body.quality)
      ? body.quality
      : '1080p24';
    const voiceMode = ['auto', 'silent'].includes(body.voiceMode) ? body.voiceMode : 'auto';
    const providerName = String(body.providerName || 'NVIDIA NIM').trim().slice(0, 64);
    const baseUrl = String(body.baseUrl || 'https://integrate.api.nvidia.com/v1').trim().slice(0, 256);
    const modelId = String(body.modelId || 'deepseek-ai/deepseek-v4.1-flash').trim().slice(0, 140);
    const apiKey = String(body.apiKey || '').trim().slice(0, 512);
    const kieEnabled = Boolean(body.kieEnabled);
    const kieApiKey = String(body.kieApiKey || '').trim().slice(0, 512);
    const kieModelId = String(body.kieModelId || '').trim().slice(0, 140);
    const kieModelPrice = String(body.kieModelPrice || '').trim().slice(0, 64);
    const githubToken = String(body.githubToken || '').trim().slice(0, 512);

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
      message: `Task logged (${styleName} · ${aspectRatio} · ${durationSec}s · ${quality}). Preparing GitHub Actions dispatch...`,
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
      providerName,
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
    styleSlug: job.styleSlug,
    styleName: job.styleName,
    aspectRatio: job.aspectRatio,
    durationSec: job.durationSec,
    quality: job.quality,
    voiceMode: job.voiceMode,
    providerName: job.providerName,
    modelId: job.modelId,
    kieEnabled: job.kieEnabled,
    kieModelId: job.kieModelId,
    baseUrl: sec.baseUrl || 'https://integrate.api.nvidia.com/v1',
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

// Serve built SPA static assets
const distDir = path.join(__dirname, 'dist');
app.use(express.static(distDir));
app.get('*', (_req, res) => {
  res.sendFile(path.join(distDir, 'index.html'));
});

const port = Number(process.env.PORT || 8080);
const host = process.env.K_SERVICE ? '0.0.0.0' : '127.0.0.1';
app.listen(port, host, () => {
  console.log(`Opuscar Studio running at http://localhost:${port}`);
});
