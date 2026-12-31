import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { AlertCircle, ArrowLeft, ExternalLink, Film, RotateCcw, Upload } from 'lucide-react';
import { supabase } from '../lib/supabase';
import { useAuth } from '../auth/AuthContext';
import { JobStatusBadge } from '../components/JobStatusBadge';
import { JobLogsSection } from '../components/JobLogsSection';
import { Button } from '../components/ui/button';
import type { Job } from '../types/job';

interface ClipResult {
  index?: number;
  title?: string;
  url?: string;
  start?: number;
  end?: number;
  length?: number;
  layout?: string;
  status?: string;
}

function formatSeconds(sec: number | undefined): string {
  if (typeof sec !== 'number' || Number.isNaN(sec)) return '—';
  if (sec < 60) return `${sec.toFixed(1)}s`;
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}m ${s}s`;
}

export function JobDetailsPage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const [job, setJob] = useState<Job | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [retrying, setRetrying] = useState(false);

  const handleRetry = async () => {
    if (!job || retrying || job.status !== 'failed') return;
    setRetrying(true);
    setError(null);
    try {
      const { error: rpcErr } = await supabase.rpc('retry_failed_job', {
        p_job_id: job.id,
      });
      if (rpcErr) throw rpcErr;
      await fetchJob(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to retry job');
    } finally {
      setRetrying(false);
    }
  };

  const canUpload =
    job !== null &&
    job.status === 'completed' &&
    Array.isArray(job.result?.clips) &&
    job.result.clips.length > 0 &&
    (!job.job_config?.upload_to_youtube ||
      job.result.clips.some((c) => !(c as ClipResult).url));

  const handleUpload = async () => {
    if (!job || uploading) return;
    setUploading(true);
    setError(null);
    try {
      const nextConfig = {
        ...(job.job_config ?? {}),
        upload_to_youtube: true,
      };
      const { error: updateError } = await supabase
        .from('jobs')
        .update({
          status: 'pending',
          error: null,
          completed_at: null,
          job_config: nextConfig,
        })
        .eq('id', job.id)
        .eq('status', 'completed');
      if (updateError) throw updateError;
      await fetchJob(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to queue upload');
    } finally {
      setUploading(false);
    }
  };

  const fetchJob = useCallback(
    async (isBackground = false) => {
      if (!user || !id) {
        setLoading(false);
        return;
      }
      if (!isBackground) {
        setLoading(true);
      }

      try {
        const { data, error: queryError } = await supabase
          .from('jobs')
          .select('*')
          .eq('id', id)
          .maybeSingle();

        if (queryError) {
          throw queryError;
        }
        if (!data) {
          setError('Job not found or you do not have access to it.');
          setJob(null);
        } else {
          setJob(data as Job);
          setError(null);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load job');
      } finally {
        setLoading(false);
      }
    },
    [user, id]
  );

  useEffect(() => {
    void fetchJob(false);
  }, [fetchJob]);

  useEffect(() => {
    if (!job || (job.status !== 'pending' && job.status !== 'processing')) {
      return;
    }

    const timer = window.setInterval(() => {
      void fetchJob(true);
    }, 2500);

    return () => {
      window.clearInterval(timer);
    };
  }, [job, fetchJob]);

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/jobs"
          className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Jobs
        </Link>
      </div>

      {loading ? (
        <div className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">
          Loading job details...
        </div>
      ) : error || !job ? (
        <div className="flex items-center gap-2.5 rounded-xl border border-red-500/30 bg-red-500/10 p-5 text-sm text-red-400">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <span>{error ?? 'Job not found'}</span>
        </div>
      ) : (
        <>
          <div className="rounded-xl border border-border bg-card p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="space-y-1 min-w-0">
                <h1 className="text-xl font-semibold tracking-tight truncate">
                  {job.video_title || job.video_url || `Job ${job.id.slice(0, 8)}`}
                </h1>
                <p className="text-xs font-mono text-muted-foreground">
                  ID: {job.id}
                </p>
              </div>
              <div className="flex items-center gap-2">
                {job.status === 'failed' && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={retrying}
                    onClick={() => void handleRetry()}
                  >
                    <RotateCcw className="mr-1.5 h-4 w-4" />
                    {retrying ? 'Retrying...' : 'Retry'}
                  </Button>
                )}
                {canUpload && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={uploading}
                    onClick={() => void handleUpload()}
                  >
                    <Upload className="mr-1.5 h-4 w-4" />
                    {uploading ? 'Queueing...' : 'Upload'}
                  </Button>
                )}
                <JobStatusBadge status={job.status} />
              </div>
            </div>

            {job.error && (
              <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-400">
                {job.error}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs text-muted-foreground pt-2 border-t border-border">
              <div>
                <span className="block font-medium text-foreground">Created</span>
                {new Date(job.created_at).toLocaleString()}
              </div>
              <div>
                <span className="block font-medium text-foreground">Started</span>
                {job.started_at ? new Date(job.started_at).toLocaleString() : '—'}
              </div>
              <div>
                <span className="block font-medium text-foreground">Completed</span>
                {job.completed_at
                  ? new Date(job.completed_at).toLocaleString()
                  : '—'}
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs text-muted-foreground pt-2 border-t border-border">
              <div>
                <span className="block font-medium text-foreground">Progress</span>
                {job.progress ?? 0}%
              </div>
              <div>
                <span className="block font-medium text-foreground">Total Duration</span>
                {formatSeconds(
                  typeof job.result?.duration_sec === 'number'
                    ? job.result.duration_sec
                    : undefined
                )}
              </div>
              <div>
                <span className="block font-medium text-foreground">Source</span>
                {job.video_url ? (
                  <a
                    href={job.video_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-primary hover:underline truncate max-w-full"
                  >
                    YouTube Video
                    <ExternalLink className="h-3 w-3 shrink-0" />
                  </a>
                ) : (
                  'Niche Discovery'
                )}
              </div>
              <div>
                <span className="block font-medium text-foreground">Worker</span>
                <span className="font-mono">
                  {job.worker_id ? job.worker_id.slice(0, 8) : '—'}
                </span>
              </div>
            </div>
          </div>

          {Array.isArray(job.result?.clips) && job.result.clips.length > 0 && (
            <section className="rounded-xl border border-border bg-card p-5 space-y-3">
              <div className="flex items-center gap-2">
                <Film className="h-5 w-5 text-muted-foreground" />
                <h2 className="text-lg font-semibold">
                  Generated Clips ({job.result.clips.length})
                </h2>
              </div>
              <div className="divide-y divide-border rounded-lg border border-border">
                {(job.result.clips as ClipResult[]).map((clip, idx) => (
                  <div
                    key={clip.index ?? idx}
                    className="flex flex-wrap items-center justify-between gap-3 p-3 text-sm"
                  >
                    <div className="space-y-0.5 min-w-0 flex-1">
                      <p className="font-medium truncate">
                        {clip.index ? `#${clip.index} ` : ''}
                        {clip.title || 'Untitled Clip'}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {typeof clip.length === 'number'
                          ? `${clip.length.toFixed(1)}s`
                          : ''}
                        {clip.layout ? ` • ${clip.layout}` : ''}
                        {clip.status ? ` • ${clip.status}` : ''}
                      </p>
                    </div>
                    {clip.url && (
                      <a
                        href={clip.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-medium hover:bg-accent transition-colors"
                      >
                        Watch Short
                        <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}

          {job.result?.timings && typeof job.result.timings === 'object' && (
            <section className="rounded-xl border border-border bg-card p-5 space-y-3">
              <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider">
                Pipeline Timings
              </h2>
              <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-7 gap-3 text-xs">
                {Object.entries(job.result.timings as Record<string, number>).map(
                  ([stage, sec]) => (
                    <div
                      key={stage}
                      className="rounded-lg border border-border bg-background/60 p-2.5"
                    >
                      <span className="block capitalize text-muted-foreground">
                        {stage}
                      </span>
                      <span className="font-mono font-medium text-foreground">
                        {formatSeconds(sec)}
                      </span>
                    </div>
                  )
                )}
              </div>
            </section>
          )}

          <JobLogsSection
            jobId={job.id}
            jobStatus={job.status}
            workerId={job.worker_id}
            startedAt={job.started_at}
            completedAt={job.completed_at}
          />
        </>
      )}
    </div>
  );
}
