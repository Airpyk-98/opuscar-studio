import React, { useState } from 'react';
import {
  Check,
  KeyRound,
  Loader2,
  Save,
  ShieldCheck,
  Sparkles,
  Tag,
  Trash2,
} from 'lucide-react';
import {
  getLowestPriceKieModel,
  getSortedKieModels,
  type KieModality,
} from '../data/kieModels';
import {
  PROVIDER_PRESETS,
  type SavedAccountCredentials,
  type UserStudioSettings,
} from '../types';

export interface ModelProbeResult {
  modelId: string;
  ok: boolean;
  latencyMs: number;
  error?: string;
}

interface Props {
  settings: UserStudioSettings;
  onChangeSettings: (next: UserStudioSettings, autoPersist?: boolean) => void;
  apiKey: string;
  onChangeApiKey: (val: string) => void;
  kieApiKey: string;
  onChangeKieApiKey: (val: string) => void;
  githubToken: string;
  onChangeGithubToken: (val: string) => void;
  savedCreds: SavedAccountCredentials;
  onClearCredential: (which: 'apiKey' | 'kieApiKey' | 'githubToken') => Promise<void>;
  onSavePreferences: () => Promise<void>;
  onVerifyKieKey: () => Promise<{ valid: boolean; credits?: number | null; message?: string; error?: string }>;
  onVerifyLlmKey: () => Promise<{ valid: boolean; workingModel?: string; latencyMs?: number; message?: string; error?: string }>;
  onVerifyGithubToken: () => Promise<{ valid: boolean; message?: string; error?: string }>;
  onFetchLiveModels: () => Promise<{ models?: string[]; error?: string }>;
  onProbeFastModels: (models: string[]) => Promise<{ results?: ModelProbeResult[]; error?: string }>;
  savingPrefs: boolean;
}

export const SettingsPanel: React.FC<Props> = ({
  settings,
  onChangeSettings,
  apiKey,
  onChangeApiKey,
  kieApiKey,
  onChangeKieApiKey,
  githubToken,
  onChangeGithubToken,
  savedCreds,
  onClearCredential,
  onSavePreferences,
  onVerifyKieKey,
  onVerifyLlmKey,
  onVerifyGithubToken,
  onFetchLiveModels,
  onProbeFastModels,
  savingPrefs,
}) => {
  const [kieChecking, setKieChecking] = useState(false);
  const [kieStatus, setKieStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [llmChecking, setLlmChecking] = useState(false);
  const [llmStatus, setLlmStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [ghChecking, setGhChecking] = useState(false);
  const [ghStatus, setGhStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [liveModels, setLiveModels] = useState<string[]>([]);
  const [loadingModels, setLoadingModels] = useState(false);
  const [probingModels, setProbingModels] = useState(false);
  const [probeResults, setProbeResults] = useState<ModelProbeResult[]>([]);

  const activePreset = PROVIDER_PRESETS.find((p) => p.name === settings.providerName) || PROVIDER_PRESETS[0];
  const displayedModels = liveModels.length > 0 ? liveModels : activePreset.models;
  const sortedKieModels = getSortedKieModels(settings.kieModality);
  const lowestModel = getLowestPriceKieModel(settings.kieModality);
  const isKieLlm = settings.baseUrl.includes('api.kie.ai');
  const hasAnyKieKey = Boolean(kieApiKey.trim() || savedCreds.hasKieApiKey);
  const hasAnyLlmKey = Boolean(apiKey.trim() || savedCreds.hasApiKey || (isKieLlm && hasAnyKieKey));
  const hasAnyGhToken = Boolean(githubToken.trim() || savedCreds.hasGithubToken);

  const handleProviderChange = (name: string) => {
    const preset = PROVIDER_PRESETS.find((p) => p.name === name);
    if (!preset) return;
    setLiveModels([]);
    setProbeResults([]);
    onChangeSettings(
      {
        ...settings,
        providerName: preset.name,
        baseUrl: preset.baseUrl,
        modelId: preset.defaultModel,
      },
      true
    );
  };

  const handleLoadModels = async () => {
    setLoadingModels(true);
    setLlmStatus(null);
    try {
      const res = await onFetchLiveModels();
      if (res.models && res.models.length > 0) {
        setLiveModels(res.models);
        setLlmStatus({ ok: true, text: `Loaded ${res.models.length} live chat models from ${settings.providerName}.` });
      } else {
        setLlmStatus({ ok: false, text: res.error || 'No models returned by provider.' });
      }
    } catch (err) {
      setLlmStatus({ ok: false, text: err instanceof Error ? err.message : 'Failed to load models.' });
    } finally {
      setLoadingModels(false);
    }
  };

  const handleProbeFast = async () => {
    setProbingModels(true);
    setLlmStatus(null);
    try {
      const candidates = activePreset.models.filter((m) => !m.includes('deepseek-v4.1-flash')).slice(0, 7);
      const res = await onProbeFastModels(candidates);
      if (res.results && res.results.length > 0) {
        setProbeResults(res.results);
        const working = res.results.filter((r) => r.ok);
        if (working.length > 0) {
          setLlmStatus({
            ok: true,
            text: `Found ${working.length} live working model${working.length === 1 ? '' : 's'}! Fastest: ${working[0].modelId} (${(working[0].latencyMs / 1000).toFixed(1)}s). Tap any green chip below to select & save it.`,
          });
        } else {
          setLlmStatus({
            ok: false,
            text: 'None of the tested models responded within 12s. Check your API key or try another provider preset (e.g. OpenRouter / OpenAI / DeepSeek Direct).',
          });
        }
      } else {
        setLlmStatus({ ok: false, text: res.error || 'Model probe failed.' });
      }
    } catch (err) {
      setLlmStatus({ ok: false, text: err instanceof Error ? err.message : 'Model probe failed.' });
    } finally {
      setProbingModels(false);
    }
  };

  const handleModalityChange = (mod: KieModality | 'all') => {
    const cheapest = getLowestPriceKieModel(mod);
    onChangeSettings({
      ...settings,
      kieModality: mod,
      kieSelectedModel: settings.kieAutoLowestPrice ? cheapest.id : settings.kieSelectedModel,
    });
  };

  const handleToggleLowestPrice = () => {
    const nextAuto = !settings.kieAutoLowestPrice;
    const cheapest = getLowestPriceKieModel(settings.kieModality);
    onChangeSettings({
      ...settings,
      kieAutoLowestPrice: nextAuto,
      kieSelectedModel: nextAuto ? cheapest.id : settings.kieSelectedModel,
    });
  };

  const handleVerifyKie = async () => {
    setKieChecking(true);
    setKieStatus(null);
    try {
      const res = await onVerifyKieKey();
      if (res.valid) {
        const creditText = res.credits !== null && res.credits !== undefined ? ` · Balance: ${res.credits} credits` : '';
        setKieStatus({ ok: true, text: `${res.message || 'Verified'}${creditText}` });
      } else {
        setKieStatus({ ok: false, text: res.error || 'Could not verify key.' });
      }
    } catch (err) {
      setKieStatus({ ok: false, text: err instanceof Error ? err.message : 'Verification error' });
    } finally {
      setKieChecking(false);
    }
  };

  const handleVerifyLlm = async () => {
    setLlmChecking(true);
    setLlmStatus(null);
    try {
      const res = await onVerifyLlmKey();
      if (res.valid) {
        setLlmStatus({ ok: true, text: res.message || 'API key verified!' });
      } else {
        setLlmStatus({ ok: false, text: res.error || 'Key verification failed.' });
      }
    } catch (err) {
      setLlmStatus({ ok: false, text: err instanceof Error ? err.message : 'Verification error' });
    } finally {
      setLlmChecking(false);
    }
  };

  const handleVerifyGh = async () => {
    setGhChecking(true);
    setGhStatus(null);
    try {
      const res = await onVerifyGithubToken();
      if (res.valid) {
        setGhStatus({ ok: true, text: res.message || 'GitHub token verified & saved!' });
      } else {
        setGhStatus({ ok: false, text: res.error || 'GitHub token verification failed.' });
      }
    } catch (err) {
      setGhStatus({ ok: false, text: err instanceof Error ? err.message : 'Verification error' });
    } finally {
      setGhChecking(false);
    }
  };

  return (
    <div style={{ maxWidth: 820, margin: '0 auto', width: '100%' }}>
      {/* AI Provider & Model Config */}
      <div className="ios-card">
        <div className="card-eyebrow">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <KeyRound size={14} />
            AI Agent Provider (OpenAI-Compatible)
          </span>
          <span style={{ color: hasAnyLlmKey ? 'var(--green)' : 'var(--blue)' }}>
            {savedCreds.hasApiKey ? `Saved · ${savedCreds.apiKeyPreview}` : 'Hermes Skill Agent'}
          </span>
        </div>

        <div className="field-stack" style={{ marginTop: 4 }}>
          <div className="field-group">
            <label className="field-label" htmlFor="provider-select">
              Provider Preset
              <span className="field-hint">Interchangeable NVIDIA NIM or any OpenAI-compatible API</span>
            </label>
            <select
              id="provider-select"
              className="ios-select"
              value={settings.providerName}
              onChange={(e) => handleProviderChange(e.target.value)}
            >
              {PROVIDER_PRESETS.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="base-url-input">API Base URL</label>
            <input
              id="base-url-input"
              className="ios-input"
              type="url"
              value={settings.baseUrl}
              onChange={(e) => onChangeSettings({ ...settings, baseUrl: e.target.value })}
              placeholder="https://integrate.api.nvidia.com/v1"
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="model-id-input">
              <span>Model ID</span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  onClick={handleProbeFast}
                  disabled={!hasAnyLlmKey || probingModels}
                  style={{
                    border: 'none',
                    background: 'transparent',
                    color: 'var(--green)',
                    fontSize: 12,
                    fontWeight: 700,
                    cursor: hasAnyLlmKey ? 'pointer' : 'not-allowed',
                    opacity: hasAnyLlmKey ? 1 : 0.45,
                    padding: 0,
                  }}
                >
                  {probingModels ? 'Testing models (~12s)...' : 'Test Working Models ⚡'}
                </button>
                <button
                  type="button"
                  onClick={handleLoadModels}
                  disabled={loadingModels}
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
                  {loadingModels ? 'Loading...' : 'Load Live Models ↻'}
                </button>
              </span>
            </label>
            <input
              id="model-id-input"
              className="ios-input"
              type="text"
              value={settings.modelId}
              onChange={(e) => onChangeSettings({ ...settings, modelId: e.target.value })}
              placeholder="nvidia/nemotron-3.5-lightning-30b-a3b"
            />
            {probeResults.length > 0 && (
              <div className="duration-chips" style={{ marginTop: 6, marginBottom: 0 }}>
                {probeResults.map((p) => (
                  <button
                    key={p.modelId}
                    type="button"
                    className={`chip-btn ${settings.modelId === p.modelId ? 'active' : ''}`}
                    style={{
                      borderColor: p.ok ? 'var(--green)' : 'var(--red)',
                      opacity: p.ok ? 1 : 0.72,
                    }}
                    onClick={() => onChangeSettings({ ...settings, modelId: p.modelId }, true)}
                    title={p.ok ? `Responded in ${(p.latencyMs / 1000).toFixed(1)}s` : p.error}
                  >
                    {p.ok ? `✓ ${p.modelId} (${(p.latencyMs / 1000).toFixed(1)}s)` : `✕ ${p.modelId} (${p.error || 'failed'})`}
                  </button>
                ))}
              </div>
            )}
            {probeResults.length === 0 && displayedModels.length > 0 && (
              <div className="duration-chips" style={{ marginTop: 6, marginBottom: 0, maxHeight: 150, overflowY: 'auto' }}>
                {displayedModels.map((m) => (
                  <button
                    key={m}
                    type="button"
                    className={`chip-btn ${settings.modelId === m ? 'active' : ''}`}
                    onClick={() => onChangeSettings({ ...settings, modelId: m }, true)}
                  >
                    {m}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="llm-api-key">
              NVIDIA / OpenAI API Key
              <span className="field-hint">
                {savedCreds.hasApiKey
                  ? `Encrypted & saved (${savedCreds.apiKeyPreview})`
                  : 'Encrypted & saved to your account'}
              </span>
            </label>
            <div style={{ display: 'flex', gap: 8, width: '100%' }}>
              <input
                id="llm-api-key"
                className="ios-input"
                style={{ minWidth: 0, flex: 1 }}
                type="password"
                autoComplete="off"
                value={apiKey}
                onChange={(e) => onChangeApiKey(e.target.value)}
                placeholder={
                  savedCreds.hasApiKey
                    ? `Saved (${savedCreds.apiKeyPreview}) — enter new key to replace`
                    : 'nvapi-... or sk-...'
                }
              />
              <button
                type="button"
                className="secondary-btn"
                onClick={handleVerifyLlm}
                disabled={!hasAnyLlmKey || llmChecking}
                style={{ flex: '0 0 auto' }}
              >
                {llmChecking ? <Loader2 size={14} className="spin" /> : <ShieldCheck size={14} />}
                Verify
              </button>
              {savedCreds.hasApiKey && (
                <button
                  type="button"
                  className="secondary-btn"
                  onClick={() => onClearCredential('apiKey')}
                  title="Remove saved AI key from account"
                  style={{ flex: '0 0 auto', color: 'var(--red)' }}
                >
                  <Trash2 size={14} />
                </button>
              )}
            </div>
            {llmStatus && (
              <div className={`alert-banner ${llmStatus.ok ? 'success' : 'error'}`} style={{ marginTop: 8, marginBottom: 0 }}>
                <span>{llmStatus.text}</span>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Kie.ai API Key + Lowest Price Model Picker */}
      <div className="ios-card">
        <div className="card-eyebrow">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Sparkles size={14} />
            Kie.ai Media Engine (kie.ai)
          </span>
          <span style={{ color: hasAnyKieKey ? 'var(--green)' : 'var(--ink-tertiary)' }}>
            {savedCreds.hasKieApiKey ? `Saved · ${savedCreds.kieApiKeyPreview}` : (kieApiKey ? 'Key Entered' : 'Optional')}
          </span>
        </div>

        <p style={{ margin: '0 0 14px', fontSize: 13.5, color: 'var(--ink-secondary)', lineHeight: 1.5 }}>
          Insert your <strong>kie.ai</strong> API key to browse models sorted by the <strong>lowest price possible</strong> and automatically pick or choose the exact model for visual asset generation.
        </p>

        <div className="field-group">
          <label className="field-label" htmlFor="kie-api-key">
            Kie.ai API Key
            <span className="field-hint">
              {savedCreds.hasKieApiKey
                ? `Encrypted & saved (${savedCreds.kieApiKeyPreview})`
                : 'Bearer key from kie.ai/api-key'}
            </span>
          </label>
          <div style={{ display: 'flex', gap: 8, width: '100%' }}>
            <input
              id="kie-api-key"
              className="ios-input"
              style={{ minWidth: 0, flex: 1 }}
              type="password"
              autoComplete="off"
              value={kieApiKey}
              onChange={(e) => onChangeKieApiKey(e.target.value)}
              placeholder={
                savedCreds.hasKieApiKey
                  ? `Saved (${savedCreds.kieApiKeyPreview}) — enter new key to replace`
                  : 'Paste your kie.ai API key...'
              }
            />
            <button
              type="button"
              className="secondary-btn"
              onClick={handleVerifyKie}
              disabled={!hasAnyKieKey || kieChecking}
              style={{ flex: '0 0 auto' }}
            >
              {kieChecking ? <Loader2 size={14} className="spin" /> : <ShieldCheck size={14} />}
              Verify
            </button>
            {savedCreds.hasKieApiKey && (
              <button
                type="button"
                className="secondary-btn"
                onClick={() => onClearCredential('kieApiKey')}
                title="Remove saved Kie.ai key from account"
                style={{ flex: '0 0 auto', color: 'var(--red)' }}
              >
                <Trash2 size={14} />
              </button>
            )}
          </div>
        </div>

        {kieStatus && (
          <div className={`alert-banner ${kieStatus.ok ? 'success' : 'error'}`} style={{ marginTop: 12, marginBottom: 0 }}>
            <span>{kieStatus.text}</span>
          </div>
        )}

        {hasAnyKieKey && (
          <div style={{ marginTop: 18, paddingTop: 16, borderTop: '1px solid var(--separator)' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 14 }}>
              <div>
                <div style={{ fontSize: 14.5, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Tag size={15} style={{ color: 'var(--green)' }} />
                  Auto-Select Lowest Price Model
                </div>
                <div style={{ fontSize: 12.5, color: 'var(--ink-secondary)', marginTop: 2 }}>
                  Cheapest in {settings.kieModality === 'all' ? 'all models' : settings.kieModality}: <strong>{lowestModel.name}</strong> ({lowestModel.priceLabel})
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={settings.kieAutoLowestPrice}
                className={`ios-switch ${settings.kieAutoLowestPrice ? 'on' : ''}`}
                onClick={handleToggleLowestPrice}
              />
            </div>

            <div className="segmented" style={{ marginBottom: 12 }}>
              {(['image', 'video', 'audio', 'all'] as const).map((mod) => (
                <button
                  key={mod}
                  type="button"
                  className={`seg-btn ${settings.kieModality === mod ? 'active' : ''}`}
                  onClick={() => handleModalityChange(mod)}
                  style={{ textTransform: 'capitalize' }}
                >
                  {mod}
                </button>
              ))}
            </div>

            <div className="kie-model-list">
              {sortedKieModels.map((model, idx) => {
                const isSelected = settings.kieSelectedModel === model.id;
                return (
                  <button
                    key={model.id}
                    type="button"
                    className={`kie-model-row ${isSelected ? 'selected' : ''}`}
                    onClick={() =>
                      onChangeSettings({
                        ...settings,
                        kieSelectedModel: model.id,
                        kieAutoLowestPrice: idx === 0,
                      })
                    }
                  >
                    <div style={{ minWidth: 0 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                        <span style={{ fontSize: 13.5, fontWeight: 700 }}>{model.name}</span>
                        {idx === 0 && (
                          <span className="status-badge completed">Lowest Price</span>
                        )}
                      </div>
                      <div style={{ fontSize: 11.5, color: 'var(--ink-tertiary)', marginTop: 2 }}>
                        {model.provider} · {model.modality.toUpperCase()} · {model.resolution} · {model.creditsLabel}
                      </div>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                      <span className="price-pill">{model.priceLabel}</span>
                      {isSelected && <Check size={16} style={{ color: 'var(--blue)' }} />}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* Instant Dispatch Token (Optional) */}
      <div className="ios-card">
        <div className="card-eyebrow">
          <span>Runner Instant Trigger (Optional)</span>
          <span style={{ color: hasAnyGhToken ? 'var(--green)' : 'var(--ink-tertiary)' }}>
            {savedCreds.hasGithubToken ? `Saved · ${savedCreds.githubTokenPreview}` : (githubToken ? 'Instant <2s Dispatch' : 'Auto Queue Pickup Active')}
          </span>
        </div>
        <p style={{ margin: '0 0 12px', fontSize: 13.5, color: 'var(--ink-secondary)', lineHeight: 1.5 }}>
          Jobs automatically run via scheduled runner pickup without a token. Add a fine-grained GitHub token with <code>Actions: write</code> on <code>Airpyk-98/opuscar-studio</code> to trigger runs in under 2 seconds.
        </p>
        <div style={{ display: 'flex', gap: 8, width: '100%' }}>
          <input
            id="github-pat-input"
            className="ios-input"
            style={{ minWidth: 0, flex: 1 }}
            type="password"
            autoComplete="off"
            value={githubToken}
            onChange={(e) => onChangeGithubToken(e.target.value)}
            placeholder={
              savedCreds.hasGithubToken
                ? `Saved (${savedCreds.githubTokenPreview}) — enter new token to replace`
                : 'Optional: ghp_... or github_pat_...'
            }
          />
          <button
            type="button"
            className="secondary-btn"
            onClick={handleVerifyGh}
            disabled={!hasAnyGhToken || ghChecking}
            style={{ flex: '0 0 auto' }}
          >
            {ghChecking ? <Loader2 size={14} className="spin" /> : <ShieldCheck size={14} />}
            Verify
          </button>
          {savedCreds.hasGithubToken && (
            <button
              type="button"
              className="secondary-btn"
              onClick={() => onClearCredential('githubToken')}
              title="Remove saved GitHub token from account"
              style={{ flex: '0 0 auto', color: 'var(--red)' }}
            >
              <Trash2 size={14} />
            </button>
          )}
        </div>
        {ghStatus && (
          <div className={`alert-banner ${ghStatus.ok ? 'success' : 'error'}`} style={{ marginTop: 10, marginBottom: 0 }}>
            <span>{ghStatus.text}</span>
          </div>
        )}
      </div>

      <div style={{ marginTop: 18, display: 'flex', justifyContent: 'flex-end' }}>
        <button
          type="button"
          className="primary-run-btn"
          style={{ width: 'auto', padding: '12px 22px' }}
          onClick={onSavePreferences}
          disabled={savingPrefs}
        >
          {savingPrefs ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
          Save Credentials & Preferences
        </button>
      </div>
    </div>
  );
};

