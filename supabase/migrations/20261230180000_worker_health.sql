-- Worker Health Monitoring table, constraints, indexes, RLS, and role grants

create table if not exists public.worker_health (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    worker_id text not null,
    worker_name text not null,
    status text not null default 'online' check (status in ('online', 'processing', 'offline')),
    current_job_id uuid null references public.jobs(id) on delete set null,
    last_heartbeat timestamptz not null default now(),
    started_at timestamptz not null default now(),
    constraint worker_health_user_worker_unique unique (user_id, worker_id)
);

create index if not exists idx_worker_health_user_id on public.worker_health (user_id);
create index if not exists idx_worker_health_last_heartbeat on public.worker_health (last_heartbeat desc);
create index if not exists idx_worker_health_current_job_id on public.worker_health (current_job_id) where current_job_id is not null;

alter table public.worker_health enable row level security;

drop policy if exists "Users can view their own workers" on public.worker_health;
create policy "Users can view their own workers"
    on public.worker_health
    for select
    to authenticated
    using (user_id = auth.uid());

-- Restrict table privileges: authenticated users can only SELECT; service_role manages writes
revoke all on public.worker_health from public, anon, authenticated;
grant select on public.worker_health to authenticated;
grant all on public.worker_health to service_role;
