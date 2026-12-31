import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { format } from "date-fns";
import {
  AlertCircle,
  Ban,
  CalendarClock,
  Eye,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Repeat,
  RotateCcw,
  Upload,
  Video,
} from "lucide-react";
import { supabase } from "../lib/supabase";
import { useJobs } from "../hooks/useJobs";
import { JobStatusBadge } from "../components/JobStatusBadge";
import { WorkerStatusSection } from "../components/WorkerStatusSection";
import { Button } from "../components/ui/button";
import { DateTimePicker } from "../components/DateTimePicker";
import { Skeleton } from "../components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "../components/ui/table";
import type { RecurrenceConfig } from "../types/engineSettings";
import type { Job } from "../types/job";

const WEEKDAY_SHORT: Record<number, string> = {
  1: "Mon",
  2: "Tue",
  3: "Wed",
  4: "Thu",
  5: "Fri",
  6: "Sat",
  7: "Sun",
};

function formatRecurrence(recurrence: RecurrenceConfig): string {
  const interval = Math.max(1, recurrence.interval || 1);
  let base: string;
  switch (recurrence.frequency) {
    case "hourly":
      base = interval === 1 ? "Hourly" : `Every ${interval}h`;
      break;
    case "daily":
      base = interval === 1 ? "Daily" : `Every ${interval}d`;
      break;
    case "weekly":
      base = interval === 1 ? "Weekly" : `Every ${interval}w`;
      break;
    case "monthly":
      base = interval === 1 ? "Monthly" : `Every ${interval}mo`;
      break;
    case "weekdays": {
      const days = (recurrence.weekdays ?? [])
        .map((d) => WEEKDAY_SHORT[d])
        .filter(Boolean)
        .join(", ");
      base = days ? days : "Weekdays";
      break;
    }
    default:
      base = recurrence.frequency;
  }
  return base;
}

function toDatetimeLocalValue(iso: string | null): string {
  const d = iso ? new Date(iso) : new Date(Date.now() + 60 * 60 * 1000);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return format(date, "MMM d, yyyy · h:mm a");
}

export function JobsPage() {
  const navigate = useNavigate();
  const { jobs, loading, isRefreshing, error, refetch } = useJobs();
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyJobId, setBusyJobId] = useState<string | null>(null);
  const [rescheduleJobId, setRescheduleJobId] = useState<string | null>(null);
  const [rescheduleValue, setRescheduleValue] = useState<string>("");

  const runAction = async (jobId: string, fn: () => Promise<void>) => {
    setActionError(null);
    setBusyJobId(jobId);
    try {
      await fn();
      await refetch();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Action failed.");
    } finally {
      setBusyJobId(null);
    }
  };

  const handlePause = (job: Job) => {
    const recId = job.job_config?.recurrence?.id;
    if (!recId) return;
    void runAction(job.id, async () => {
      const { error: rpcErr } = await supabase.rpc("pause_recurring_schedule", {
        p_recurrence_id: recId,
      });
      if (rpcErr) throw rpcErr;
    });
  };

  const handleResume = (job: Job) => {
    const recId = job.job_config?.recurrence?.id;
    if (!recId) return;
    void runAction(job.id, async () => {
      const { error: rpcErr } = await supabase.rpc("resume_recurring_schedule", {
        p_recurrence_id: recId,
      });
      if (rpcErr) throw rpcErr;
    });
  };

  const handleCancel = (job: Job) => {
    const recId = job.job_config?.recurrence?.id;
    void runAction(job.id, async () => {
      if (recId) {
        const { error: rpcErr } = await supabase.rpc("cancel_recurring_schedule", {
          p_recurrence_id: recId,
        });
        if (rpcErr) throw rpcErr;
      } else {
        const { error: rpcErr } = await supabase.rpc("cancel_scheduled_job", {
          p_job_id: job.id,
        });
        if (rpcErr) throw rpcErr;
      }
    });
  };

  const handleRetry = (job: Job) => {
    void runAction(job.id, async () => {
      const { error: rpcErr } = await supabase.rpc("retry_failed_job", {
        p_job_id: job.id,
      });
      if (rpcErr) throw rpcErr;
    });
  };

  const canUploadJob = (job: Job): boolean => {
    const clips = Array.isArray(job.result?.clips) ? job.result.clips : [];
    if (job.status !== "completed" || clips.length === 0) return false;
    const hasUnuploadedClip = clips.some((c) => {
      const clip = c as { url?: string | null };
      return !clip.url;
    });
    return !job.job_config?.upload_to_youtube || hasUnuploadedClip;
  };

  const handleUpload = (job: Job) => {
    void runAction(job.id, async () => {
      const nextConfig = {
        ...(job.job_config ?? {}),
        upload_to_youtube: true,
      };
      const { error: updateErr } = await supabase
        .from("jobs")
        .update({
          status: "pending",
          error: null,
          completed_at: null,
          job_config: nextConfig,
        })
        .eq("id", job.id)
        .eq("status", "completed");
      if (updateErr) throw updateErr;
    });
  };

  const handleRescheduleSave = (job: Job) => {
    if (!rescheduleValue) return;
    const dt = new Date(rescheduleValue);
    if (Number.isNaN(dt.getTime()) || dt.getTime() <= Date.now()) {
      setActionError("Scheduled time must be in the future.");
      return;
    }
    void runAction(job.id, async () => {
      const { error: rpcErr } = await supabase.rpc("reschedule_job", {
        p_job_id: job.id,
        p_scheduled_at: dt.toISOString(),
      });
      if (rpcErr) throw rpcErr;
      setRescheduleJobId(null);
      setRescheduleValue("");
    });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Jobs</h1>
          <p className="text-sm text-muted-foreground">
            Monitor your video-processing jobs and view their results.
          </p>
        </div>

        <div className="flex items-center gap-2 self-start sm:self-auto">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void refetch()}
            disabled={loading || isRefreshing}
          >
            <RefreshCw
              className={`mr-2 h-4 w-4 ${isRefreshing ? "animate-spin" : ""}`}
            />
            Refresh
          </Button>
          <Button size="sm" asChild>
            <Link to="/jobs/new">
              <Plus className="mr-2 h-4 w-4" />
              New Job
            </Link>
          </Button>
        </div>
      </div>

      <WorkerStatusSection jobs={jobs} onSelectJob={(job) => navigate(`/jobs/${job.id}`)} />

      {actionError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {actionError}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border bg-card">
          <div className="space-y-3 p-4">
            {Array.from({ length: 4 }).map((_, index) => (
              <Skeleton key={index} className="h-12 w-full rounded-lg" />
            ))}
          </div>
        </div>
      ) : error ? (
        <div className="flex min-h-64 flex-col items-center justify-center gap-3 rounded-xl border border-destructive/30 bg-card px-6 text-center">
          <AlertCircle className="h-8 w-8 text-destructive" />
          <div className="space-y-1">
            <p className="font-medium text-foreground">Failed to load jobs</p>
            <p className="max-w-md text-sm text-muted-foreground">{error}</p>
          </div>
          <Button variant="outline" size="sm" onClick={() => void refetch()}>
            Try again
          </Button>
        </div>
      ) : jobs.length === 0 ? (
        <div className="flex min-h-72 flex-col items-center justify-center gap-3 rounded-xl border border-dashed bg-card/40 px-6 text-center">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 ring-1 ring-primary/20">
            <Video className="h-5 w-5 text-primary" />
          </div>
          <div className="space-y-1">
            <p className="font-medium text-foreground">No jobs yet</p>
            <p className="max-w-sm text-sm leading-relaxed text-muted-foreground">
              Your submitted video-processing jobs will appear here once
              created.
            </p>
          </div>
        </div>
      ) : (
        <div className="rounded-xl border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Video</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Scheduled</TableHead>
                <TableHead>Created</TableHead>
                <TableHead>Completed</TableHead>
                <TableHead className="text-right">Action</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {jobs.map((job) => {
                const recurrence = job.job_config?.recurrence;
                const displayTitle =
                  job.video_title?.trim() ||
                  job.video_url ||
                  (job.job_config?.niche ? `Niche: ${job.job_config.niche}` : "Untitled job");
                const isBusy = busyJobId === job.id;
                const isScheduled = job.status === "scheduled";

                return (
                  <TableRow key={job.id}>
                    <TableCell className="max-w-xs font-medium">
                      <div className="truncate" title={displayTitle}>
                        {displayTitle}
                      </div>
                      {job.video_title && job.video_url && (
                        <div
                          className="truncate text-xs text-muted-foreground"
                          title={job.video_url}
                        >
                          {job.video_url}
                        </div>
                      )}
                      {recurrence && (
                        <div className="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground">
                          <Repeat className="h-3 w-3 text-violet-400" />
                          <span>{formatRecurrence(recurrence)}</span>
                          <span>·</span>
                          <span className="capitalize">{recurrence.state}</span>
                        </div>
                      )}
                    </TableCell>
                    <TableCell>
                      <JobStatusBadge status={job.status} />
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-sm text-muted-foreground">
                      {rescheduleJobId === job.id ? (
                        <div className="flex items-center gap-1.5">
                          <DateTimePicker
                            value={rescheduleValue}
                            onChange={setRescheduleValue}
                            className="h-8 w-52 text-xs"
                          />
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-8 px-2 text-xs"
                            disabled={isBusy}
                            onClick={() => handleRescheduleSave(job)}
                          >
                            Save
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-8 px-2 text-xs"
                            onClick={() => setRescheduleJobId(null)}
                          >
                            Cancel
                          </Button>
                        </div>
                      ) : (
                        formatDate(job.scheduled_at)
                      )}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-sm text-muted-foreground">
                      {formatDate(job.created_at)}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-sm text-muted-foreground">
                      {formatDate(job.completed_at)}
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="flex items-center justify-end gap-1">
                        {isScheduled && recurrence?.state === "enabled" && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => handlePause(job)}
                            title="Pause recurring schedule"
                          >
                            <Pause className="h-4 w-4" />
                          </Button>
                        )}
                        {isScheduled && recurrence?.state === "paused" && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => handleResume(job)}
                            title="Resume recurring schedule"
                          >
                            <Play className="h-4 w-4" />
                          </Button>
                        )}
                        {isScheduled && !recurrence && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => {
                              setRescheduleJobId(job.id);
                              setRescheduleValue(toDatetimeLocalValue(job.scheduled_at));
                            }}
                            title="Reschedule job"
                          >
                            <CalendarClock className="h-4 w-4" />
                          </Button>
                        )}
                        {isScheduled && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => handleCancel(job)}
                            title={recurrence ? "Cancel recurring schedule" : "Cancel scheduled job"}
                          >
                            <Ban className="h-4 w-4 text-destructive" />
                          </Button>
                        )}
                        {job.status === "failed" && (
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => handleRetry(job)}
                            title="Retry failed job"
                          >
                            <RotateCcw className="mr-1.5 h-4 w-4" />
                            Retry
                          </Button>
                        )}
                        {canUploadJob(job) && (
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => handleUpload(job)}
                            title="Upload generated clips to YouTube"
                          >
                            <Upload className="mr-1.5 h-4 w-4" />
                            Upload
                          </Button>
                        )}
                        <Button variant="ghost" size="sm" asChild>
                          <Link to={`/jobs/${job.id}`}>
                            <Eye className="mr-1.5 h-4 w-4" />
                            View
                          </Link>
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
