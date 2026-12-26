create table if not exists public.valuation_signals (
  signal_date date not null,
  symbol text not null,
  price numeric not null,
  median_value numeric,
  quality int,
  valuation int,
  timing int,
  verdict text not null,
  logged_at timestamptz not null default now(),
  primary key (signal_date, symbol)
);
alter table public.valuation_signals enable row level security;
