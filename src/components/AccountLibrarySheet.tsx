import React, { useState } from 'react';
import type { User } from 'firebase/auth';
import {
  CheckCircle2,
  Copy,
  Download,
  Film,
  LogOut,
  X,
} from 'lucide-react';
import type { VideoJob } from '../types';

interface Props {
  open: boolean;
  user: User | null;
  jobs: VideoJob[];
  onClose: () => void;
  onSignOut: () => Promise<void>;
  onOpenJob: (jobId: string) => void;
}

export const AccountLibrarySheet: React.FC<Props> = ({
  open,
  user,
  jobs,
  onClose,
  onSignOut,
  onOpenJob,
}) => {
  const [copiedId, setCopiedId] = useState<string | null>(null);

  if (!open || !user) return null;

  const uploadedVideos = jobs.filter((j) => j.status === 'completed' && Boolean(j.videoUrl));
  const activeCount = jobs.filter((j) => !['completed', 'failed'].includes(j.status)).length;
  const totalSeconds = uploadedVideos.reduce((acc, j) => acc + (Number(j.durationSec) || 0), 0);

  const copyLink = async (url: string, id: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 2000);
    } catch {
      window.prompt('Copy video URL:', url);
    }
  };

  return (
    <div className="sheet-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="Account & Uploaded Animations">
      <div className="sheet-panel" onClick={(e) => e.stopPropagation()}>
        <div className="sheet-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            {user.photoURL ? (
              <img src={user.photoURL} alt={user.displayName || 'Account'} className="avatar-img" style={{ width: 42, height: 42 }} />
            ) : (
              <div className="avatar-img" style={{ width: 42, height: 42, fontSize: 16 }}>
                {(user.displayName || user.email || 'U').slice(0, 1).toUpperCase()}
              </div>
            )}
            <div>
              <div style={{ fontSize: 16, fontWeight: 700 }}>{user.displayName || 'Creator Account'}</div>
              <div style={{ fontSize: 12.5, color: 'var(--ink-secondary)' }}>{user.email}</div>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="secondary-btn" onClick={onSignOut}>
              <LogOut size={14} />
              Sign Out
            </button>
            <button type="button" className="icon-circle-btn" onClick={onClose} aria-label="Close">
              <X size={18} />
            </button>
          </div>
        </div>

        <div className="sheet-body">
          {/* Quick Stats */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 10, marginBottom: 20 }}>
            <div className="ios-card" style={{ padding: 14, textAlign: 'center' }}>
              <div style={{ fontSize: 22, fontWeight: 700, color: 'var(--green)', fontVariantNumeric: 'tabular-nums' }}>
                {uploadedVideos.length}
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--ink-tertiary)', fontWeight: 600 }}>Uploaded</div>
            </div>
            <div className="ios-card" style={{ padding: 14, textAlign: 'center' }}>
              <div style={{ fontSize: 22, fontWeight: 700, color: 'var(--blue)', fontVariantNumeric: 'tabular-nums' }}>
                {activeCount}
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--ink-tertiary)', fontWeight: 600 }}>In Progress</div>
            </div>
            <div className="ios-card" style={{ padding: 14, textAlign: 'center' }}>
              <div style={{ fontSize: 22, fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}>
                {totalSeconds}s
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--ink-tertiary)', fontWeight: 600 }}>Runtime</div>
            </div>
          </div>

          <div className="card-eyebrow">
            <span>Uploaded Animations Library</span>
            <span>{uploadedVideos.length} ready</span>
          </div>

          {uploadedVideos.length === 0 ? (
            <div className="ios-card" style={{ textAlign: 'center', padding: '40px 20px' }}>
              <Film size={32} style={{ color: 'var(--ink-tertiary)', marginBottom: 10 }} />
              <div style={{ fontWeight: 700, fontSize: 15 }}>No Uploaded Animations Yet</div>
              <p style={{ margin: '6px 0 0', fontSize: 13, color: 'var(--ink-secondary)' }}>
                Every animation successfully rendered and uploaded will automatically appear here for instant preview and download.
              </p>
            </div>
          ) : (
            <div className="library-grid">
              {uploadedVideos.map((job) => (
                <div key={job.id} className="library-item">
                  <video
                    src={job.videoUrl}
                    poster={job.posterUrl || undefined}
                    controls
                    playsInline
                    preload="metadata"
                  />
                  <div className="library-item-body">
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span className="status-badge completed">
                        <CheckCircle2 size={11} />
                        Uploaded
                      </span>
                      <span style={{ fontSize: 11.5, color: 'var(--ink-tertiary)' }}>
                        {job.completedAt ? new Date(job.completedAt).toLocaleDateString() : ''}
                      </span>
                    </div>
                    <div style={{ fontSize: 15, fontWeight: 700 }}>
                      {job.resolvedTitle || job.inputTitle || job.styleName}
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--ink-secondary)' }}>
                      {job.styleName} · {job.aspectRatio} · {job.durationSec}s · {job.quality}
                    </div>
                    <div style={{ display: 'flex', gap: 8, marginTop: 4, flexWrap: 'wrap' }}>
                      <button
                        type="button"
                        className="secondary-btn"
                        style={{ flex: 1 }}
                        onClick={() => copyLink(job.videoUrl!, job.id)}
                      >
                        <Copy size={13} />
                        {copiedId === job.id ? 'Copied!' : 'Copy Link'}
                      </button>
                      <a
                        className="secondary-btn"
                        style={{ flex: 1, background: 'var(--blue)', color: '#fff', borderColor: 'var(--blue)' }}
                        href={job.downloadUrl || job.videoUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        <Download size={13} />
                        Download
                      </a>
                      <button
                        type="button"
                        className="secondary-btn"
                        onClick={() => {
                          onOpenJob(job.id);
                          onClose();
                        }}
                      >
                        Details
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
