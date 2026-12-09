create table if not exists public.custom_rules (
  id uuid primary key,
  title text not null,
  descr text default '',
  doc_a text not null, field_a text not null,
  doc_b text not null, field_b text not null,
  match_type text not null default 'exact',
  tolerance numeric not null default 1.0,
  severity text not null default 'WARNING',
  enabled boolean not null default true,
  created_at timestamptz not null default now()
);
alter table public.custom_rules enable row level security;
drop policy if exists custom_rules_service on public.custom_rules;
create policy custom_rules_service on public.custom_rules for all to service_role using (true) with check (true);
drop policy if exists custom_rules_read on public.custom_rules;
create policy custom_rules_read on public.custom_rules for select to authenticated using (true);
