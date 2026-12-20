export type KieModality = 'image' | 'video' | 'audio';

export interface KieModel {
  id: string;
  name: string;
  provider: string;
  modality: KieModality;
  unitPriceUsd: number;
  priceLabel: string;
  creditsLabel: string;
  resolution: string;
  badge?: string;
}

export const KIE_MODELS: KieModel[] = [
  // Audio (lowest first)
  {
    id: 'seed-audio/1.5-t2a',
    name: 'Seed Audio 1.5 Text-to-Audio',
    provider: 'ByteDance',
    modality: 'audio',
    unitPriceUsd: 0.00225,
    priceLabel: '$0.00225 / sec',
    creditsLabel: '0.45 cr / s',
    resolution: 'Studio Stereo',
    badge: 'Lowest Audio',
  },
  {
    id: 'seed-audio/1.5-v2a',
    name: 'Seed Audio 1.5 Video-to-Audio',
    provider: 'ByteDance',
    modality: 'audio',
    unitPriceUsd: 0.0135,
    priceLabel: '$0.0135 / sec',
    creditsLabel: '2.7 cr / s',
    resolution: 'Synced Foley',
  },
  {
    id: 'longcat/avatar-1.6-480p',
    name: 'LongCat Avatar 1.6 (480p)',
    provider: 'LongCat',
    modality: 'audio',
    unitPriceUsd: 0.03,
    priceLabel: '$0.03 / sec',
    creditsLabel: '6 cr / s',
    resolution: '480p Talking',
  },

  // Video (lowest first)
  {
    id: 'grok-imagine/video-480p',
    name: 'Grok Imagine Video 480p',
    provider: 'xAI',
    modality: 'video',
    unitPriceUsd: 0.012,
    priceLabel: '$0.012 / sec',
    creditsLabel: '2.4 cr / s',
    resolution: '480p',
    badge: 'Lowest Video',
  },
  {
    id: 'grok-imagine/video-1.5-480p',
    name: 'Grok Imagine Video 1.5 (480p)',
    provider: 'xAI',
    modality: 'video',
    unitPriceUsd: 0.012,
    priceLabel: '$0.012 / sec',
    creditsLabel: '2.4 cr / s',
    resolution: '480p I2V',
  },
  {
    id: 'grok-imagine/video-720p',
    name: 'Grok Imagine Video 720p',
    provider: 'xAI',
    modality: 'video',
    unitPriceUsd: 0.0225,
    priceLabel: '$0.0225 / sec',
    creditsLabel: '4.5 cr / s',
    resolution: '720p HD',
  },
  {
    id: 'minimax/h3-768p',
    name: 'MiniMax H3 (768p)',
    provider: 'MiniMax',
    modality: 'video',
    unitPriceUsd: 0.04,
    priceLabel: '$0.04 / sec',
    creditsLabel: '8 cr / s',
    resolution: '768p',
  },
  {
    id: 'kling/4.5-preview-480p',
    name: 'Kling 4.5 Preview (480p)',
    provider: 'Kuaishou',
    modality: 'video',
    unitPriceUsd: 0.044,
    priceLabel: '$0.044 / sec',
    creditsLabel: '8.8 cr / s',
    resolution: '480p + Audio',
  },
  {
    id: 'seedance/2',
    name: 'Seedance 2',
    provider: 'ByteDance',
    modality: 'video',
    unitPriceUsd: 0.057,
    priceLabel: '$0.057 / sec',
    creditsLabel: '11.4 cr / s',
    resolution: '1080p',
  },
  {
    id: 'kling-4.0/flash-reference-to-video',
    name: 'Kling 4.0 Flash (720p)',
    provider: 'Kuaishou',
    modality: 'video',
    unitPriceUsd: 0.085,
    priceLabel: '$0.085 / sec',
    creditsLabel: '17 cr / s',
    resolution: '720p Fast',
  },
  {
    id: 'google/veo-3.1-lite',
    name: 'Google Veo 3.1 Lite (1080p)',
    provider: 'Google',
    modality: 'video',
    unitPriceUsd: 0.175,
    priceLabel: '$0.175 / clip',
    creditsLabel: '35 cr / clip',
    resolution: '1080p Full HD',
  },
  {
    id: 'kling/4.5-preview-1080p',
    name: 'Kling 4.5 Preview (1080p)',
    provider: 'Kuaishou',
    modality: 'video',
    unitPriceUsd: 0.177,
    priceLabel: '$0.177 / sec',
    creditsLabel: '35.4 cr / s',
    resolution: '1080p + Audio',
  },

  // Image (lowest first)
  {
    id: 'ideogram/v3-text-to-image',
    name: 'Ideogram V3',
    provider: 'Ideogram',
    modality: 'image',
    unitPriceUsd: 0.0175,
    priceLabel: '$0.0175 / img',
    creditsLabel: '3.5 cr / img',
    resolution: '1K Crisp Type',
    badge: 'Lowest Image',
  },
  {
    id: 'google/nano-banana-2.1',
    name: 'Google Nano Banana 2.1 (1K)',
    provider: 'Google',
    modality: 'image',
    unitPriceUsd: 0.02,
    priceLabel: '$0.02 / img',
    creditsLabel: '4 cr / img',
    resolution: '1K Fast',
  },
  {
    id: 'flux-2/pro-text-to-image',
    name: 'FLUX 2 Pro',
    provider: 'Black Forest Labs',
    modality: 'image',
    unitPriceUsd: 0.025,
    priceLabel: '$0.025 / img',
    creditsLabel: '5 cr / img',
    resolution: '2K Photoreal',
  },
  {
    id: 'ideogram/v4.6-dev',
    name: 'Ideogram 4.6 Dev (2K)',
    provider: 'Ideogram',
    modality: 'image',
    unitPriceUsd: 0.025,
    priceLabel: '$0.025 / img',
    creditsLabel: '5 cr / img',
    resolution: '2K',
  },
  {
    id: 'gpt-image/2-1k',
    name: 'GPT Image 2 (1K)',
    provider: 'OpenAI',
    modality: 'image',
    unitPriceUsd: 0.03,
    priceLabel: '$0.03 / img',
    creditsLabel: '6 cr / img',
    resolution: '1K',
  },
  {
    id: 'gpt-image/2.5-1k',
    name: 'GPT Image 2.5 (1K)',
    provider: 'OpenAI',
    modality: 'image',
    unitPriceUsd: 0.03,
    priceLabel: '$0.03 / img',
    creditsLabel: '6 cr / img',
    resolution: '1K',
  },
  {
    id: '4o-image-api',
    name: '4o Image (GPT-Image-1)',
    provider: 'OpenAI',
    modality: 'image',
    unitPriceUsd: 0.03,
    priceLabel: '$0.03 / img',
    creditsLabel: '6 cr / img',
    resolution: '1K Multi-Ref',
  },
  {
    id: 'google/nano-banana-2.1-2k',
    name: 'Google Nano Banana 2.1 (2K)',
    provider: 'Google',
    modality: 'image',
    unitPriceUsd: 0.03,
    priceLabel: '$0.03 / img',
    creditsLabel: '6 cr / img',
    resolution: '2K',
  },
  {
    id: 'google/nano-banana-pro',
    name: 'Google Nano Banana Pro',
    provider: 'Google',
    modality: 'image',
    unitPriceUsd: 0.09,
    priceLabel: '$0.09 / img',
    creditsLabel: '18 cr / img',
    resolution: '2K Studio',
  },
];

export function getSortedKieModels(modality: KieModality | 'all' = 'all'): KieModel[] {
  const filtered = modality === 'all' ? KIE_MODELS : KIE_MODELS.filter((m) => m.modality === modality);
  return [...filtered].sort((a, b) => a.unitPriceUsd - b.unitPriceUsd);
}

export function getLowestPriceKieModel(modality: KieModality | 'all' = 'image'): KieModel {
  return getSortedKieModels(modality)[0];
}
