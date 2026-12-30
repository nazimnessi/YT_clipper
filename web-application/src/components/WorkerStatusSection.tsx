import { formatDistanceToNow } from "date-fns";
import { Activity, Cpu, ServerCrash } from "lucide-react";
import {
  getEffectiveWorkerStatus,
  useWorkerHealth,
  type WorkerHealthStatus,
} from "../hooks/useWorkerHealth";
import type { Job } from "../types/job";
import { Skeleton } from "./ui/skeleton";

interface WorkerStatusSectionProps {
  jobs: Job[];
  onSelectJob: (job: Job) => void;
}

const STATUS_STYLES: Record<
  WorkerHealthStatus,
  { label: string; dotClass: string; badgeClass: string }
> = {
  online: {
    label: "Online",
    dotClass: "bg-emerald-500",
    badgeClass:
      "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
  },
  processing: {
    label: "Processing",
    dotClass: "bg-amber-500 animate-pulse",
    badgeClass:
      "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400",
  },
  offline: {
    label: "Offline",
    dotClass: "bg-zinc-400",
    badgeClass:
      "border-zinc-500/30 bg-zinc-500/10 text-zinc-600 dark:text-zinc-400",
  },
};

function formatHeartbeat(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Unknown";
  return formatDistanceToNow(date, { addSuffix: true });
}

export function WorkerStatusSection({
  jobs,
  onSelectJob,
}: WorkerStatusSectionProps) {
  const { workers, loading, error } = useWorkerHealth();

  return (
    <div className="rounded-xl border bg-card p-4">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-muted-foreground" />
          <h2 className="text-sm font-semibold tracking-tight">
            Worker Status
          </h2>
        </div>
        <span className="text-xs text-muted-foreground">
          Auto-refreshes every 7s
        </span>
      </div>

      {loading ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Skeleton className="h-20 w-full rounded-lg" />
        </div>
      ) : error ? (
        <div className="flex items-center gap-2 text-sm text-destructive">
          <ServerCrash className="h-4 w-4" />
          <span>{error}</span>
        </div>
      ) : workers.length === 0 ? (
        <div className="flex items-center gap-2 rounded-lg border border-dashed px-4 py-3 text-sm text-muted-foreground">
          <Activity className="h-4 w-4" />
          <span>No workers registered yet.</span>
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {workers.map((worker) => {
            const effectiveStatus = getEffectiveWorkerStatus(worker);
            const style = STATUS_STYLES[effectiveStatus];
            const matchedJob = worker.current_job_id
              ? jobs.find((j) => j.id === worker.current_job_id)
              : undefined;

            return (
              <div
                key={worker.id}
                className="flex flex-col justify-between gap-2 rounded-lg border bg-background/60 p-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-sm font-medium text-foreground">
                    {worker.worker_name}
                  </span>
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium ${style.badgeClass}`}
                  >
                    <span className={`h-1.5 w-1.5 rounded-full ${style.dotClass}`} />
                    {style.label}
                  </span>
                </div>

                <div className="flex flex-col gap-1 text-xs text-muted-foreground">
                  <div className="flex items-center justify-between">
                    <span>Last heartbeat</span>
                    <span className="font-medium text-foreground/80">
                      {formatHeartbeat(worker.last_heartbeat)}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span>Current job</span>
                    {worker.current_job_id ? (
                      matchedJob ? (
                        <button
                          type="button"
                          onClick={() => onSelectJob(matchedJob)}
                          className="max-w-[160px] truncate font-medium text-primary hover:underline"
                          title={matchedJob.video_url ?? undefined}
                        >
                          {matchedJob.id.slice(0, 8)}...
                        </button>
                      ) : (
                        <span className="font-mono text-foreground/80">
                          {worker.current_job_id.slice(0, 8)}...
                        </span>
                      )
                    ) : (
                      <span>—</span>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
