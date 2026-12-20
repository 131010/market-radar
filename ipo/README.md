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
