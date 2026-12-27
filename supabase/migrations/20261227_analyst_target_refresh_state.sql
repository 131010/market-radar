-- Durable, target-price-only progress tracking. Does not alter existing analyst snapshots.
create table if not exists public.analyst_target_refresh_state (
  symbol text primary key references public.stocks(symbol) on update cascade,
  status text not null default 'pending'
    check (status in ('pending', 'covered', 'no_target', 'error')),
  attempts integer not null default 0,
  last_attempt_at timestamptz,
  last_error text,
  updated_at timestamptz not null default now()
);
create index if not exists analyst_target_refresh_state_status_idx
  on public.analyst_target_refresh_state(status, updated_at);
alter table public.analyst_target_refresh_state enable row level security;
