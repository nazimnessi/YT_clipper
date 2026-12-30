-- Ensure upload_to_youtube exists and allow authenticated users to insert their own jobs.

alter table public.jobs
  add column if not exists upload_to_youtube boolean not null default false;

grant insert on public.jobs to authenticated;

drop policy if exists "Users can create their own jobs" on public.jobs;
create policy "Users can create their own jobs"
  on public.jobs
  for insert
  to authenticated
  with check (auth.uid() = user_id);
