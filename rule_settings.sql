drop table if exists public.rule_settings;
create table public.rule_settings (
  user_id uuid not null,
  rule_id text not null,
  enabled boolean not null default true,
  updated_at timestamptz not null default now(),
  primary key (user_id, rule_id)
);
alter table public.rule_settings enable row level security;
create policy rs_own_select on public.rule_settings for select to authenticated using (auth.uid() = user_id);
create policy rs_own_insert on public.rule_settings for insert to authenticated with check (auth.uid() = user_id);
create policy rs_own_update on public.rule_settings for update to authenticated using (auth.uid() = user_id);
create policy rs_service on public.rule_settings for all to service_role using (true) with check (true);
