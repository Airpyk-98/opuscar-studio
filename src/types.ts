export type CreationMode = 'ai_auto' | 'title_only' | 'title_and_script';
export type AspectRatio = '16:9' | '9:16' | '1:1' | '4:5';
export type VideoQuality = '720p24' | '1080p24' | '1080p30' | '1080p60';
export type VoiceMode = 'auto' | 'music_only' | 'silent';

export const KOKORO_VOICES = [
  { id: 'af_heart', label: 'Heart · US Female (Warm & Natural)' },
  { id: 'af_bella', label: 'Bella · US Female (Clear Explainer)' },
  { id: 'am_michael', label: 'Michael · US Male (Documentary)' },
  { id: 'am_adam', label: 'Adam · US Male (Deep Storyteller)' },
  { id: 'bf_emma', label: 'Emma · UK Female (Crisp Editorial)' },
  { id: 'bm_george', label: 'George · UK Male (Classic Narrator)' },
  { id: 'af_nova', label: 'Nova · US Female (Energetic)' },
  { id: 'am_fenrir', label: 'Fenrir · US Male (Dramatic)' },
] as const;

export interface PlanStep {
  id: string;
  label: string;
  status: 'pending' | 'in_progress' | 'done' | 'failed';
  detail?: string;
  updatedAt?: string;
}

export interface JobLogEntry {
  ts: string;
  level: 'info' | 'success' | 'warn' | 'error';
  stage: string;
  message: string;
}

export interface VideoJob {
  id: string;
  ownerId: string;
  ownerEmail?: string;
  ownerName?: string;
  mode: CreationMode;
  inputTitle?: string;
  inputScript?: string;
  inputPrompt?: string;
  resolvedTitle?: string;
  resolvedScript?: string;
  styleSlug: string;
  styleName: string;
  styleCategory?: string;
  aspectRatio: AspectRatio;
  durationSec: number;
  quality: VideoQuality;
  voiceMode: VoiceMode;
  ttsVoice?: string;
  providerName: string;
  baseUrl?: string;
  modelId: string;
  checkpointStage?: string;
  checkpointKiePrompts?: string[];
  checkpointFilmJs?: string;
  checkpointKieUrls?: string[];
  kieEnabled?: boolean;
  kieModelId?: string;
  kieModelPrice?: string;
  status:
    | 'queued'
    | 'dispatched'
    | 'initializing'
    | 'planning'
    | 'building'
    | 'rendering'
    | 'uploading'
    | 'completed'
    | 'failed';
  progress: number;
  currentStage: string;
  planSteps?: PlanStep[];
  recentLogs?: JobLogEntry[];
  githubRunId?: string;
  githubRunUrl?: string;
  dispatchMode?: 'instant' | 'queue';
  videoUrl?: string;
  downloadUrl?: string;
  posterUrl?: string;
  hfRepo?: string;
  hfPath?: string;
  fileSizeBytes?: number;
  errorMessage?: string;
  createdAt: string;
  updatedAt: string;
  completedAt?: string;
}

export interface UserStudioSettings {
  ownerId?: string;
  providerName: string;
  baseUrl: string;
  modelId: string;
  kieSelectedModel: string;
  kieAutoLowestPrice: boolean;
  kieModality: 'image' | 'video' | 'audio' | 'all';
  kieImageMode?: 'required_only' | 'always' | 'off';
  defaultAspectRatio: AspectRatio;
  defaultDurationSec: number;
  defaultQuality: VideoQuality;
  defaultStyleSlug: string;
  updatedAt?: string;
}

export interface SavedAccountCredentials {
  hasApiKey: boolean;
  apiKeyPreview: string;
  hasKieApiKey: boolean;
  kieApiKeyPreview: string;
  hasGithubToken: boolean;
  githubTokenPreview: string;
  updatedAt?: string;
}

export const PROVIDER_PRESETS = [
  {
    name: 'NVIDIA NIM',
    baseUrl: 'https://integrate.api.nvidia.com/v1',
    defaultModel: 'nvidia/nemotron-3.5-lightning-30b-a3b',
    models: [
      'nvidia/nemotron-3.5-lightning-30b-a3b',
      'google/gemma-3-12b-it',
      'qwen/qwen4-35b-a3b',
      'nvidia/nemotron-3.5-super-vl-120b-a12b',
      'z-ai/glm-5.3-flash',
      'moonshotai/kimi-k3.1-pro',
      'minimaxai/minimax-m3.1-flash',
      'deepseek-ai/deepseek-v4.1-flash',
    ],
  },
  {
    name: 'Kie.ai GPT-6 (Codex)',
    baseUrl: 'https://api.kie.ai/codex/v1/responses',
    defaultModel: 'gpt-6.2-sol',
    models: ['gpt-6.2-sol', 'gpt-6.1-terra', 'gpt-6.3-astra', 'gpt-6.1-sol', 'gpt-5.6-luna'],
  },
  {
    name: 'Kie.ai Chat',
    baseUrl: 'https://api.kie.ai/openai/v1/responses',
    defaultModel: 'deepseek-v4-1-flash',
    models: ['deepseek-v4-1-flash', 'kimi-k3'],
  },
  {
    name: 'DeepSeek Direct',
    baseUrl: 'https://api.deepseek.com/v1',
    defaultModel: 'deepseek-flash',
    models: ['deepseek-flash', 'deepseek-v4-pro'],
  },
  {
    name: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    defaultModel: 'gpt-4.1',
    models: ['gpt-4.1', 'gpt-4.1-mini', 'o4-mini'],
  },
  {
    name: 'OpenRouter',
    baseUrl: 'https://openrouter.ai/api/v1',
    defaultModel: 'deepseek/deepseek-v4.1-flash',
    models: ['deepseek/deepseek-v4.1-flash', 'openai/gpt-4.1'],
  },
  {
    name: 'Custom OpenAI-Compatible',
    baseUrl: 'https://api.kie.ai/openai/v1/responses',
    defaultModel: 'deepseek-v4-1-flash',
    models: [],
  },
];
