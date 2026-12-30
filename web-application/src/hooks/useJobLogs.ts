import { useCallback, useEffect, useState } from 'react';
import { supabase } from '../lib/supabase';
import { useAuth } from '../auth/AuthContext';
import type { JobLog, JobStatus } from '../types/job';

const POLL_INTERVAL_MS = 2500;

interface UseJobLogsResult {
  logs: JobLog[];
  loading: boolean;
  error: string | null;
  refetch: () => Promise<void>;
}

export function useJobLogs(
  jobId: string | undefined,
  jobStatus: JobStatus | undefined
): UseJobLogsResult {
  const { user } = useAuth();
  const [logs, setLogs] = useState<JobLog[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const fetchLogs = useCallback(
    async (isBackground = false) => {
      if (!user || !jobId) {
        setLogs([]);
        setLoading(false);
        return;
      }

      if (!isBackground) {
        setLoading(true);
      }

      try {
        const { data, error: queryError } = await supabase
          .from('job_logs')
          .select(
            'id, job_id, user_id, level, message, event_type, step, progress, metadata, created_at'
          )
          .eq('job_id', jobId)
          .order('created_at', { ascending: true });

        if (queryError) {
          throw queryError;
        }

        setLogs((data as JobLog[]) ?? []);
        setError(null);
      } catch (err) {
        const msg =
          err instanceof Error ? err.message : 'Failed to load job logs';
        setError(msg);
      } finally {
        setLoading(false);
      }
    },
    [user, jobId]
  );

  useEffect(() => {
    void fetchLogs(false);
  }, [fetchLogs]);

  useEffect(() => {
    const isActive = jobStatus === 'processing' || jobStatus === 'pending';
    if (!isActive || !jobId || !user) {
      return;
    }

    const timer = window.setInterval(() => {
      void fetchLogs(true);
    }, POLL_INTERVAL_MS);

    return () => {
      window.clearInterval(timer);
    };
  }, [jobStatus, jobId, user, fetchLogs]);

  return {
    logs,
    loading,
    error,
    refetch: () => fetchLogs(false),
  };
}
