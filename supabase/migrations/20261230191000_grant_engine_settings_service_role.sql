-- Grant service_role access to engine_settings so the Python worker can read user settings
grant all on public.engine_settings to service_role;
