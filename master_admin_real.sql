create table if not exists public.support_threads (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  subject text not null default 'Support',
  status text not null default 'open',
  unread_admin integer not null default 0,
  unread_user integer not null default 0,
  last_message_at timestamptz not null default now(),
  created_at timestamptz not null default now()
);
create table if not exists public.support_messages (
  id uuid primary key default gen_random_uuid(),
  thread_id uuid not null references public.support_threads(id) on delete cascade,
  sender text not null,
  body text not null,
  created_at timestamptz not null default now()
);
create table if not exists public.payment_requests (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  plan_id text not null,
  plan_name text not null,
  amount_usd numeric not null default 0,
  method text not null,
  transaction_id text not null,
  screenshot text,
  status text not null default 'pending',
  admin_note text,
  created_at timestamptz not null default now(),
  reviewed_at timestamptz
);
alter table public.support_threads enable row level security;
alter table public.support_messages enable row level security;
alter table public.payment_requests enable row level security;
drop policy if exists st_service on public.support_threads;
create policy st_service on public.support_threads for all to service_role using (true) with check (true);
drop policy if exists st_own on public.support_threads;
create policy st_own on public.support_threads for select to authenticated using (auth.uid()=user_id);
drop policy if exists sm_service on public.support_messages;
create policy sm_service on public.support_messages for all to service_role using (true) with check (true);
drop policy if exists sm_own on public.support_messages;
create policy sm_own on public.support_messages for select to authenticated using (
  exists (select 1 from public.support_threads t where t.id=thread_id and t.user_id=auth.uid()));
drop policy if exists pr_service on public.payment_requests;
create policy pr_service on public.payment_requests for all to service_role using (true) with check (true);
drop policy if exists pr_own on public.payment_requests;
create policy pr_own on public.payment_requests for select to authenticated using (auth.uid()=user_id);
