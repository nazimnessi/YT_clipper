export interface EngineSettingsValues {
  USE_SUGGESTED_VIDEO_LAYOUT: boolean;
  CLIPS_TO_DOWNLOAD: number | 'All';
  NICHE: string;
  NICHE_DAYS: number;
  NICHE_LANGUAGE: string;
}

export const DEFAULT_ENGINE_SETTINGS: EngineSettingsValues = {
  USE_SUGGESTED_VIDEO_LAYOUT: true,
  CLIPS_TO_DOWNLOAD: 'All',
  NICHE: '',
  NICHE_DAYS: 7,
  NICHE_LANGUAGE: 'en',
};

export type RecurrenceFrequency =
  | 'hourly'
  | 'daily'
  | 'weekly'
  | 'weekdays'
  | 'monthly';

export type RecurrenceState = 'enabled' | 'paused' | 'cancelled';

export interface RecurrenceConfig {
  id: string;
  frequency: RecurrenceFrequency;
  interval: number;
  weekdays?: number[]; // ISO weekdays: 1 (Mon) .. 7 (Sun)
  timezone: string;
  state: RecurrenceState;
}

export interface JobConfigSnapshot {
  source_type: 'url' | 'niche';
  video_url?: string | null;
  niche?: string | null;
  niche_days?: number;
  niche_language?: string;
  clips?: number;
  all_clips?: boolean;
  min_sec?: number;
  max_sec?: number;
  layout?: 'auto' | 'single' | 'stacked' | 'wide';
  use_suggested_video_layout?: boolean;
  upload_to_youtube?: boolean;
  privacy?: 'private' | 'unlisted' | 'public';
  recurrence?: RecurrenceConfig;
}
