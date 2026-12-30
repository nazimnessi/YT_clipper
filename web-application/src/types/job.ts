export type JobStatus = 'pending' | 'processing' | 'completed' | 'failed';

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
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}
