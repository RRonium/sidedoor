-- SideDoor accounts: one table holding what a signed-in student saved or marked on the calendar.
-- Applied to the Supabase project as the migration `create_items`. Run it once in a new project
-- (SQL editor, or `supabase db query`). Emails and passwords live in Supabase Auth, not here.

create table public.items (
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  id text not null,                                   -- "saved:<event id>" or "mark:<mark id>"
  kind text not null check (kind in ('saved', 'mark')),
  data jsonb not null check (pg_column_size(data) < 16384),
  updated_at timestamptz not null default now(),      -- set by the browser; the newest copy wins
  deleted boolean not null default false,             -- kept, so other devices learn of the removal
  primary key (user_id, id)
);

-- A student reads and writes their own rows only. Signed-out visitors have no access at all.
alter table public.items enable row level security;
revoke all on public.items from anon, authenticated;
grant select, insert, update, delete on public.items to authenticated;

create policy "own rows" on public.items for all to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);
