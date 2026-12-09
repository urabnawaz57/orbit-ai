alter table public.users add column if not exists avatar_url text;
do $$ begin
  if not exists (select 1 from pg_policies where schemaname='public' and tablename='users' and policyname='users_select_own') then
    create policy users_select_own on public.users for select to authenticated using (auth.uid() = id);
  end if;
  if not exists (select 1 from pg_policies where schemaname='public' and tablename='users' and policyname='users_insert_own') then
    create policy users_insert_own on public.users for insert to authenticated with check (auth.uid() = id);
  end if;
  if not exists (select 1 from pg_policies where schemaname='public' and tablename='users' and policyname='users_update_own') then
    create policy users_update_own on public.users for update to authenticated using (auth.uid() = id) with check (auth.uid() = id);
  end if;
end $$;
