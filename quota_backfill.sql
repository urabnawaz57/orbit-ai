alter table public.users add column if not exists scans_used integer not null default 0;
alter table public.users add column if not exists scans_limit integer not null default 50;
update public.users set scans_limit = 50 where coalesce(plan,'free') = 'free';
