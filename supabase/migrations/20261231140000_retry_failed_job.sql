-- Allow authenticated users to retry their own failed jobs via a SECURITY DEFINER RPC
-- (direct UPDATE on public.jobs is not granted to the authenticated role).

create or replace function public.retry_failed_job(p_job_id uuid)
returns public.jobs
language plpgsql
security definer
set search_path = public
as $$
declare
  v_job public.jobs;
begin
  update public.jobs
  set status = 'pending',
      error = null
  where id = p_job_id
    and user_id = auth.uid()
    and status = 'failed'
  returning * into v_job;

  if not found then
    raise exception 'Job not found, not owned by you, or not in failed status'
      using errcode = 'P0002';
  end if;

  return v_job;
end;
$$;

revoke all on function public.retry_failed_job(uuid) from public;
grant execute on function public.retry_failed_job(uuid) to authenticated;
