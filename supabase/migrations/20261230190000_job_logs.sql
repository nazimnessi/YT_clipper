-- Job Logs table, constraints, indexes, RLS, and role grants

create table if not exists public.job_logs (
    id uuid primary key default gen_random_uuid(),
    job_id uuid not null references public.jobs(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    level text not null check (level in ('INFO', 'WARNING', 'ERROR')),
    message text not null,
    created_at timestamptz not null default now()
);

create index if not exists idx_job_logs_job_id on public.job_logs (job_id);
create index if not exists idx_job_logs_user_id on public.job_logs (user_id);
create index if not exists idx_job_logs_created_at on public.job_logs (created_at);

-- Ensure each log's user_id matches the owner of its associated job
create or replace function public.enforce_job_log_user_matches_job()
returns trigger
language plpgsql
security definer
as $$
declare
    job_owner uuid;
begin
    select user_id into job_owner
    from public.jobs
    where id = new.job_id;

    if job_owner is null then
        raise exception 'Associated job % not found or has no owner', new.job_id;
    end if;

    if new.user_id is distinct from job_owner then
        raise exception 'job_logs.user_id (%) must match jobs.user_id (%)', new.user_id, job_owner;
    end if;

    return new;
end;
$$;

drop trigger if exists trg_job_logs_user_matches_job on public.job_logs;
create trigger trg_job_logs_user_matches_job
    before insert or update on public.job_logs
    for each row
    execute function public.enforce_job_log_user_matches_job();

alter table public.job_logs enable row level security;

drop policy if exists "Users can view their own job logs" on public.job_logs;
create policy "Users can view their own job logs"
    on public.job_logs
    for select
    to authenticated
    using (
        user_id = auth.uid()
        and exists (
            select 1
            from public.jobs j
            where j.id = job_logs.job_id
              and j.user_id = auth.uid()
        )
    );

-- Restrict table privileges: authenticated users can only SELECT; service_role manages writes
revoke all on public.job_logs from public, anon, authenticated;
grant select on public.job_logs to authenticated;
grant all on public.job_logs to service_role;
