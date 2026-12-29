-- Run once in Supabase SQL Editor, or via Supabase CLI migrations.
-- Each workspace belongs to an authenticated Supabase user.
create table if not exists public.manning_workspaces (
  user_id uuid primary key references auth.users(id) on delete cascade,
  revision bigint not null default 0 check (revision >= 0),
  data jsonb not null default '{}'::jsonb check (jsonb_typeof(data) = 'object'),
  updated_at timestamptz not null default now()
);
alter table public.manning_workspaces enable row level security;
revoke all on public.manning_workspaces from anon;
grant select, insert, update on public.manning_workspaces to authenticated;
drop policy if exists "owner_select" on public.manning_workspaces;
drop policy if exists "owner_insert" on public.manning_workspaces;
drop policy if exists "owner_update" on public.manning_workspaces;
create policy "owner_select" on public.manning_workspaces for select to authenticated using ((select auth.uid()) = user_id);
create policy "owner_insert" on public.manning_workspaces for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "owner_update" on public.manning_workspaces for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
insert into storage.buckets(id,name,public,file_size_limit,allowed_mime_types)
values ('manning-documents','manning-documents',false, 20971520, array['application/pdf','application/vnd.openxmlformats-officedocument.wordprocessingml.document','text/plain','application/octet-stream'])
on conflict(id) do nothing;
drop policy if exists "manning_doc_read" on storage.objects;
drop policy if exists "manning_doc_insert" on storage.objects;
create policy "manning_doc_read" on storage.objects for select to authenticated
using (bucket_id='manning-documents' and (storage.foldername(name))[1] = (select auth.uid())::text);
create policy "manning_doc_insert" on storage.objects for insert to authenticated
with check (bucket_id='manning-documents' and (storage.foldername(name))[1] = (select auth.uid())::text);
