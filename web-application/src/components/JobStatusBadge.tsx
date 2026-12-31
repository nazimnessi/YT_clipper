import { Ban, CalendarClock, CheckCircle2, Clock, Loader2, XCircle } from 'lucide-react';
import { Badge } from './ui/badge';
import type { JobStatus } from '../types/job';

interface StatusConfig {
  label: string;
  className: string;
  icon: typeof Clock;
  spin?: boolean;
}

const STATUS_CONFIG: Record<JobStatus, StatusConfig> = {
  scheduled: {
    label: 'Scheduled',
    className:
      'border-violet-500/30 bg-violet-500/10 text-violet-400 hover:bg-violet-500/15',
    icon: CalendarClock,
  },
  pending: {
    label: 'Pending',
    className:
      'border-amber-500/30 bg-amber-500/10 text-amber-400 hover:bg-amber-500/15',
    icon: Clock,
  },
  processing: {
    label: 'Processing',
    className:
      'border-blue-500/30 bg-blue-500/10 text-blue-400 hover:bg-blue-500/15',
    icon: Loader2,
    spin: true,
  },
  completed: {
    label: 'Completed',
    className:
      'border-emerald-500/30 bg-emerald-500/10 text-emerald-400 hover:bg-emerald-500/15',
    icon: CheckCircle2,
  },
  failed: {
    label: 'Failed',
    className:
      'border-destructive/40 bg-destructive/10 text-destructive hover:bg-destructive/15',
    icon: XCircle,
  },
  cancelled: {
    label: 'Cancelled',
    className:
      'border-muted-foreground/30 bg-muted/50 text-muted-foreground hover:bg-muted/70',
    icon: Ban,
  },
};

export function JobStatusBadge({ status }: { status: JobStatus }) {
  const config = STATUS_CONFIG[status] ?? STATUS_CONFIG.pending;
  const Icon = config.icon;

  return (
    <Badge variant="outline" className={`gap-1.5 font-medium ${config.className}`}>
      <Icon className={`h-3.5 w-3.5 ${config.spin ? 'animate-spin' : ''}`} />
      {config.label}
    </Badge>
  );
}
