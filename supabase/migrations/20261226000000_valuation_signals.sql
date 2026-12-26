create table if not exists public.valuation_signals (
  signal_date date not null,
  symbol text not null,
  price numeric not null,
  median_value numeric,
  quality int,
  valuation int,
  timing int,
  reliability_score int,
  peer_count int not null default 0,
  verdict text not null,
  forward_21d numeric,
  forward_63d numeric,
  forward_126d numeric,
  outcome_updated_at timestamptz,
  logged_at timestamptz not null default now(),
  primary key (signal_date, symbol)
);

alter table public.valuation_signals
  add column if not exists reliability_score int,
  add column if not exists peer_count int not null default 0,
  add column if not exists forward_21d numeric,
  add column if not exists forward_63d numeric,
  add column if not exists forward_126d numeric,
  add column if not exists outcome_updated_at timestamptz;

create index if not exists valuation_signals_date_idx
  on public.valuation_signals (signal_date desc);
create index if not exists valuation_signals_pending_outcomes_idx
  on public.valuation_signals (signal_date, symbol)
  where forward_126d is null;

alter table public.valuation_signals enable row level security;
