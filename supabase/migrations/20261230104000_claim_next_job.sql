-- Atomic job claiming function for distributed workers.
-- Uses FOR UPDATE SKIP LOCKED so multiple workers never claim the same pending job.

create or replace function public.claim_next_job(p_worker_id text)
returns setof public.jobs
language plpgsql
security definer
as $$
declare
  v_job public.jobs;
begin
  select *
  into v_job
  from public.jobs
  where status = 'pending'
  order by created_at asc
  for update skip locked
  limit 1;

  if not found then
    return;
  end if;

  update public.jobs
  set
    status = 'processing',
    worker_id = p_worker_id,
    started_at = now(),
    progress = 0
  where id = v_job.id
  returning * into v_job;

  return next v_job;
end;
$$;
