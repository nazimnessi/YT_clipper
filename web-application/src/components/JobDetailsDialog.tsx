import { format } from 'date-fns';
import { ExternalLink } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from './ui/dialog';
import { JobStatusBadge } from './JobStatusBadge';
import type { Job } from '../types/job';

interface JobDetailsDialogProps {
  job: Job | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

function formatTimestamp(value: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return format(date, 'MMM d, yyyy · h:mm a');
}

export function JobDetailsDialog({
  job,
  open,
  onOpenChange,
}: JobDetailsDialogProps) {
  if (!job) return null;

  const title = job.video_title?.trim() || job.video_url || 'Untitled job';

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg overflow-hidden">
        <DialogHeader className="min-w-0">
          <div className="flex min-w-0 items-start justify-between gap-3 pr-6">
            <DialogTitle className="min-w-0 break-all text-left text-lg leading-snug">
              {title}
            </DialogTitle>
            <div className="shrink-0">
              <JobStatusBadge status={job.status} />
            </div>
          </div>
          <DialogDescription className="truncate text-left font-mono text-xs">
            Job ID: {job.id}
          </DialogDescription>
        </DialogHeader>

        <div className="min-w-0 space-y-4 text-sm">
          {job.video_url && (
            <div className="space-y-1">
              <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Video URL
              </p>
              <a
                href={job.video_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 break-all text-primary hover:underline"
              >
                {job.video_url}
                <ExternalLink className="h-3.5 w-3.5 shrink-0" />
              </a>
            </div>
          )}

          <div className="grid grid-cols-2 gap-3 rounded-lg border bg-muted/30 p-3">
            <div>
              <p className="text-xs text-muted-foreground">Created</p>
              <p className="mt-0.5 font-medium">
                {formatTimestamp(job.created_at)}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Completed</p>
              <p className="mt-0.5 font-medium">
                {formatTimestamp(job.completed_at)}
              </p>
            </div>
            {job.status === 'processing' && job.progress !== null && (
              <div className="col-span-2">
                <p className="text-xs text-muted-foreground">Progress</p>
                <p className="mt-0.5 font-medium">{job.progress}%</p>
              </div>
            )}
          </div>

          {job.error && (
            <div className="space-y-1.5">
              <p className="text-xs font-medium uppercase tracking-wider text-destructive">
                Error
              </p>
              <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive">
                {job.error}
              </div>
            </div>
          )}

          {job.result && (
            <div className="space-y-1.5">
              <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Result
              </p>
              <pre className="max-h-48 w-full overflow-auto whitespace-pre-wrap break-all rounded-lg border bg-muted/40 p-3 font-mono text-xs text-foreground">
                {JSON.stringify(job.result, null, 2)}
              </pre>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
