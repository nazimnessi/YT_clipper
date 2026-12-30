import { useCallback, useEffect, useState } from 'react';
import { supabase } from '../lib/supabase';
import { useAuth } from '../auth/AuthContext';
import type { Job } from '../types/job';

const POLL_INTERVAL_MS = 5000;

interface UseJobsResult {
  jobs: Job[];
  loading: boolean;
  isRefreshing: boolean;
  error: string | null;
  refetch: () => Promise<void>;
}

export function useJobs(): UseJobsResult {
  const { user } = useAuth();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchJobs = useCallback(
    async (isBackground = false) => {
      if (!user) {
        setJobs([]);
        setLoading(false);
        return;
      }

      if (isBackground) {
        setIsRefreshing(true);
      } else {
        setLoading(true);
      }

      try {
        const { data, error: queryError } = await supabase
          .from('jobs')
          .select('*')
          .eq('user_id', user.id)
          .order('created_at', { ascending: false });

        if (queryError) {
          setError(queryError.message);
          return;
        }

        setJobs((data as Job[]) ?? []);
        setError(null);
      } catch (err) {
        setError(
          err instanceof Error ? err.message : 'Failed to load jobs.'
        );
      } finally {
        setLoading(false);
        setIsRefreshing(false);
      }
    },
    [user]
  );

  useEffect(() => {
    void fetchJobs(false);

    const intervalId = window.setInterval(() => {
      void fetchJobs(true);
    }, POLL_INTERVAL_MS);

    return () => {
      window.clearInterval(intervalId);
    };
  }, [fetchJobs]);

  const refetch = useCallback(() => fetchJobs(true), [fetchJobs]);

  return { jobs, loading, isRefreshing, error, refetch };
}
