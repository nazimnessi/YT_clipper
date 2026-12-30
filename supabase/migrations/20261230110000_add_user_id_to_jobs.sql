-- Add user_id to public.jobs and enforce user ownership via RLS.

alter table public.jobs
  add column if not exists user_id uuid references auth.users(id) on delete cascade;

create index if not exists idx_jobs_user_id on public.jobs(user_id);

alter table public.jobs enable row level security;

grant select on public.jobs to authenticated;

drop policy if exists "Users can view their own jobs" on public.jobs;
create policy "Users can view their own jobs"
  on public.jobs
  for select
  to authenticated
  using (auth.uid() = user_id);
