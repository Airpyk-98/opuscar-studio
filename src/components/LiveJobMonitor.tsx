import React, { useState } from 'react';
import {
  CheckCircle2,
  Circle,
  Copy,
  Download,
  ExternalLink,
  Film,
  Loader2,
  RefreshCw,
  RotateCcw,
  Terminal,
  Trash2,
  XCircle,
} from 'lucide-react';
import type { VideoJob } from '../types';

interface Props {
  jobs: VideoJob[];
  selectedJobId: string | null;
  onSelectJob: (id: string) => void;
  onSyncJob: (id: string) => Promise<void>;
  onRetryJob: (id: string) => Promise<void>;
  onDeleteJob: (id: string) => Promise<void>;
}

function getResumeLabel(job: VideoJob): string {
  if (Array.isArray(job.checkpointKieUrls) && job.checkpointKieUrls.length > 0) {
    return 'Resume from Render';
  }
  if (job.checkpointFilmJs && job.checkpointFilmJs.trim().length > 0) {
    return 'Resume from Media & Render';
  }
  if (
    job.resolvedScript &&
    job.resolvedScript.trim().length > 0 &&
    (job.checkpointStage || ['ai_auto', 'title_only'].includes(job.mode))
  ) {
    return 'Resume from Film Coding';
  }
  return job.status === 'queued' ? 'Retry Dispatch' : 'Retry Production';
}

function statusGroup(status: VideoJob['status']): 'completed' | 'failed' | 'queued' | 'running' {
  if (status === 'completed') return 'completed';
  if (status === 'failed') return 'failed';
  if (status === 'queued') return 'queued';
  return 'running';
}

function formatBytes(bytes?: number) {
  if (!bytes) return '';
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const LiveJobMonitor: React.FC<Props> = ({
  jobs,
  selectedJobId,
  onSelectJob,
  onSyncJob,
  onRetryJob,
  onDeleteJob,
}) => {
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [retrying, setRetrying] = useState(false);

  const activeJob = jobs.find((j) => j.id === selectedJobId) || jobs[0] || null;
  const canResume = Boolean(activeJob && ['failed', 'queued', 'dispatched'].includes(activeJob.status));

  const copyLink = async (url: string, id: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 2000);
    } catch {
      window.prompt('Copy video URL:', url);
    }
  };

  const handleSync = async () => {
    if (!activeJob) return;
    setSyncing(true);
    try {
      await onSyncJob(activeJob.id);
    } finally {
      setSyncing(false);
    }
  };

  const handleRetry = async () => {
    if (!activeJob) return;
    setRetrying(true);
    try {
      await onRetryJob(activeJob.id);
    } finally {
      setRetrying(false);
    }
  };

  if (jobs.length === 0) {
    return (
      <div className="ios-card" style={{ textAlign: 'center', padding: '56px 24px' }}>
        <Film size={38} style={{ color: 'var(--ink-tertiary)', marginBottom: 12 }} />
        <h2 style={{ margin: '0 0 6px', fontSize: 19 }}>No Productions Yet</h2>
        <p style={{ margin: 0, color: 'var(--ink-secondary)', fontSize: 14 }}>
          Configure your title, script, or AI Auto prompt in Studio and tap Run Production to watch live progress here.
        </p>
      </div>
    );
  }

  return (
    <div className="monitor-grid">
      {/* Left Queue / History List */}
      <div className="job-list">
        {jobs.map((job) => {
          const grp = statusGroup(job.status);
          const isSelected = activeJob?.id === job.id;
          return (
            <button
              key={job.id}
              type="button"
              className={`job-list-item ${isSelected ? 'active' : ''}`}
              onClick={() => onSelectJob(job.id)}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <span className={`status-badge ${grp}`}>
                  {grp === 'running' && <Loader2 size={11} className="spin" />}
                  {grp === 'completed' && <CheckCircle2 size={11} />}
                  {grp === 'failed' && <XCircle size={11} />}
                  {job.status}
                </span>
                <span style={{ fontSize: 12, fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}>
                  {Math.round(job.progress || 0)}%
                </span>
              </div>
              <div style={{ fontSize: 14, fontWeight: 700, lineHeight: 1.25 }}>
                {job.resolvedTitle || job.inputTitle || job.styleName}
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--ink-tertiary)' }}>
                {job.styleName} · {job.aspectRatio} · {job.durationSec}s
              </div>
            </button>
          );
        })}
      </div>

      {/* Right Live Progress + Renewing Plan + Logs + Video Preview */}
      {activeJob && (
        <div className="ios-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
                <span className={`status-badge ${statusGroup(activeJob.status)}`}>
                  {activeJob.status}
                </span>
                <span style={{ fontSize: 12, color: 'var(--ink-tertiary)' }}>
                  {activeJob.styleName} · {activeJob.aspectRatio} · {activeJob.durationSec}s · {activeJob.quality}
                </span>
              </div>
              <h2 style={{ margin: 0, fontSize: 21, letterSpacing: '-0.025em' }}>
                {activeJob.resolvedTitle || activeJob.inputTitle || 'Untitled Production'}
              </h2>
            </div>

            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {canResume && (
                <button
                  type="button"
                  className="primary-run-btn"
                  style={{ width: 'auto', padding: '8px 14px', fontSize: 13, borderRadius: 12 }}
                  onClick={handleRetry}
                  disabled={retrying}
                  title="Resume this job from its last completed checkpoint"
                >
                  {retrying ? <Loader2 size={14} className="spin" /> : <RotateCcw size={14} />}
                  {retrying ? 'Resuming...' : getResumeLabel(activeJob)}
                </button>
              )}
              <button
                type="button"
                className="secondary-btn"
                onClick={handleSync}
                disabled={syncing}
                title="Pull latest status from runner"
              >
                <RefreshCw size={14} className={syncing ? 'spin' : ''} />
                Sync
              </button>
              {activeJob.githubRunUrl && (
                <a
                  className="secondary-btn"
                  href={activeJob.githubRunUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <ExternalLink size={14} />
                  Runner
                </a>
              )}
              <button
                type="button"
                className="secondary-btn"
                onClick={() => onDeleteJob(activeJob.id)}
                title="Delete job"
                style={{ color: 'var(--red)' }}
              >
                <Trash2 size={14} />
              </button>
            </div>
          </div>

          {/* Live Percentage Progress Bar */}
          <div style={{ marginTop: 18 }}>
            <div className="progress-header">
              <div>
                <div style={{ fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--ink-tertiary)' }}>
                  Live Progress
                </div>
                <div style={{ fontSize: 14, fontWeight: 600, marginTop: 3 }}>
                  {activeJob.currentStage}
                </div>
              </div>
              <div className="progress-pct">{Math.round(activeJob.progress || 0)}%</div>
            </div>
            <div className="progress-track" role="progressbar" aria-valuenow={Math.round(activeJob.progress || 0)} aria-valuemin={0} aria-valuemax={100}>
              <div
                className={`progress-fill ${activeJob.status === 'failed' ? 'failed' : ''}`}
                style={{ width: `${Math.max(2, Math.min(100, activeJob.progress || 0))}%` }}
              />
            </div>
          </div>

          {activeJob.errorMessage && (
            <div
              className="alert-banner error"
              role="alert"
              style={{ flexDirection: 'column', alignItems: 'stretch', gap: 10 }}
            >
              <span>{activeJob.errorMessage}</span>
              {canResume && (
                <div>
                  <button
                    type="button"
                    className="primary-run-btn"
                    style={{ width: 'auto', padding: '8px 14px', fontSize: 13, borderRadius: 10 }}
                    onClick={handleRetry}
                    disabled={retrying}
                  >
                    {retrying ? <Loader2 size={14} className="spin" /> : <RotateCcw size={14} />}
                    {retrying ? 'Resuming from checkpoint...' : getResumeLabel(activeJob)}
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Completed Video Preview + Copy / Download */}
          {activeJob.status === 'completed' && activeJob.videoUrl && (
            <div className="video-preview-wrap">
              <video
                src={activeJob.videoUrl}
                poster={activeJob.posterUrl || undefined}
                controls
                playsInline
                preload="metadata"
              />
              <div className="video-actions-bar">
                <div style={{ fontSize: 12.5, color: 'var(--ink-secondary)' }}>
                  <strong>Hosted Video Ready</strong>
                  {activeJob.fileSizeBytes ? ` · ${formatBytes(activeJob.fileSizeBytes)}` : ''}
                </div>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="secondary-btn"
                    onClick={() => copyLink(activeJob.videoUrl!, activeJob.id)}
                  >
                    <Copy size={14} />
                    {copiedId === activeJob.id ? 'Copied Link!' : 'Copy Video Link'}
                  </button>
                  <a
                    className="primary-run-btn"
                    style={{ width: 'auto', padding: '9px 16px', fontSize: 13.5, borderRadius: 12, textDecoration: 'none' }}
                    href={activeJob.downloadUrl || activeJob.videoUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <Download size={15} />
                    Download MP4
                  </a>
                </div>
              </div>
            </div>
          )}

          {/* Live-Renewing Production Plan */}
          {activeJob.planSteps && activeJob.planSteps.length > 0 && (
            <div style={{ marginTop: 18 }}>
              <div className="card-eyebrow">
                <span>Live Production Plan</span>
                <span>
                  {activeJob.planSteps.filter((s) => s.status === 'done').length} / {activeJob.planSteps.length} complete
                </span>
              </div>
              <div className="plan-list">
                {activeJob.planSteps.map((step) => (
                  <div key={step.id} className={`plan-row ${step.status}`}>
                    <div style={{ marginTop: 1 }}>
                      {step.status === 'done' && <CheckCircle2 size={17} style={{ color: 'var(--green)' }} />}
                      {step.status === 'in_progress' && <Loader2 size={17} className="spin" style={{ color: 'var(--blue)' }} />}
                      {step.status === 'failed' && <XCircle size={17} style={{ color: 'var(--red)' }} />}
                      {step.status === 'pending' && <Circle size={17} style={{ color: 'var(--ink-tertiary)' }} />}
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className="plan-step-title">{step.label}</div>
                      {step.detail && <div className="plan-step-detail">{step.detail}</div>}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Generated Script Preview */}
          {activeJob.resolvedScript && (
            <div style={{ marginTop: 14, marginBottom: 16 }}>
              <div className="card-eyebrow"><span>Production Script</span></div>
              <div
                style={{
                  background: 'var(--bg)',
                  border: '1px solid var(--separator)',
                  borderRadius: 14,
                  padding: '12px 14px',
                  fontSize: 13.5,
                  lineHeight: 1.55,
                  whiteSpace: 'pre-wrap',
                }}
              >
                {activeJob.resolvedScript}
              </div>
            </div>
          )}

          {/* Live Streaming Logs */}
          <div>
            <div className="card-eyebrow">
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <Terminal size={13} />
                Live Event Stream
              </span>
              <span>{(activeJob.recentLogs || []).length} events</span>
            </div>
            <div className="log-console">
              {(activeJob.recentLogs || []).map((entry, idx) => (
                <div key={`${entry.ts}-${idx}`} className="log-line">
                  <span className="log-ts">
                    {entry.ts ? new Date(entry.ts).toLocaleTimeString([], { hour12: false }) : '--:--:--'}
                  </span>
                  <span className={`log-msg ${entry.level}`}>{entry.message}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
