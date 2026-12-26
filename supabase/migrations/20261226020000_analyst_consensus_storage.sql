-- Provider-neutral storage for verified external analyst consensus.
-- No provider is enabled by this migration; rows are written only by a trusted server-side ingester.
create table if not exists public.analyst_consensus_snapshots (
  id bigserial primary key,
  symbol text not null,
  provider text not null,
  provider_instrument_id text,
  provider_record_key text not null,
  snapshot_date date not null,
  source_updated_at timestamptz,
  captured_at timestamptz not null default now(),
  currency char(3),
  target_mean numeric,
  target_median numeric,
  target_high numeric,
  target_low numeric,
  target_estimate_count integer,
  recommendation_mean numeric,
  recommendation_buy integer,
  recommendation_outperform integer,
  recommendation_hold integer,
  recommendation_underperform integer,
  recommendation_sell integer,
  recommendation_no_opinion integer,
  recommendation_count integer,
  quality_status text not null default 'verified'
    check (quality_status in ('verified', 'partial', 'rejected')),
  quality_notes text,
  raw_payload jsonb not null default '{}'::jsonb,
  constraint analyst_consensus_symbol_upper check (symbol = upper(symbol)),
  constraint analyst_consensus_counts_nonnegative check (
    coalesce(target_estimate_count, 0) >= 0
    and coalesce(recommendation_buy, 0) >= 0
    and coalesce(recommendation_outperform, 0) >= 0
    and coalesce(recommendation_hold, 0) >= 0
    and coalesce(recommendation_underperform, 0) >= 0
    and coalesce(recommendation_sell, 0) >= 0
    and coalesce(recommendation_no_opinion, 0) >= 0
    and coalesce(recommendation_count, 0) >= 0
  ),
  constraint analyst_consensus_targets_positive check (
    (target_mean is null or target_mean > 0)
    and (target_median is null or target_median > 0)
    and (target_high is null or target_high > 0)
    and (target_low is null or target_low > 0)
  ),
  constraint analyst_consensus_target_order check (
    target_low is null or target_high is null or target_low <= target_high
  ),
  constraint analyst_consensus_provider_record_unique
    unique (provider, symbol, provider_record_key)
);

create index if not exists analyst_consensus_latest_idx
  on public.analyst_consensus_snapshots (symbol, captured_at desc);
create index if not exists analyst_consensus_history_idx
  on public.analyst_consensus_snapshots (symbol, snapshot_date desc, captured_at desc);
create index if not exists analyst_consensus_provider_idx
  on public.analyst_consensus_snapshots (provider, captured_at desc);

create table if not exists public.analyst_consensus_provider_status (
  provider text primary key,
  enabled boolean not null default false,
  status text not null default 'not_configured'
    check (status in ('not_configured', 'healthy', 'degraded', 'disabled')),
  last_attempt_at timestamptz,
  last_success_at timestamptz,
  last_data_date date,
  symbols_attempted integer not null default 0 check (symbols_attempted >= 0),
  symbols_succeeded integer not null default 0 check (symbols_succeeded >= 0),
  symbols_without_coverage integer not null default 0 check (symbols_without_coverage >= 0),
  symbols_failed integer not null default 0 check (symbols_failed >= 0),
  last_error text,
  updated_at timestamptz not null default now()
);

alter table public.analyst_consensus_snapshots enable row level security;
alter table public.analyst_consensus_provider_status enable row level security;

comment on table public.analyst_consensus_snapshots is
  'Append-only, provider-neutral history of externally sourced analyst consensus. Never mix with internal valuation model outputs.';
comment on table public.analyst_consensus_provider_status is
  'Server-side health and coverage status for analyst consensus providers.';

