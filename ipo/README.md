# IPO data ingestion

The IPO refresh workflow is `.github/workflows/ipo-ingest.yml`.

## EJI API key

For GMP and EJI listing-performance enrichment, configure a GitHub Actions repository secret named `EJI_API_KEY` (or an environment secret with the same name in the `github-pages` environment). Do not commit the key or place it in this file.

The workflow reads the key from GitHub Actions secrets first and repository/environment variables second. If the key is unavailable, NSE IPO data still refreshes, while GMP and EJI-only listing enrichment remain unavailable.

## Refresh

The workflow refreshes on its schedule and on changes under `ipo/`. It can also be run manually from the Actions tab using the `Refresh IPO dashboard data` workflow and **Run workflow**.

GMP is unofficial third-party information and is displayed only when a fresh source value is returned. Missing values are left blank rather than carried forward.