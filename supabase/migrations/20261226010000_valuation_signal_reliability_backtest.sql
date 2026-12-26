-- Add reliability and forward-return fields without rewriting the original table migration.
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
  where forward_21d is null or forward_63d is null or forward_126d is null;
create index if not exists price_bars_valuation_outcomes_idx
  on public.price_bars (symbol, provider, trading_date)
  where adjusted_close is not null and adjusted_close > 0;

-- Compute all available forward horizons in one database-side operation.
-- The function never substitutes unadjusted close prices.
create or replace function public.refresh_valuation_signal_outcomes()
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  updated_rows integer := 0;
begin
  with candidates as (
    select s.signal_date, s.symbol, s.forward_21d, s.forward_63d, s.forward_126d
    from public.valuation_signals s
    where (s.forward_21d is null and s.signal_date <= current_date - interval '35 days')
       or (s.forward_63d is null and s.signal_date <= current_date - interval '100 days')
       or (s.forward_126d is null and s.signal_date <= current_date - interval '190 days')
  ),
  calculated as (
    select c.signal_date, c.symbol, c.forward_21d, c.forward_63d, c.forward_126d,
      base.adjusted_close as base_price,
      p21.adjusted_close as price_21d,
      p63.adjusted_close as price_63d,
      p126.adjusted_close as price_126d
    from candidates c
    join lateral (
      select pb.adjusted_close
      from public.price_bars pb
      where pb.symbol = c.symbol and pb.provider = 'nse_bhavcopy'
        and pb.trading_date = c.signal_date and pb.adjusted_close > 0
      limit 1
    ) base on true
    left join lateral (
      select pb.adjusted_close
      from public.price_bars pb
      where pb.symbol = c.symbol and pb.provider = 'nse_bhavcopy'
        and pb.trading_date > c.signal_date and pb.adjusted_close > 0 and c.forward_21d is null
        and c.signal_date <= current_date - interval '35 days'
      order by pb.trading_date asc offset 20 limit 1
    ) p21 on true
    left join lateral (
      select pb.adjusted_close
      from public.price_bars pb
      where pb.symbol = c.symbol and pb.provider = 'nse_bhavcopy'
        and pb.trading_date > c.signal_date and pb.adjusted_close > 0 and c.forward_63d is null
        and c.signal_date <= current_date - interval '100 days'
      order by pb.trading_date asc offset 62 limit 1
    ) p63 on true
    left join lateral (
      select pb.adjusted_close
      from public.price_bars pb
      where pb.symbol = c.symbol and pb.provider = 'nse_bhavcopy'
        and pb.trading_date > c.signal_date and pb.adjusted_close > 0 and c.forward_126d is null
        and c.signal_date <= current_date - interval '190 days'
      order by pb.trading_date asc offset 125 limit 1
    ) p126 on true
  )
  update public.valuation_signals s
  set forward_21d = coalesce(s.forward_21d, case when c.price_21d > 0 then c.price_21d / c.base_price - 1 end),
      forward_63d = coalesce(s.forward_63d, case when c.price_63d > 0 then c.price_63d / c.base_price - 1 end),
      forward_126d = coalesce(s.forward_126d, case when c.price_126d > 0 then c.price_126d / c.base_price - 1 end),
      outcome_updated_at = now()
  from calculated c
  where s.signal_date = c.signal_date and s.symbol = c.symbol
    and ((s.forward_21d is null and c.price_21d > 0)
      or (s.forward_63d is null and c.price_63d > 0)
      or (s.forward_126d is null and c.price_126d > 0));
  get diagnostics updated_rows = row_count;
  return updated_rows;
end;
$$;

revoke all on function public.refresh_valuation_signal_outcomes() from public, anon, authenticated;
grant execute on function public.refresh_valuation_signal_outcomes() to service_role;
