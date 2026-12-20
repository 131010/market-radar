# IPO data ingestion

The IPO refresh workflow is `.github/workflows/ipo-ingest.yml`.

## EJI API key

For GMP and EJI listing-performance enrichment, configure a GitHub Actions repository secret named `EJI_API_KEY` (or an environment secret with the same name in the `github-pages` environment). Do not commit the key or place it in this file.

The workflow reads the key from GitHub Actions secrets first and repository/environment variables second. If the key is unavailable, NSE IPO data still refreshes, while GMP and EJI-only listing enrichment remain unavailable.

## Refresh

The workflow refreshes on its schedule and on changes under `ipo/`. It can also be run manually from the Actions tab using the `Refresh IPO dashboard data` workflow and **Run workflow**.

GMP is unofficial third-party information and is displayed only when a fresh source value is returned. Missing values are left blank rather than carried forward.

## Exchange coverage and status

The refresh combines NSE Mainboard/SME issues with BSE Mainboard/SME public issues, then merges cross-listed issues by normalized issuer name. It also checks NSE's separate InvIT and REIT issue feeds. Exchange coverage is recorded per issue where both exchanges report the same issuer.

The Open tab includes:
- **Open** — the bidding window has started and has not ended.
- **Pre-Apply** — the issue is announced and its bidding start date is in the future. It is not yet accepting applications.

Issues whose bidding end date has passed are not included in Open. Closed IPO retention remains limited to 30 days after the issue closes. BSE's public issue endpoint is an exchange website endpoint rather than a supported developer API; the workflow records source failures and continues with the exchange feed that is available.


## GMP history, freshness and optional second feed

Each successful refresh stores timestamped observations in `ipo/gmp-history.json`. History is retained for 365 days, deduplicated by issue/source timestamp, and embedded in active/recent IPO records for inline trend charts. A zero quote is a real quote; an absent quote remains unavailable.

Freshness uses the source timestamp: fresh (up to 6 hours), delayed (over 6 and up to 24 hours), stale (over 24 hours), or unknown (no usable timestamp). A newly generated dashboard file does not make an old quote fresh.

The default feed remains EJI (InvestorGain-derived), so it is not an independent confirmation of InvestorGain quotes. Configure an independent IPO Guru API key as the GitHub Actions secret `IPOGURU_API_KEY` (or an Actions variable with that name) to enable the second provider. Get a key from [IPO Guru's developer portal](https://www.ipoguru.in/ipo-gmp-details-developer-api); the key must stay server-side and must never be committed to this repository.

IPO Guru is queried through its bulk `/api/v2/gmp` endpoint without a status filter so open and upcoming issues can be returned. Its source timestamp is compared with EJI's timestamp per issuer; the newest timestamped quote wins and quotes are never averaged. IPO Guru calls are restricted to a single scheduled run at :17 UTC every three hours (`17 */3 * * *`): at most eight calls per UTC day, leaving two requests below the Free plan's 10-call daily quota. Manual dispatches, push-triggered runs, retries and tests do not call IPO Guru. The three-hour spacing is comfortably below the one-request-per-minute limit. IPO Guru attribution is required wherever its data is displayed. Its free tier is for evaluation/non-commercial use; check its terms and obtain the appropriate plan before commercial or production use. No API key is committed to the repository.

If `IPOGURU_API_KEY` is absent, the workflow logs an explicit warning and EJI remains the only GMP source; a green workflow does not mean independent GMP coverage is enabled. A fresh dashboard generation timestamp never changes an old quote's source timestamp.

Listing-day opening-price fallback order: NSE bhavcopy/historical endpoint, Yahoo Finance exact-date daily open, then EJI listing performance. Each value carries its source basis; missing values remain blank.


## Listing history and GMP accuracy

Verified listing-day opening prices are archived separately in `ipo/listing-history.json` for five years. The dashboard computes GMP direction accuracy and average absolute rupee error only when a timestamped GMP observation exists strictly before the IPO's listing date. The sample size is always displayed; no accuracy statistic is inferred from post-listing or undated GMP values. This historical sample will build as new IPOs list and as timestamped history becomes available.


GMP accuracy uses the latest timestamped quote strictly before 10:00 IST on the listing date. The IPO listing pre-open price-discovery session precedes the official 10:00 opening; quotes at or after 10:00 are excluded. This is a retrospective comparison, not a listing forecast.
