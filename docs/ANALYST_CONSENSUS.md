# Analyst Consensus — long-term architecture and provider decision

## Decision under the ₹0 constraint

Do not connect a production analyst-consensus feed yet. As of 26 December 2026, the provider review found no source that is simultaneously:
- free on an ongoing basis,
- documented for automated backend use,
- explicit about permission to store historical snapshots and display the data in a private website,
- broad and dependable enough for NSE-universe coverage, and
- supported by a meaningful continuity commitment.

This is a deliberate reliability decision, not an incomplete implementation to disguise with estimates.

## Provider evaluation

### IndianAPI
- The Free plan is documented as 500 credits and provides the core stock endpoint, including analyst-view / recommendation-bar fields.
- The dedicated `/stock_target_price` and `/stock_forecasts` endpoints are documented on the Analyst/Growth Analyst host, not the Free host. The provider's own plan guidance says the Growth Analyst host requires that tier.
- Its terms permit free use but provide no warranty and reserve the right to change or discontinue APIs without notice.
- Conclusion: not a durable ₹0 source for full target-price consensus. A free sentiment-only pilot would still inherit provider continuity and coverage risks, so it is not enabled.

### ORTEX
- Public documentation exposes a test key with a small sample response, not a production free entitlement.
- Production access is tiered/credit-based; the test endpoint is not a suitable live data source.
- Conclusion: reject as a ₹0 production dependency.

### NSE / BSE
- Exchange market-data policies and tariffs govern exchange data; they are not a free, general-purpose analyst-consensus feed.
- Conclusion: not a source for broker analyst target/rating consensus.

### Scraping public finance websites
- Rejected. Website visibility is not an API licence. Scraping would be brittle, could violate terms, and would not provide reliable coverage or change history.

## Architecture prepared

The additive Supabase migration `20261226020000_analyst_consensus_storage.sql` establishes:
- `analyst_consensus_snapshots`: append-only, provider-neutral snapshots with target price statistics, recommendation counts, source timestamps, provenance, quality status and retained raw payload for audit.
- `analyst_consensus_provider_status`: provider health, last attempt/success, data date, coverage counts and errors.
- RLS enabled on both tables. Future writes and reads must go through trusted server-side code using the existing service-role pattern; do not expose service credentials in the browser.

The schema deliberately separates:
- no analyst coverage,
- provider failure,
- partial data,
- stale last-known data, and
- verified current data.

The provider adapter contract should map NSE symbols to provider instrument IDs, normalise INR/currency and rating buckets, validate target ordering and analyst counts, and produce a deterministic `provider_record_key` for idempotent writes. Snapshots must be appended rather than overwriting history.

## Refresh and reliability policy for a future provider

1. Refresh only symbols with provider coverage, respecting the provider's published quotas.
2. Store source update time separately from ingestion time.
3. Treat 404/no coverage as a coverage result, not as a zero-valued consensus.
4. Retry transient 429/5xx/network errors with bounded backoff; do not retry authentication/plan errors indefinitely.
5. Keep the last verified snapshot visible with a stale label during outages; never relabel it as current.
6. Alert on provider-wide failure, abnormal coverage collapse, invalid target ranges, currency mismatch and stale data.
7. Validate a representative large/mid/small-cap sample before enabling universe-wide refresh.
8. Keep internal Market Radar model values in their existing panel; never blend them into analyst consensus.

## Current operational state

- Database migration authored; it must be applied in the Supabase SQL editor before the tables exist in production.
- No provider key is required or configured.
- No paid service, new recurring cost, scraping job or frontend data feed has been introduced.
- The Analyst Consensus UI should continue to say that external data is not connected until a source passes the above gates.

## Reconsideration criteria

Re-open provider integration only when a provider offers a sustainable zero-cost tier with documented automated access, display/storage rights, usable NSE coverage, stable quotas and a credible continuity policy. If those conditions cannot be met at ₹0, leave the panel explicitly unavailable rather than publishing unreliable or unauthorised numbers.
