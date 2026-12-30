-- Extend job_logs with structured pipeline event columns

alter table public.job_logs
    add column if not exists event_type text not null default 'log'
        check (event_type in ('log', 'step_started', 'step_completed', 'step_failed', 'step_skipped', 'progress')),
    add column if not exists step text null,
    add column if not exists progress integer null check (progress is null or (progress >= 0 and progress <= 100)),
    add column if not exists metadata jsonb null;

create index if not exists idx_job_logs_job_id_created_at on public.job_logs (job_id, created_at);
create index if not exists idx_job_logs_event_type on public.job_logs (event_type);
