import React, { useEffect, useMemo, useState } from 'react';
import { onAuthStateChanged, type User } from 'firebase/auth';
import {
  collection,
  doc,
  onSnapshot,
  query,
  setDoc,
  where,
  type Unsubscribe,
} from 'firebase/firestore';
import {
  Activity,
  Clapperboard,
  FileText,
  Maximize2,
  Moon,
  Play,
  Search,
  Settings,
  Sliders,
  Sparkles,
  Sun,
  Type,
  Wand2,
  X,
} from 'lucide-react';
import {
  auth,
  db,
  getStandaloneUrl,
  handleFirestoreError,
  OperationType,
  signInWithGoogle,
  signOutUser,
} from './firebase';
import { LEMO_CATEGORIES, LEMO_STYLES, type LemoStyle } from './data/lemoStyles';
import { getLowestPriceKieModel, KIE_MODELS } from './data/kieModels';
import { LiveJobMonitor } from './components/LiveJobMonitor';
import { SettingsPanel } from './components/SettingsPanel';
import { AccountLibrarySheet } from './components/AccountLibrarySheet';
import {
  KOKORO_VOICES,
  PROVIDER_PRESETS,
  type AspectRatio,
  type CreationMode,
  type SavedAccountCredentials,
  type UserStudioSettings,
  type VideoJob,
  type VideoQuality,
  type VoiceMode,
} from './types';

type TabKey = 'studio' | 'productions' | 'settings';

const EMPTY_SAVED_CREDS: SavedAccountCredentials = {
  hasApiKey: false,
  apiKeyPreview: '',
  hasKieApiKey: false,
  kieApiKeyPreview: '',
  hasGithubToken: false,
  githubTokenPreview: '',
};

const DEFAULT_SETTINGS: UserStudioSettings = {
  providerName: 'NVIDIA NIM',
  baseUrl: 'https://integrate.api.nvidia.com/v1',
  modelId: 'nvidia/nemotron-3.5-lightning-30b-a3b',
  kieSelectedModel: getLowestPriceKieModel('image').id,
  kieAutoLowestPrice: true,
  kieModality: 'image',
  kieImageMode: 'required_only',
  defaultAspectRatio: '16:9',
  defaultDurationSec: 30,
  defaultQuality: '1080p24',
  defaultStyleSlug: 'stick-explainer',
};

const ASPECT_OPTIONS: { id: AspectRatio; label: string; sub: string; w: number; h: number }[] = [
  { id: '16:9', label: '16:9', sub: 'Widescreen', w: 28, h: 16 },
  { id: '9:16', label: '9:16', sub: 'Vertical', w: 16, h: 28 },
  { id: '1:1', label: '1:1', sub: 'Square', w: 22, h: 22 },
  { id: '4:5', label: '4:5', sub: 'Portrait', w: 18, h: 23 },
];

const QUALITY_OPTIONS: { id: VideoQuality; title: string; sub: string }[] = [
  { id: '720p24', title: 'Draft 720p', sub: '24 fps · Fastest render' },
  { id: '1080p24', title: 'Standard 1080p', sub: '24 fps · Film cadence' },
  { id: '1080p30', title: 'High 1080p', sub: '30 fps · Smooth social' },
  { id: '1080p60', title: 'Cinema 1080p', sub: '60 fps · Ultra fluid' },
];

const DURATION_CHIPS = [30, 60, 120, 300, 600, 900, 1200];

function formatDuration(sec: number): string {
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return s === 0 ? `${m}m` : `${m}m ${s}s`;
}

export function App() {
  const [theme, setTheme] = useState<'light' | 'dark'>(() =>
    window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  );
  const [tab, setTab] = useState<TabKey>('studio');
  const [user, setUser] = useState<User | null>(null);
  const [authPopupFallback, setAuthPopupFallback] = useState(false);
  const [libraryOpen, setLibraryOpen] = useState(false);

  // Studio Composer State
  const [mode, setMode] = useState<CreationMode>('ai_auto');
  const [inputTitle, setInputTitle] = useState('');
  const [inputScript, setInputScript] = useState('');
  const [inputPrompt, setInputPrompt] = useState('');
  const [styleSlug, setStyleSlug] = useState('stick-explainer');
  const [styleSearch, setStyleSearch] = useState('');
  const [styleCategory, setStyleCategory] = useState<string>('Featured');
  const [previewStyle, setPreviewStyle] = useState<LemoStyle | null>(null);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>('16:9');
  const [durationSec, setDurationSec] = useState<number>(30);
  const [quality, setQuality] = useState<VideoQuality>('1080p24');
  const [voiceMode, setVoiceMode] = useState<VoiceMode>('auto');
  const [ttsVoice, setTtsVoice] = useState<string>(() => {
    try {
      return localStorage.getItem('opuscar_tts_voice') || 'af_heart';
    } catch {
      return 'af_heart';
    }
  });

  // Settings & Account-Saved Credentials
  const [settings, setSettings] = useState<UserStudioSettings>(DEFAULT_SETTINGS);
  const [apiKey, setApiKey] = useState('');
  const [kieApiKey, setKieApiKey] = useState('');
  const [githubToken, setGithubToken] = useState('');
  const [savedCreds, setSavedCreds] = useState<SavedAccountCredentials>(EMPTY_SAVED_CREDS);
  const [savingPrefs, setSavingPrefs] = useState(false);

  // Realtime Jobs from Firestore
  const [jobs, setJobs] = useState<VideoJob[]>([]);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [banner, setBanner] = useState<{ type: 'error' | 'info' | 'success'; text: string } | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  useEffect(() => {
    if (!previewStyle) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPreviewStyle(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [previewStyle]);

  // Auth, Scoped Firestore Listeners & Encrypted Account Credentials Sync
  useEffect(() => {
    let unsubJobs: Unsubscribe | null = null;
    let unsubSettings: Unsubscribe | null = null;

    const unsubAuth = onAuthStateChanged(auth, (currentUser) => {
      unsubJobs?.();
      unsubSettings?.();
      unsubJobs = null;
      unsubSettings = null;
      setUser(currentUser);

      if (!currentUser) {
        setJobs([]);
        setSavedCreds(EMPTY_SAVED_CREDS);
        return;
      }

      // Fetch masked status of credentials saved on this account
      currentUser
        .getIdToken()
        .then((tok) =>
          fetch('/api/account/credentials', {
            headers: { Authorization: `Bearer ${tok}` },
          })
        )
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data && typeof data.hasApiKey === 'boolean') {
            setSavedCreds(data);
          }
        })
        .catch(() => {});

      const jobsQuery = query(
        collection(db, 'jobs'),
        where('ownerId', '==', currentUser.uid)
      );
      unsubJobs = onSnapshot(
        jobsQuery,
        (snap) => {
          const list: VideoJob[] = snap.docs.map((d) => ({
            id: d.id,
            ...(d.data() as Omit<VideoJob, 'id'>),
          }));
          list.sort((a, b) => String(b.createdAt || '').localeCompare(String(a.createdAt || '')));
          setJobs(list);
        },
        (err) => handleFirestoreError(err, OperationType.LIST, 'jobs')
      );

      unsubSettings = onSnapshot(
        doc(db, 'userSettings', currentUser.uid),
        (snap) => {
          if (snap.exists()) {
            const data = snap.data() as Partial<UserStudioSettings>;
            setSettings((prev) => ({ ...prev, ...data }));
            if (data.defaultAspectRatio) setAspectRatio(data.defaultAspectRatio);
            if (data.defaultDurationSec) setDurationSec(Number(data.defaultDurationSec));
            if (data.defaultQuality) setQuality(data.defaultQuality);
            if (data.defaultStyleSlug) setStyleSlug(data.defaultStyleSlug);
          }
        },
        (err) => handleFirestoreError(err, OperationType.GET, `userSettings/${currentUser.uid}`)
      );
    });

    return () => {
      unsubAuth();
      unsubJobs?.();
      unsubSettings?.();
    };
  }, []);

  const selectedStyle = useMemo(
    () => LEMO_STYLES.find((s) => s.slug === styleSlug) || LEMO_STYLES[0],
    [styleSlug]
  );

  const filteredStyles = useMemo(() => {
    const q = styleSearch.trim().toLowerCase();
    return LEMO_STYLES.filter((s) => {
      const matchSearch =
        !q ||
        s.name.toLowerCase().includes(q) ||
        s.slug.toLowerCase().includes(q) ||
        s.category.toLowerCase().includes(q) ||
        s.demo.toLowerCase().includes(q);
      if (!matchSearch) return false;
      if (q) return true;
      if (styleCategory === 'Featured') return s.featured;
      if (styleCategory === 'All') return true;
      return s.category === styleCategory;
    });
  }, [styleSearch, styleCategory]);

  const activeRunningJob = useMemo(
    () => jobs.find((j) => !['completed', 'failed'].includes(j.status)) || null,
    [jobs]
  );
  const uploadedCount = useMemo(
    () => jobs.filter((j) => j.status === 'completed' && Boolean(j.videoUrl)).length,
    [jobs]
  );

  const isKieLlm = settings.baseUrl.includes('api.kie.ai');
  const hasAnyKieKey = Boolean(kieApiKey.trim() || savedCreds.hasKieApiKey);
  const hasAnyApiKey = Boolean(apiKey.trim() || savedCreds.hasApiKey || (isKieLlm && hasAnyKieKey));

  const activeKieModel = useMemo(() => {
    if (!hasAnyKieKey) return null;
    if (settings.kieAutoLowestPrice) return getLowestPriceKieModel(settings.kieModality);
    return KIE_MODELS.find((m) => m.id === settings.kieSelectedModel) || getLowestPriceKieModel(settings.kieModality);
  }, [hasAnyKieKey, settings.kieAutoLowestPrice, settings.kieModality, settings.kieSelectedModel]);

  const ensureSignedIn = async (): Promise<User | null> => {
    if (auth.currentUser) return auth.currentUser;
    try {
      setAuthPopupFallback(false);
      const signedIn = await signInWithGoogle();
      return signedIn;
    } catch (err: unknown) {
      const code = (err as { code?: string })?.code || '';
      if (
        window.self !== window.top ||
        ['auth/popup-blocked', 'auth/popup-closed-by-user', 'auth/cancelled-popup-request', 'auth/unauthorized-domain'].includes(code)
      ) {
        setAuthPopupFallback(true);
      }
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Sign-in was cancelled or blocked.',
      });
      return null;
    }
  };

  const handleRunProduction = async () => {
    setBanner(null);
    if (mode !== 'title_and_script' && !hasAnyApiKey) {
      setBanner({
        type: 'error',
        text: 'AI Full Auto and Title Only require an AI API key. Add and save your key under API & Keys first.',
      });
      setTab('settings');
      return;
    }
    if (mode === 'title_only' && !inputTitle.trim()) {
      setBanner({ type: 'error', text: 'Please enter a video title for Title Only mode.' });
      return;
    }
    if (mode === 'title_and_script' && (!inputTitle.trim() || !inputScript.trim())) {
      setBanner({ type: 'error', text: 'Please provide both a title and a script.' });
      return;
    }

    const signedInUser = await ensureSignedIn();
    if (!signedInUser) return;

    setSubmitting(true);
    try {
      const idToken = await signedInUser.getIdToken();
      const resp = await fetch('/api/jobs/run', {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${idToken}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          mode,
          inputTitle: inputTitle.trim(),
          inputScript: inputScript.trim(),
          inputPrompt: inputPrompt.trim(),
          styleSlug: selectedStyle.slug,
          styleName: selectedStyle.name,
          styleCategory: selectedStyle.category,
          styleNeedsImageGen: selectedStyle.needsImageGen,
          aspectRatio,
          durationSec,
          quality,
          voiceMode,
          ttsVoice,
          providerName: settings.providerName,
          baseUrl: settings.baseUrl,
          modelId: settings.modelId,
          apiKey: apiKey.trim(),
          kieImageMode: settings.kieImageMode || 'required_only',
          kieEnabled: Boolean(
            hasAnyKieKey &&
              activeKieModel &&
              ((settings.kieImageMode || 'required_only') === 'always' ||
                ((settings.kieImageMode || 'required_only') === 'required_only' && selectedStyle.needsImageGen))
          ),
          kieApiKey: kieApiKey.trim(),
          kieModelId: activeKieModel?.id || '',
          kieModelPrice: activeKieModel?.priceLabel || '',
          githubToken: githubToken.trim(),
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(data.error || 'Failed to launch production job.');
      }
      // Refresh saved credentials summary if any keys were newly entered
      if (apiKey.trim() || kieApiKey.trim() || githubToken.trim()) {
        fetch('/api/account/credentials', { headers: { Authorization: `Bearer ${idToken}` } })
          .then((r) => (r.ok ? r.json() : null))
          .then((c) => c && setSavedCreds(c))
          .catch(() => {});
        setApiKey('');
        setKieApiKey('');
        setGithubToken('');
      }
      setSelectedJobId(data.jobId);
      setTab('productions');
      if (data.dispatchError) {
        setBanner({
          type: 'error',
          text: `Job logged at 4% (queued), but instant GitHub trigger failed: ${data.dispatchError}. Verify your GitHub token in API & Keys for instant <2s starts.`,
        });
      } else {
        setBanner({
          type: 'success',
          text:
            data.dispatchMode === 'instant'
              ? 'Production dispatched! Live progress and logs are streaming below.'
              : 'Production logged & queued for automatic runner pickup. Add a verified GitHub token in API & Keys for instant <2s trigger.',
        });
      }
    } catch (err) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Unable to start production.',
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleSavePreferences = async () => {
    const signedInUser = await ensureSignedIn();
    if (!signedInUser) return;
    setSavingPrefs(true);
    setBanner(null);
    const payload: UserStudioSettings = {
      ownerId: signedInUser.uid,
      providerName: settings.providerName,
      baseUrl: settings.baseUrl,
      modelId: settings.modelId,
      kieSelectedModel: activeKieModel?.id || settings.kieSelectedModel,
      kieAutoLowestPrice: settings.kieAutoLowestPrice,
      kieModality: settings.kieModality,
      kieImageMode: settings.kieImageMode || 'required_only',
      defaultAspectRatio: aspectRatio,
      defaultDurationSec: durationSec,
      defaultQuality: quality,
      defaultStyleSlug: styleSlug,
      updatedAt: new Date().toISOString(),
    };
    try {
      await setDoc(doc(db, 'userSettings', signedInUser.uid), payload, { merge: true });
      const idToken = await signedInUser.getIdToken();
      if (apiKey.trim() || kieApiKey.trim() || githubToken.trim()) {
        const credRes = await fetch('/api/account/credentials', {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${idToken}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            apiKey: apiKey.trim() || undefined,
            kieApiKey: kieApiKey.trim() || undefined,
            githubToken: githubToken.trim() || undefined,
          }),
        });
        const credData = await credRes.json();
        if (!credRes.ok) {
          throw new Error(credData.error || 'Failed to save encrypted credentials.');
        }
        setSavedCreds(credData);
        setApiKey('');
        setKieApiKey('');
        setGithubToken('');
      }
      setBanner({ type: 'success', text: 'Credentials & studio preferences saved to your account.' });
    } catch (err) {
      if (err instanceof Error && err.message.includes('permission')) {
        handleFirestoreError(err, OperationType.WRITE, `userSettings/${signedInUser.uid}`);
      }
      setBanner({ type: 'error', text: err instanceof Error ? err.message : 'Failed to save preferences.' });
    } finally {
      setSavingPrefs(false);
    }
  };

  const handleClearCredential = async (which: 'apiKey' | 'kieApiKey' | 'githubToken') => {
    const signedInUser = await ensureSignedIn();
    if (!signedInUser) return;
    const idToken = await signedInUser.getIdToken();
    const res = await fetch('/api/account/credentials', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${idToken}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        clearApiKey: which === 'apiKey',
        clearKieApiKey: which === 'kieApiKey',
        clearGithubToken: which === 'githubToken',
      }),
    });
    const data = await res.json();
    if (res.ok) {
      setSavedCreds(data);
      if (which === 'apiKey') setApiKey('');
      if (which === 'kieApiKey') setKieApiKey('');
      if (which === 'githubToken') setGithubToken('');
      setBanner({ type: 'info', text: 'Removed saved credential from your account.' });
    }
  };

  const handleVerifyKieKey = async () => {
    const signedInUser = await ensureSignedIn();
    if (!signedInUser) return { valid: false, error: 'Please sign in first.' };
    const idToken = await signedInUser.getIdToken();
    const res = await fetch('/api/kie/check', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${idToken}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ kieApiKey: kieApiKey.trim() }),
    });
    const data = await res.json();
    if (data.credentials) {
      setSavedCreds(data.credentials);
      setKieApiKey('');
    }
    return data;
  };

  const handleVerifyGithubToken = async () => {
    const signedInUser = await ensureSignedIn();
    if (!signedInUser) return { valid: false, error: 'Please sign in first.' };
    const idToken = await signedInUser.getIdToken();
    const res = await fetch('/api/github/check', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${idToken}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ githubToken: githubToken.trim() }),
    });
    const data = await res.json();
    if (data.credentials) {
      setSavedCreds(data.credentials);
      setGithubToken('');
    }
    return data;
  };

  const handleChangeSettings = (next: UserStudioSettings, autoPersist = false) => {
    setSettings(next);
    if (autoPersist && auth.currentUser) {
      setDoc(
        doc(db, 'userSettings', auth.currentUser.uid),
        {
          ownerId: auth.currentUser.uid,
          providerName: next.providerName,
          baseUrl: next.baseUrl,
          modelId: next.modelId,
          updatedAt: new Date().toISOString(),
        },
        { merge: true }
      ).catch(() => {});
    }
  };

  const handleVerifyLlmKey = async () => {
    const signedInUser = await ensureSignedIn();
    if (!signedInUser) return { valid: false, error: 'Please sign in first.' };
    const idToken = await signedInUser.getIdToken();
    const res = await fetch('/api/llm/check', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${idToken}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        baseUrl: settings.baseUrl,
        modelId: settings.modelId,
        apiKey: apiKey.trim(),
      }),
    });
    const data = await res.json();
    if (data.credentials) {
      setSavedCreds(data.credentials);
      setApiKey('');
    }
    if (data.valid) {
      setDoc(
        doc(db, 'userSettings', signedInUser.uid),
        {
          ownerId: signedInUser.uid,
          providerName: settings.providerName,
          baseUrl: settings.baseUrl,
          modelId: settings.modelId,
          updatedAt: new Date().toISOString(),
        },
        { merge: true }
      ).catch(() => {});
    }
    return data;
  };

  const handleFetchLiveModels = async () => {
    const signedInUser = await ensureSignedIn();
    if (!signedInUser) return { error: 'Please sign in first.' };
    const idToken = await signedInUser.getIdToken();
    const res = await fetch('/api/llm/models', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${idToken}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        baseUrl: settings.baseUrl,
        apiKey: apiKey.trim(),
      }),
    });
    return await res.json();
  };

  const handleProbeFastModels = async (models: string[]) => {
    const signedInUser = await ensureSignedIn();
    if (!signedInUser) return { error: 'Please sign in first.' };
    const idToken = await signedInUser.getIdToken();
    const res = await fetch('/api/llm/probe-fast', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${idToken}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        baseUrl: settings.baseUrl,
        apiKey: apiKey.trim(),
        models,
      }),
    });
    return await res.json();
  };

  const handleSyncJob = async (jobId: string) => {
    if (!auth.currentUser) return;
    const idToken = await auth.currentUser.getIdToken();
    await fetch(`/api/jobs/${jobId}/sync`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${idToken}` },
    });
  };

  const handleRetryJob = async (jobId: string) => {
    const signedInUser = await ensureSignedIn();
    if (!signedInUser) return;
    setBanner(null);
    const idToken = await signedInUser.getIdToken();
    const res = await fetch(`/api/jobs/${jobId}/retry`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${idToken}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({}),
    });
    const data = await res.json();
    if (!res.ok) {
      setBanner({ type: 'error', text: data.error || 'Could not resume job.' });
      return;
    }
    if (data.dispatchError) {
      setBanner({
        type: 'error',
        text: `Checkpoint queued (${data.resumedFrom}), but GitHub instant trigger failed: ${data.dispatchError}. Verify your GitHub token in API & Keys.`,
      });
    } else {
      setBanner({
        type: 'success',
        text:
          data.dispatchMode === 'instant'
            ? `Resumed from ${data.resumedFrom}! Live logs are streaming below.`
            : `Queued resume from ${data.resumedFrom} for automatic runner pickup.`,
      });
    }
  };

  const handleDeleteJob = async (jobId: string) => {
    if (!auth.currentUser) return;
    const idToken = await auth.currentUser.getIdToken();
    await fetch(`/api/jobs/${jobId}`, {
      method: 'DELETE',
      headers: { Authorization: `Bearer ${idToken}` },
    });
  };

  const scriptWordCount = inputScript.trim() ? inputScript.trim().split(/\s+/).length : 0;

  return (
    <div className="app-shell">
      {/* Frosted Glass iPhone-style Top Navigation */}
      <header className="ios-header">
        <div className="ios-header-inner">
          <div className="brand-lockup">
            <div className="brand-icon">
              <Clapperboard size={18} />
            </div>
            <div>
              <div className="brand-title">Opuscar Studio</div>
              <div className="brand-sub">Lemo-Opuscar Code Cinema</div>
            </div>
          </div>

          <nav className="desktop-nav" aria-label="Primary Navigation">
            <button
              type="button"
              className={`nav-pill ${tab === 'studio' ? 'active' : ''}`}
              onClick={() => setTab('studio')}
            >
              <Wand2 size={14} />
              Studio
            </button>
            <button
              type="button"
              className={`nav-pill ${tab === 'productions' ? 'active' : ''}`}
              onClick={() => setTab('productions')}
            >
              <Activity size={14} />
              Productions
              {jobs.length > 0 && <span className="nav-badge">{jobs.length}</span>}
            </button>
            <button
              type="button"
              className={`nav-pill ${tab === 'settings' ? 'active' : ''}`}
              onClick={() => setTab('settings')}
            >
              <Settings size={14} />
              API & Keys
            </button>
          </nav>

          <div className="header-actions">
            <button
              type="button"
              className="icon-circle-btn"
              onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
              aria-label="Toggle appearance"
              title="Toggle Light / Dark mode"
            >
              {theme === 'light' ? <Moon size={16} /> : <Sun size={16} />}
            </button>

            {user ? (
              <button
                type="button"
                className="avatar-trigger"
                onClick={() => setLibraryOpen(true)}
                title="Open your account & uploaded animations"
              >
                {user.photoURL ? (
                  <img src={user.photoURL} alt={user.displayName || 'Account'} className="avatar-img" />
                ) : (
                  <span className="avatar-img">
                    {(user.displayName || user.email || 'U').slice(0, 1).toUpperCase()}
                  </span>
                )}
                <div className="avatar-meta">
                  <span className="avatar-name">{user.displayName || user.email}</span>
                  <span className="avatar-count">{uploadedCount} uploaded</span>
                </div>
              </button>
            ) : (
              <button type="button" className="signin-pill" onClick={ensureSignedIn}>
                Sign in with Google
              </button>
            )}
          </div>
        </div>
      </header>

      <main className="main-container">
        {authPopupFallback && (
          <div className="alert-banner info" role="alert">
            <span>Sign-in popup was blocked in embedded preview. Open in a full browser tab to sign in.</span>
            <a
              href={getStandaloneUrl()}
              target="_blank"
              rel="noopener noreferrer"
              className="secondary-btn"
            >
              Open in Browser to Sign In
            </a>
          </div>
        )}

        {banner && (
          <div className={`alert-banner ${banner.type}`} role="status">
            <span>{banner.text}</span>
            <button
              type="button"
              onClick={() => setBanner(null)}
              style={{ border: 'none', background: 'transparent', fontWeight: 700, cursor: 'pointer' }}
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Dynamic Page Header + Active Live Progress Pill */}
        <div className="page-hero">
          <div>
            <h1>
              {tab === 'studio' && 'Create Animation'}
              {tab === 'productions' && 'Live Productions'}
              {tab === 'settings' && 'API & Model Settings'}
            </h1>
            <p>
              {tab === 'studio' &&
                'Pick your writing mode, choose from all 99 Lemo-Opuscar styles, set presets, and launch production.'}
              {tab === 'productions' &&
                'Track live percentage progress, renewing plan steps, streaming logs, and instant video previews.'}
              {tab === 'settings' &&
                'Configure DeepSeek V4.1 on NVIDIA NIM, any OpenAI-compatible key, and Kie.ai lowest-price models.'}
            </p>
          </div>

          {activeRunningJob && tab !== 'productions' && (
            <button
              type="button"
              className="live-pill-bar"
              onClick={() => {
                setSelectedJobId(activeRunningJob.id);
                setTab('productions');
              }}
            >
              <span className="live-dot" />
              <span style={{ fontSize: 13, fontWeight: 600 }}>
                {activeRunningJob.resolvedTitle || activeRunningJob.styleName}
              </span>
              <span style={{ fontSize: 13, fontWeight: 700, fontVariantNumeric: 'tabular-nums', opacity: 0.9 }}>
                {Math.round(activeRunningJob.progress || 0)}%
              </span>
            </button>
          )}
        </div>

        {/* TAB 1: STUDIO COMPOSER */}
        {tab === 'studio' && (
          <div className="studio-grid">
            {/* Left Column: Script Input & 99 Lemo-Opuscar Styles */}
            <div>
              <section className="ios-card">
                <div className="card-eyebrow">
                  <span>1. Story & Script Mode</span>
                  <span>
                    {mode === 'ai_auto' && 'AI writes title & script'}
                    {mode === 'title_only' && 'AI expands your title'}
                    {mode === 'title_and_script' && 'Exact manual script'}
                  </span>
                </div>

                <div className="segmented" role="tablist" aria-label="Script Input Mode">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mode === 'ai_auto'}
                    className={`seg-btn ${mode === 'ai_auto' ? 'active' : ''}`}
                    onClick={() => setMode('ai_auto')}
                  >
                    <Sparkles size={14} />
                    AI Full Auto
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mode === 'title_only'}
                    className={`seg-btn ${mode === 'title_only' ? 'active' : ''}`}
                    onClick={() => setMode('title_only')}
                  >
                    <Type size={14} />
                    Title Only
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mode === 'title_and_script'}
                    className={`seg-btn ${mode === 'title_and_script' ? 'active' : ''}`}
                    onClick={() => setMode('title_and_script')}
                  >
                    <FileText size={14} />
                    Title + Script
                  </button>
                </div>

                <div className="field-stack">
                  {mode === 'ai_auto' && (
                    <div className="field-group">
                      <label className="field-label" htmlFor="ai-prompt">
                        Topic or Creative Spark
                        <span className="field-hint">Optional — leave blank for AI to pick a standout concept</span>
                      </label>
                      <textarea
                        id="ai-prompt"
                        className="ios-textarea"
                        style={{ minHeight: 96 }}
                        value={inputPrompt}
                        onChange={(e) => setInputPrompt(e.target.value)}
                        placeholder="e.g., How compound interest quietly turns $10 a day into a fortune, or leave blank for a surprise story..."
                      />
                    </div>
                  )}

                  {(mode === 'title_only' || mode === 'title_and_script') && (
                    <div className="field-group">
                      <label className="field-label" htmlFor="video-title">
                        Video Title
                        <span className="field-hint">{inputTitle.length}/200</span>
                      </label>
                      <input
                        id="video-title"
                        className="ios-input"
                        type="text"
                        maxLength={200}
                        value={inputTitle}
                        onChange={(e) => setInputTitle(e.target.value)}
                        placeholder="e.g., Why One Tiny Habit Rewires Your Entire Day"
                      />
                    </div>
                  )}

                  {mode === 'title_and_script' && (
                    <div className="field-group">
                      <label className="field-label" htmlFor="video-script">
                        Full Narration Script
                        <span className="field-hint">
                          {scriptWordCount} words · ~{Math.max(10, Math.round(scriptWordCount / 2.3))}s read
                        </span>
                      </label>
                      <textarea
                        id="video-script"
                        className="ios-textarea"
                        value={inputScript}
                        onChange={(e) => setInputScript(e.target.value)}
                        placeholder="Paste or write your exact script here. The agent will animate every beat without altering your words..."
                      />
                    </div>
                  )}
                </div>
              </section>

              {/* Lemo-Opuscar 99-Style Gallery */}
              <section className="ios-card">
                <div className="card-eyebrow">
                  <span>2. Lemo-Opuscar Style ({LEMO_STYLES.length} Styles)</span>
                  <span style={{ color: 'var(--blue)' }}>{selectedStyle.name}</span>
                </div>

                {/* Selected Style Preview Strip (Tap thumbnail or Zoom for full poster) */}
                <div className="selected-style-bar">
                  <button
                    type="button"
                    className="selected-style-thumb-btn"
                    onClick={() => setPreviewStyle(selectedStyle)}
                    title={`Inspect ${selectedStyle.name} full preview`}
                    style={{
                      background: `linear-gradient(135deg, ${selectedStyle.swatches[0]}, ${selectedStyle.swatches[1]})`,
                    }}
                  >
                    <img
                      src={`/style-thumbs/${selectedStyle.slug}.webp`}
                      alt={`${selectedStyle.name} official style preview`}
                      width={320}
                      height={180}
                      decoding="async"
                    />
                  </button>
                  <div className="selected-style-info">
                    <div className="selected-style-title-row">
                      <span className="selected-style-title">{selectedStyle.name}</span>
                      <span
                        style={{
                          fontSize: 10,
                          fontWeight: 700,
                          color: selectedStyle.needsImageGen ? 'var(--orange)' : 'var(--green)',
                          flexShrink: 0,
                        }}
                      >
                        {selectedStyle.needsImageGen ? '✦ Kie.ai' : 'Pure Code'}
                      </span>
                    </div>
                    <span className="selected-style-demo">
                      {selectedStyle.category} · Demo: &ldquo;{selectedStyle.demo}&rdquo;
                    </span>
                  </div>
                  <button
                    type="button"
                    className="style-preview-zoom-btn"
                    onClick={() => setPreviewStyle(selectedStyle)}
                  >
                    <Maximize2 size={13} />
                    Zoom
                  </button>
                </div>

                <div className="style-search-row">
                  <div className="search-wrap">
                    <Search size={15} className="search-icon" />
                    <input
                      id="style-search"
                      className="ios-input"
                      type="search"
                      value={styleSearch}
                      onChange={(e) => setStyleSearch(e.target.value)}
                      placeholder="Search Stick-figure, Whiteboard, Impasto, Ukiyo-e, Blueprint..."
                    />
                  </div>
                </div>

                <div className="category-rail">
                  {['Featured', 'All', ...LEMO_CATEGORIES].map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      className={`cat-chip ${styleCategory === cat && !styleSearch ? 'active' : ''}`}
                      onClick={() => {
                        setStyleSearch('');
                        setStyleCategory(cat);
                      }}
                    >
                      {cat}
                    </button>
                  ))}
                </div>

                <div className="styles-grid">
                  {filteredStyles.map((st) => {
                    const isSel = st.slug === styleSlug;
                    return (
                      <button
                        key={st.slug}
                        type="button"
                        className={`style-tile ${isSel ? 'selected' : ''}`}
                        onClick={() => setStyleSlug(st.slug)}
                      >
                        <div
                          className="style-thumb-wrap"
                          style={{
                            background: `linear-gradient(135deg, ${st.swatches[0]}, ${st.swatches[1]})`,
                          }}
                        >
                          <img
                            src={`/style-thumbs/${st.slug}.webp`}
                            alt={`${st.name} preview`}
                            width={320}
                            height={180}
                            loading="lazy"
                            decoding="async"
                            className="style-thumb-img"
                          />
                          <span className={`style-thumb-badge ${st.needsImageGen ? 'kie' : ''}`}>
                            {st.needsImageGen ? '✦ Kie.ai' : 'Pure Code'}
                          </span>
                        </div>
                        <div className="style-tile-name" title={st.name}>
                          {st.name}
                        </div>
                        <div className="style-tile-meta">
                          <span className="style-tile-cat">{st.category}</span>
                          <div className="swatch-strip" aria-hidden="true">
                            {st.swatches.map((hex, idx) => (
                              <span key={idx} className="swatch-dot" style={{ background: hex }} />
                            ))}
                          </div>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </section>
            </div>

            {/* Right Column: Presets + Run Summary */}
            <div>
              <section className="ios-card">
                <div className="card-eyebrow">
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <Sliders size={13} />
                    3. Output Presets
                  </span>
                  <span>
                    {aspectRatio} · {formatDuration(durationSec)}
                  </span>
                </div>

                <div className="field-stack" style={{ marginTop: 4 }}>
                  <div className="field-group">
                    <div className="field-label">Aspect Ratio</div>
                    <div className="aspect-grid">
                      {ASPECT_OPTIONS.map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          className={`aspect-btn ${aspectRatio === opt.id ? 'active' : ''}`}
                          onClick={() => setAspectRatio(opt.id)}
                        >
                          <div className="aspect-frame" style={{ width: opt.w, height: opt.h }} />
                          <span className="aspect-label">{opt.label}</span>
                          <span className="aspect-sub">{opt.sub}</span>
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="field-group">
                    <label className="field-label" htmlFor="duration-slider">
                      Video Duration (Up to 20 min)
                      <span className="field-hint" style={{ color: 'var(--blue)', fontWeight: 700 }}>
                        {formatDuration(durationSec)} ({durationSec}s)
                      </span>
                    </label>
                    <div className="duration-chips">
                      {DURATION_CHIPS.map((sec) => (
                        <button
                          key={sec}
                          type="button"
                          className={`chip-btn ${durationSec === sec ? 'active' : ''}`}
                          onClick={() => setDurationSec(sec)}
                        >
                          {formatDuration(sec)}
                        </button>
                      ))}
                    </div>
                    <input
                      id="duration-slider"
                      className="ios-range"
                      type="range"
                      min={10}
                      max={1200}
                      step={10}
                      value={durationSec}
                      onChange={(e) => setDurationSec(Number(e.target.value))}
                    />
                  </div>

                  <div className="field-group">
                    <div className="field-label">Video Quality</div>
                    <div className="quality-grid">
                      {QUALITY_OPTIONS.map((q) => (
                        <button
                          key={q.id}
                          type="button"
                          className={`quality-btn ${quality === q.id ? 'active' : ''}`}
                          onClick={() => setQuality(q.id)}
                        >
                          <div className="quality-title">{q.title}</div>
                          <div className="quality-sub">{q.sub}</div>
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="field-group">
                    <div className="field-label">
                      <span>Voiceover &amp; Audio</span>
                      <span className="field-hint">Kokoro-82M offline TTS · Compact Web MP4</span>
                    </div>
                    <div className="segmented">
                      <button
                        type="button"
                        className={`seg-btn ${voiceMode === 'auto' ? 'active' : ''}`}
                        onClick={() => setVoiceMode('auto')}
                      >
                        Voice + Music
                      </button>
                      <button
                        type="button"
                        className={`seg-btn ${voiceMode === 'music_only' ? 'active' : ''}`}
                        onClick={() => setVoiceMode('music_only')}
                      >
                        Music Only
                      </button>
                      <button
                        type="button"
                        className={`seg-btn ${voiceMode === 'silent' ? 'active' : ''}`}
                        onClick={() => setVoiceMode('silent')}
                      >
                        Visual Only
                      </button>
                    </div>
                  </div>

                  {voiceMode === 'auto' && (
                    <div className="field-group">
                      <label className="field-label" htmlFor="tts-voice-select">
                        <span>Narrator Voice (Kokoro-82M)</span>
                        <span className="field-hint">100% offline · Auto-ducks music</span>
                      </label>
                      <select
                        id="tts-voice-select"
                        className="ios-select"
                        value={ttsVoice}
                        onChange={(e) => {
                          const v = e.target.value;
                          setTtsVoice(v);
                          try {
                            localStorage.setItem('opuscar_tts_voice', v);
                          } catch {}
                        }}
                      >
                        {KOKORO_VOICES.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.label}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}

                  {hasAnyKieKey && (
                    <div className="field-group">
                      <div className="field-label">
                        <span>Kie.ai Image Assets</span>
                        <span className="field-hint">96/99 styles are Pure Code (no images needed)</span>
                      </div>
                      <div className="segmented">
                        <button
                          type="button"
                          className={`seg-btn ${(settings.kieImageMode || 'required_only') === 'required_only' ? 'active' : ''}`}
                          onClick={() => handleChangeSettings({ ...settings, kieImageMode: 'required_only' })}
                        >
                          Only ✦ Styles
                        </button>
                        <button
                          type="button"
                          className={`seg-btn ${settings.kieImageMode === 'always' ? 'active' : ''}`}
                          onClick={() => handleChangeSettings({ ...settings, kieImageMode: 'always' })}
                        >
                          All Styles
                        </button>
                        <button
                          type="button"
                          className={`seg-btn ${settings.kieImageMode === 'off' ? 'active' : ''}`}
                          onClick={() => handleChangeSettings({ ...settings, kieImageMode: 'off' })}
                        >
                          Off
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              </section>

              {/* Engine Summary & Primary Launch Card */}
              <section className="ios-card">
                <div className="card-eyebrow">
                  <span>4. Production Engine</span>
                  <button
                    type="button"
                    onClick={() => setTab('settings')}
                    style={{
                      border: 'none',
                      background: 'transparent',
                      color: 'var(--blue)',
                      fontSize: 12,
                      fontWeight: 700,
                      cursor: 'pointer',
                      padding: 0,
                    }}
                  >
                    Configure Keys →
                  </button>
                </div>

                <div className="engine-summary">
                  <div className="engine-row">
                    <span>Style</span>
                    <strong>{selectedStyle.name}</strong>
                  </div>
                  <div className="engine-row">
                    <span>Voiceover</span>
                    <strong style={{ color: voiceMode === 'auto' ? 'var(--green)' : 'var(--ink-secondary)' }}>
                      {voiceMode === 'auto'
                        ? `Kokoro-82M · ${(KOKORO_VOICES.find((v) => v.id === ttsVoice)?.label || ttsVoice).split('·')[0].trim()}`
                        : voiceMode === 'music_only'
                        ? 'Music Only'
                        : 'Visual Only'}
                    </strong>
                  </div>
                  <div className="engine-row" style={{ flexDirection: 'column', alignItems: 'stretch', gap: 6 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span>AI Model ({settings.providerName})</span>
                      <button
                        type="button"
                        onClick={() => setTab('settings')}
                        style={{
                          border: 'none',
                          background: 'transparent',
                          color: 'var(--blue)',
                          fontSize: 11.5,
                          fontWeight: 700,
                          cursor: 'pointer',
                          padding: 0,
                        }}
                      >
                        Test Working Models ⚡
                      </button>
                    </div>
                    <select
                      aria-label="Active AI Model"
                      className="ios-select"
                      style={{ fontSize: 13, padding: '8px 10px' }}
                      value={settings.modelId}
                      onChange={(e) => handleChangeSettings({ ...settings, modelId: e.target.value }, true)}
                    >
                      {Array.from(
                        new Set([
                          settings.modelId,
                          ...((PROVIDER_PRESETS.find((p) => p.name === settings.providerName) || PROVIDER_PRESETS[0]).models),
                        ])
                      )
                        .filter(Boolean)
                        .map((m) => (
                          <option key={m} value={m}>
                            {m}
                          </option>
                        ))}
                    </select>
                  </div>
                  {settings.baseUrl.includes('integrate.api.nvidia.com') &&
                    settings.modelId.includes('glm-5.3-flash') && (
                      <div className="alert-banner error" style={{ margin: '8px 0 0', fontSize: 12.5, flexDirection: 'column', alignItems: 'stretch', gap: 8 }}>
                        <span>
                          <strong>Heads up:</strong> NVIDIA's hosted <code>z-ai/glm-5.3-flash</code> endpoint currently stalls with 0 bytes on free personal orgs. Switch to a working model right here:
                        </span>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            className="chip-btn"
                            onClick={() =>
                              handleChangeSettings(
                                { ...settings, modelId: 'nvidia/nemotron-3.5-super-vl-120b-a12b' },
                                true
                              )
                            }
                          >
                            Use nemotron-3.5-super-vl
                          </button>
                          <button
                            type="button"
                            className="chip-btn"
                            onClick={() =>
                              handleChangeSettings(
                                { ...settings, modelId: 'nvidia/nemotron-3.5-lightning-30b-a3b' },
                                true
                              )
                            }
                          >
                            Use nemotron-3.5-lightning
                          </button>
                          <button
                            type="button"
                            className="chip-btn"
                            onClick={() =>
                              handleChangeSettings({ ...settings, modelId: 'google/gemma-3-12b-it' }, true)
                            }
                          >
                            Use gemma-3-12b-it
                          </button>
                        </div>
                      </div>
                    )}
                  <div className="engine-row">
                    <span>AI API Key</span>
                    <strong style={{ color: hasAnyApiKey ? 'var(--green)' : 'var(--orange)' }}>
                      {savedCreds.hasApiKey
                        ? `Saved (${savedCreds.apiKeyPreview})`
                        : (apiKey.trim() ? 'Entered (Will Save)' : 'Not set')}
                    </strong>
                  </div>
                  <div className="engine-row">
                    <span>Kie.ai Media</span>
                    <strong
                      style={{
                        color:
                          activeKieModel &&
                          ((settings.kieImageMode || 'required_only') === 'always' ||
                            ((settings.kieImageMode || 'required_only') === 'required_only' && selectedStyle.needsImageGen))
                            ? 'var(--green)'
                            : 'var(--ink-tertiary)',
                      }}
                    >
                      {!activeKieModel || settings.kieImageMode === 'off'
                        ? 'Off'
                        : (settings.kieImageMode || 'required_only') === 'required_only' && !selectedStyle.needsImageGen
                        ? 'Skipped (Pure-Code Style · Fast)'
                        : `${activeKieModel.name} (${activeKieModel.priceLabel})`}
                    </strong>
                  </div>
                </div>

                <button
                  type="button"
                  id="run-production-btn"
                  className="primary-run-btn"
                  onClick={handleRunProduction}
                  disabled={submitting}
                >
                  <Play size={17} fill="currentColor" />
                  {submitting ? 'Verifying model & starting...' : 'Run Production'}
                </button>
              </section>
            </div>
          </div>
        )}

        {/* TAB 2: LIVE PRODUCTIONS */}
        {tab === 'productions' && (
          <LiveJobMonitor
            jobs={jobs}
            selectedJobId={selectedJobId}
            onSelectJob={setSelectedJobId}
            onSyncJob={handleSyncJob}
            onRetryJob={handleRetryJob}
            onDeleteJob={handleDeleteJob}
          />
        )}

        {/* TAB 3: SETTINGS & API KEYS */}
        {tab === 'settings' && (
          <SettingsPanel
            settings={settings}
            onChangeSettings={handleChangeSettings}
            apiKey={apiKey}
            onChangeApiKey={setApiKey}
            kieApiKey={kieApiKey}
            onChangeKieApiKey={setKieApiKey}
            githubToken={githubToken}
            onChangeGithubToken={setGithubToken}
            savedCreds={savedCreds}
            onClearCredential={handleClearCredential}
            onSavePreferences={handleSavePreferences}
            onVerifyKieKey={handleVerifyKieKey}
            onVerifyLlmKey={handleVerifyLlmKey}
            onVerifyGithubToken={handleVerifyGithubToken}
            onFetchLiveModels={handleFetchLiveModels}
            onProbeFastModels={handleProbeFastModels}
            savingPrefs={savingPrefs}
          />
        )}
      </main>

      {/* Mobile iOS Frosted Bottom Tab Bar */}
      <nav className="mobile-tab-bar" aria-label="Mobile Navigation">
        <button
          type="button"
          className={`mobile-tab-btn ${tab === 'studio' ? 'active' : ''}`}
          onClick={() => setTab('studio')}
        >
          <Wand2 size={20} />
          <span>Studio</span>
        </button>
        <button
          type="button"
          className={`mobile-tab-btn ${tab === 'productions' ? 'active' : ''}`}
          onClick={() => setTab('productions')}
        >
          <Activity size={20} />
          <span>Live ({jobs.length})</span>
        </button>
        <button
          type="button"
          className={`mobile-tab-btn ${tab === 'settings' ? 'active' : ''}`}
          onClick={() => setTab('settings')}
        >
          <Settings size={20} />
          <span>API & Keys</span>
        </button>
      </nav>

      {/* Account Avatar Sheet: All Successfully Uploaded Animations */}
      <AccountLibrarySheet
        open={libraryOpen}
        user={user}
        jobs={jobs}
        onClose={() => setLibraryOpen(false)}
        onSignOut={async () => {
          await signOutUser();
          setLibraryOpen(false);
        }}
        onOpenJob={(jobId) => {
          setSelectedJobId(jobId);
          setTab('productions');
        }}
      />

      {/* Full-Resolution Official Lemo-Opuscar Style Poster Lightbox */}
      {previewStyle && (
        <div
          className="poster-lightbox-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={`${previewStyle.name} full preview`}
          onClick={() => setPreviewStyle(null)}
        >
          <div className="poster-lightbox-card" onClick={(e) => e.stopPropagation()}>
            <div
              className="poster-lightbox-media"
              style={{
                backgroundImage: `url(/style-thumbs/${previewStyle.slug}.webp)`,
                backgroundSize: 'cover',
                backgroundPosition: 'center',
              }}
            >
              <img
                src={`/api/style-poster/${previewStyle.slug}`}
                alt={`${previewStyle.name} official Lemo-Opuscar poster`}
                className="poster-lightbox-img"
                onError={(e) => {
                  const img = e.currentTarget;
                  if (!img.dataset.fallback) {
                    img.dataset.fallback = '1';
                    img.src = `/style-thumbs/${previewStyle.slug}.webp`;
                  }
                }}
              />
              <button
                type="button"
                className="poster-lightbox-close"
                aria-label="Close style preview"
                onClick={() => setPreviewStyle(null)}
              >
                <X size={18} />
              </button>
            </div>
            <div className="poster-lightbox-footer">
              <div style={{ minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <strong style={{ fontSize: 15, color: 'var(--ink)' }}>{previewStyle.name}</strong>
                  <span style={{ fontSize: 12, color: 'var(--ink-tertiary)' }}>{previewStyle.zh}</span>
                  <span
                    style={{
                      fontSize: 11,
                      fontWeight: 700,
                      color: previewStyle.needsImageGen ? 'var(--orange)' : 'var(--green)',
                    }}
                  >
                    {previewStyle.needsImageGen ? '✦ Uses Kie.ai Images' : 'Pure Code (No Image Credits)'}
                  </span>
                </div>
                <div style={{ fontSize: 12.5, color: 'var(--ink-secondary)', marginTop: 3 }}>
                  {previewStyle.category} · Official Lemo-Opuscar Demo: &ldquo;{previewStyle.demo}&rdquo;
                </div>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <div className="swatch-strip" aria-label="Style palette">
                  {previewStyle.swatches.map((hex, idx) => (
                    <span
                      key={idx}
                      className="swatch-dot"
                      style={{ background: hex, width: 14, height: 14 }}
                      title={hex}
                    />
                  ))}
                </div>
                <button
                  type="button"
                  className="chip-btn active"
                  onClick={() => {
                    setStyleSlug(previewStyle.slug);
                    setPreviewStyle(null);
                  }}
                >
                  Use Style
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
