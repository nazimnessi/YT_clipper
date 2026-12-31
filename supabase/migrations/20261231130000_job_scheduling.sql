-- Job Scheduling & Recurring Scheduling
-- Uses existing public.jobs table:
--   - Adds scheduled_at (TIMESTAMPTZ, nullable)
--   - Adds 'scheduled' (and 'cancelled') to job status options
--   - Stores minimal recurrence config inside job_config JSONB (no separate schedules table, no next_run_at column)
--   - Configures Supabase pg_cron to activate due jobs every minute

-- 1. Schema changes on public.jobs
alter table public.jobs
  add column if not exists scheduled_at timestamptz;

-- Ensure status check constraint includes 'scheduled' and 'cancelled' if a check constraint exists.
do $$
declare
  v_constraint_name text;
begin
  for v_constraint_name in
    select con.conname
    from pg_constraint con
    join pg_class rel on rel.oid = con.conrelid
    join pg_namespace nsp on nsp.oid = rel.relnamespace
    where nsp.nspname = 'public'
      and rel.relname = 'jobs'
      and con.contype = 'c'
      and pg_get_constraintdef(con.oid) ilike '%status%'
  loop
    execute format('alter table public.jobs drop constraint if exists %I', v_constraint_name);
  end loop;
end;
$$;

alter table public.jobs
  add constraint jobs_status_check
  check (status in ('scheduled', 'pending', 'processing', 'completed', 'failed', 'cancelled'));

-- Indexes for due-job polling, recurrence lookups, and duplicate prevention.
create index if not exists idx_jobs_due_scheduled
  on public.jobs (scheduled_at asc)
  where status = 'scheduled' and scheduled_at is not null;

create index if not exists idx_jobs_recurrence_id
  on public.jobs ((job_config->'recurrence'->>'id'))
  where job_config->'recurrence'->>'id' is not null;

create unique index if not exists idx_jobs_unique_recurrence_scheduled_at
  on public.jobs ((job_config->'recurrence'->>'id'), scheduled_at)
  where job_config->'recurrence'->>'id' is not null
    and scheduled_at is not null;

-- 2. Calculate next occurrence from recurrence config and previous scheduled_at.
--    When p_min_after is provided (e.g., on resume), advances until strictly > p_min_after.
create or replace function public.calculate_next_occurrence(
  p_from timestamptz,
  p_recurrence jsonb,
  p_min_after timestamptz default null
)
returns timestamptz
language plpgsql
immutable
as $$
declare
  v_freq text := lower(coalesce(p_recurrence->>'frequency', 'daily'));
  v_interval int := greatest(1, coalesce((p_recurrence->>'interval')::int, 1));
  v_tz text := coalesce(nullif(p_recurrence->>'timezone', ''), 'UTC');
  v_local timestamp;
  v_next_local timestamp;
  v_candidate timestamptz;
  v_weekdays int[] := array[]::int[];
  v_iso_dow int;
  v_days_ahead int;
  v_safety int := 0;
begin
  if v_freq = 'weekdays' then
    select coalesce(array_agg(distinct (val)::int order by (val)::int), array[]::int[])
      into v_weekdays
    from jsonb_array_elements_text(coalesce(p_recurrence->'weekdays', '[]'::jsonb)) as t(val)
    where (val)::int between 1 and 7;

    if array_length(v_weekdays, 1) is null then
      -- Fallback to Monday-Friday if empty
      v_weekdays := array[1, 2, 3, 4, 5];
    end if;
  end if;

  v_candidate := p_from;

  loop
    v_safety := v_safety + 1;
    if v_safety > 2000 then
      raise exception 'Could not calculate next occurrence for recurrence %', p_recurrence;
    end if;

    v_local := v_candidate at time zone v_tz;

    case v_freq
      when 'hourly' then
        v_next_local := v_local + make_interval(hours => v_interval);
      when 'daily' then
        v_next_local := v_local + make_interval(days => v_interval);
      when 'weekly' then
        v_next_local := v_local + make_interval(weeks => v_interval);
      when 'monthly' then
        v_next_local := v_local + make_interval(months => v_interval);
      when 'weekdays' then
        v_iso_dow := extract(isodow from v_local)::int;
        v_days_ahead := null;

        -- Find the next matching ISO weekday strictly after current day.
        select min(d - v_iso_dow)
          into v_days_ahead
        from unnest(v_weekdays) as d
        where d > v_iso_dow;

        if v_days_ahead is null then
          -- Wrap to the first weekday of next week.
          v_days_ahead := (7 - v_iso_dow) + v_weekdays[1];
        end if;

        v_next_local := v_local + make_interval(days => v_days_ahead);
      else
        raise exception 'Unsupported recurrence frequency: %', v_freq;
    end case;

    v_candidate := v_next_local at time zone v_tz;

    exit when p_min_after is null or v_candidate > p_min_after;
  end loop;

  return v_candidate;
end;
$$;

-- 3. Cron execution function: atomically transition due scheduled jobs to pending
--    and enqueue the next occurrence for active recurring Niche jobs.
create or replace function public.process_scheduled_jobs()
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  v_job public.jobs;
  v_recurrence jsonb;
  v_recurrence_id text;
  v_recurrence_state text;
  v_next_at timestamptz;
  v_activated_count integer := 0;
begin
  for v_job in
    select *
    from public.jobs
    where status = 'scheduled'
      and scheduled_at is not null
      and scheduled_at <= now()
    order by scheduled_at asc
    for update skip locked
  loop
    v_recurrence := v_job.job_config->'recurrence';
    v_recurrence_id := nullif(v_recurrence->>'id', '');
    v_recurrence_state := lower(coalesce(v_recurrence->>'state', 'enabled'));

    -- Do not activate or advance paused/cancelled recurring schedules.
    if v_recurrence_id is not null and v_recurrence_state in ('paused', 'cancelled') then
      continue;
    end if;

    -- Transition due job to pending.
    update public.jobs
    set status = 'pending'
    where id = v_job.id
      and status = 'scheduled';

    if not found then
      continue;
    end if;

    v_activated_count := v_activated_count + 1;

    -- For active recurring Niche jobs, schedule the next occurrence.
    if v_recurrence_id is not null
       and v_recurrence_state = 'enabled'
       and lower(coalesce(v_job.job_config->>'source_type', '')) = 'niche' then
      v_next_at := public.calculate_next_occurrence(v_job.scheduled_at, v_recurrence, now());

      insert into public.jobs (
        user_id,
        video_url,
        video_title,
        status,
        upload_to_youtube,
        job_config,
        scheduled_at
      )
      values (
        v_job.user_id,
        v_job.video_url,
        v_job.video_title,
        'scheduled',
        v_job.upload_to_youtube,
        v_job.job_config,
        v_next_at
      )
      on conflict do nothing;
    end if;
  end loop;

  return v_activated_count;
end;
$$;

-- Restrict direct execution of the Cron processor to privileged roles.
revoke all on function public.process_scheduled_jobs() from public;
revoke all on function public.process_scheduled_jobs() from anon;
revoke all on function public.process_scheduled_jobs() from authenticated;

-- 4. User-facing RPCs (strictly scoped to auth.uid())

create or replace function public.pause_recurring_schedule(p_recurrence_id text)
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  v_updated integer;
begin
  if auth.uid() is null then
    raise exception 'Authentication required';
  end if;

  update public.jobs
  set job_config = jsonb_set(job_config, '{recurrence,state}', '"paused"'::jsonb, false)
  where user_id = auth.uid()
    and status = 'scheduled'
    and job_config->'recurrence'->>'id' = p_recurrence_id;

  get diagnostics v_updated = row_count;
  return v_updated;
end;
$$;

create or replace function public.resume_recurring_schedule(p_recurrence_id text)
returns timestamptz
language plpgsql
security definer
set search_path = public
as $$
declare
  v_job public.jobs;
  v_next_at timestamptz;
begin
  if auth.uid() is null then
    raise exception 'Authentication required';
  end if;

  select *
    into v_job
  from public.jobs
  where user_id = auth.uid()
    and status = 'scheduled'
    and job_config->'recurrence'->>'id' = p_recurrence_id
  order by scheduled_at desc
  limit 1
  for update;

  if not found then
    raise exception 'Scheduled recurring job not found';
  end if;

  -- Skip missed runs: advance from previous scheduled_at until strictly after now().
  v_next_at := public.calculate_next_occurrence(
    coalesce(v_job.scheduled_at, now()),
    v_job.job_config->'recurrence',
    now()
  );

  update public.jobs
  set
    scheduled_at = v_next_at,
    job_config = jsonb_set(job_config, '{recurrence,state}', '"enabled"'::jsonb, false)
  where id = v_job.id
    and user_id = auth.uid();

  return v_next_at;
end;
$$;

create or replace function public.cancel_recurring_schedule(p_recurrence_id text)
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  v_updated integer;
begin
  if auth.uid() is null then
    raise exception 'Authentication required';
  end if;

  -- Permanently stop future scheduled occurrences while preserving history and running jobs.
  update public.jobs
  set
    status = case when status = 'scheduled' then 'cancelled' else status end,
    job_config = jsonb_set(job_config, '{recurrence,state}', '"cancelled"'::jsonb, false)
  where user_id = auth.uid()
    and status = 'scheduled'
    and job_config->'recurrence'->>'id' = p_recurrence_id;

  get diagnostics v_updated = row_count;
  return v_updated;
end;
$$;

create or replace function public.cancel_scheduled_job(p_job_id uuid)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
  if auth.uid() is null then
    raise exception 'Authentication required';
  end if;

  update public.jobs
  set
    status = 'cancelled',
    error = 'Cancelled by user'
  where id = p_job_id
    and user_id = auth.uid()
    and status = 'scheduled';

  return found;
end;
$$;

create or replace function public.reschedule_job(p_job_id uuid, p_scheduled_at timestamptz)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
  if auth.uid() is null then
    raise exception 'Authentication required';
  end if;

  if p_scheduled_at is null or p_scheduled_at <= now() then
    raise exception 'Scheduled time must be in the future';
  end if;

  update public.jobs
  set scheduled_at = p_scheduled_at
  where id = p_job_id
    and user_id = auth.uid()
    and status = 'scheduled';

  return found;
end;
$$;

grant execute on function public.pause_recurring_schedule(text) to authenticated;
grant execute on function public.resume_recurring_schedule(text) to authenticated;
grant execute on function public.cancel_recurring_schedule(text) to authenticated;
grant execute on function public.cancel_scheduled_job(uuid) to authenticated;
grant execute on function public.reschedule_job(uuid, timestamptz) to authenticated;

-- 5. Supabase Cron: run process_scheduled_jobs() every minute.
create extension if not exists pg_cron with schema extensions;

do $$
declare
  v_job_id bigint;
begin
  select jobid
    into v_job_id
  from cron.job
  where jobname = 'process-scheduled-jobs'
  limit 1;

  if v_job_id is not null then
    perform cron.unschedule(v_job_id);
  end if;

  perform cron.schedule(
    'process-scheduled-jobs',
    '* * * * *',
    'select public.process_scheduled_jobs();'
  );
end;
$$;
