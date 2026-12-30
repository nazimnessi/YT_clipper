import { useCallback, useEffect, useState } from "react";
import { supabase } from "../lib/supabase";

export type WorkerHealthStatus = "online" | "processing" | "offline";

export interface WorkerHealthRecord {
  id: string;
  user_id: string;
  worker_id: string;
  worker_name: string;
  status: WorkerHealthStatus;
  current_job_id: string | null;
  last_heartbeat: string;
  started_at: string;
}

const OFFLINE_THRESHOLD_MS = 45_000;
const REFRESH_INTERVAL_MS = 7_000;

export function getEffectiveWorkerStatus(
  worker: WorkerHealthRecord
): WorkerHealthStatus {
  const lastHb = new Date(worker.last_heartbeat).getTime();
  if (Number.isNaN(lastHb) || Date.now() - lastHb > OFFLINE_THRESHOLD_MS) {
    return "offline";
  }
  return worker.status;
}

export function useWorkerHealth() {
  const [workers, setWorkers] = useState<WorkerHealthRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchWorkers = useCallback(async (isInitial = false) => {
    if (isInitial) {
      setLoading(true);
    }
    try {
      const { data, error: queryError } = await supabase
        .from("worker_health")
        .select("*")
        .order("last_heartbeat", { ascending: false });

      if (queryError) {
        throw queryError;
      }
      setWorkers((data as WorkerHealthRecord[]) ?? []);
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load worker status"
      );
    } finally {
      if (isInitial) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void fetchWorkers(true);
    const interval = setInterval(() => {
      void fetchWorkers(false);
    }, REFRESH_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [fetchWorkers]);

  return { workers, loading, error, refetch: () => fetchWorkers(false) };
}
