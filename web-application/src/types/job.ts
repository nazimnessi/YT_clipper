import type { JobConfigSnapshot } from './engineSettings';

export type JobStatus =
  | 'scheduled'
  | 'pending'
  | 'processing'
  | 'completed'
  | 'failed'
  | 'cancelled';

export interface Job {
  id: string;
  user_id: string | null;
  video_url: string | null;
  video_title: string | null;
  status: JobStatus;
  progress: number | null;
  result: Record<string, unknown> | null;
  error: string | null;
  worker_id: string | null;
  job_config: JobConfigSnapshot | null;
  scheduled_at: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export type JobLogLevel = 'INFO' | 'WARNING' | 'ERROR';
export type JobLogEventType =
  | 'log'
  | 'step_started'
  | 'step_completed'
  | 'step_failed'
  | 'step_skipped'
  | 'progress';

export interface JobLog {
  id: string;
  job_id: string;
  user_id: string;
  level: JobLogLevel;
  message: string;
  event_type: JobLogEventType;
  step: string | null;
  progress: number | null;
  metadata: Record<string, unknown> | null;
  created_at: string;
}
