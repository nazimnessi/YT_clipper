-- Phase 3: Engine Configuration & Job Inputs
-- Creates engine_settings table with RLS and adds job_config + nullable video_url to jobs.

create table if not exists public.engine_settings (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null unique references auth.users(id) on delete cascade,
  settings jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.engine_settings enable row level security;

drop policy if exists "Users can view their own engine settings" on public.engine_settings;
create policy "Users can view their own engine settings"
  on public.engine_settings
  for select
  using (auth.uid() = user_id);

drop policy if exists "Users can insert their own engine settings" on public.engine_settings;
create policy "Users can insert their own engine settings"
  on public.engine_settings
  for insert
  with check (auth.uid() = user_id);

drop policy if exists "Users can update their own engine settings" on public.engine_settings;
create policy "Users can update their own engine settings"
  on public.engine_settings
  for update
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

drop policy if exists "Users can delete their own engine settings" on public.engine_settings;
create policy "Users can delete their own engine settings"
  on public.engine_settings
  for delete
  using (auth.uid() = user_id);

-- Auto-update updated_at on engine_settings
create or replace function public.set_engine_settings_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists trg_engine_settings_updated_at on public.engine_settings;
create trigger trg_engine_settings_updated_at
  before update on public.engine_settings
  for each row
  execute function public.set_engine_settings_updated_at();

-- Add job_config snapshot column to jobs and allow nullable video_url for niche discovery jobs
alter table public.jobs
  add column if not exists job_config jsonb;

alter table public.jobs
  alter column video_url drop not null;

create index if not exists idx_jobs_user_id_created_at
  on public.jobs (user_id, created_at desc);
