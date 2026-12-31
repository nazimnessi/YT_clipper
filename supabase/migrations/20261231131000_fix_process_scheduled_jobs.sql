-- Fix process_scheduled_jobs(): remove non-existent video_title column from insert.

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
        status,
        upload_to_youtube,
        job_config,
        scheduled_at
      )
      values (
        v_job.user_id,
        v_job.video_url,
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

revoke all on function public.process_scheduled_jobs() from public;
revoke all on function public.process_scheduled_jobs() from anon;
revoke all on function public.process_scheduled_jobs() from authenticated;
