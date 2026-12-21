# Reliable refresh trigger (external scheduler)

GitHub's `schedule:` cron is best-effort and can occasionally delay or omit runs.
`update.yml` already supports `workflow_dispatch`, so an external scheduler can
trigger it independently. Keeping the built-in cron as well is safe: the workflow's
`concurrency` group prevents overlapping runs.

## 1. Create a token
GitHub -> Settings -> Developer settings -> Fine-grained tokens.
- Repository access: **Only select repositories** -> `market-radar`
- Permissions: **Actions: Read and write** (nothing else)
- Set an expiry and note the renewal date.

Treat this token like a password. Store it only in the scheduler's secret/header
configuration, never in this repository or a public document. Revoke it if exposed.

## 2. Create one independent job on cron-job.org (free)

Create one HTTP job that runs **every 15 minutes**, every day. The update
workflow checks its own data sources and its concurrency group prevents
overlapping production refreshes.

- URL: `https://api.github.com/repos/131010/market-radar/actions/workflows/update.yml/dispatches`
- Method: `POST`
- Headers:
  - `Authorization: Bearer <your token>`
  - `Accept: application/vnd.github+json`
  - `X-GitHub-Api-Version: 2022-11-28`
  - `Content-Type: application/json`
- Body: `{"ref":"main"}`
- Expected response: `204 No Content`

Store the token in cron-job.org's private request-header/secret configuration,
never in the URL, request body, repository, or a public document.


## 3. Verify
Actions -> Update Market Radar: new runs should appear with event
`workflow_dispatch` at the scheduled minutes. Check the run conclusion and the
updated `data.json` timestamp, not just the fact that a dispatch was accepted.

## 4. Alerting
If you configure Healthchecks.io, set the check's period to 90 minutes with a
30 minute grace time, so you are alerted when a refresh does not complete. The
repository currently skips Healthchecks pings unless its
`HEALTHCHECKS_PING_URL` secret is configured.

## 5. Intraday price job (Collect Yahoo intraday prices)

GitHub's own cron for `yahoo-intraday.yml` is unreliable: only one run has ever been recorded. Add a third
cron-job.org job that POSTs to
`https://api.github.com/repos/131010/market-radar/actions/workflows/yahoo-intraday.yml/dispatches`
with the same token, headers and body (`{"ref":"main"}`) as above.

- Schedule (UTC): every 15 minutes, 03:45 to 10:30, Monday to Friday (09:15 to 16:00 IST).
- Each run fetches the whole day's 15-minute bars and upserts them, so a missed run is repaired by the next one.
- The job itself checks NSE hours and does nothing outside them, so extra triggers are harmless.


## 6. End-of-day price job (Collect NSE end-of-day prices)

Add a fourth cron-job.org job that POSTs to
`https://api.github.com/repos/131010/market-radar/actions/workflows/market-data-eod.yml/dispatches`
with the same token and headers, and body `{"ref":"main"}`.

- Schedule (UTC): 12:45 Monday to Friday (18:15 IST), plus a catch-up at 04:00 Tuesday to Saturday.
- Every run looks back 7 days and skips days already loaded, so repeated or late triggers are harmless.
- To backfill history once: Actions, Collect NSE end-of-day prices, Run workflow, `days` = 120. Start with a dry run.


## 7. Published-data dead-man check

The repository monitor now reads the production URL
`https://131010.github.io/market-radar/data.json` with a cache-busting query
and evaluates its `generated_at` timestamp. It no longer treats a successful
Actions run as proof that the live site is fresh. Data older than 105 minutes,
a missing timestamp, or an unreachable published file triggers a recovery
dispatch and an open GitHub issue. It also checks immediately after every
completed `Update Market Radar` run.

**Important:** the monitor's own GitHub cron is still best-effort. To close the
remaining single point of failure, configure at least one independent
cron-job.org trigger using the request in section 2. Use the repository
`131010/market-radar` (not the former `India-market-radar` name). Run it
every 15 minutes; duplicate triggers are safe because the update workflow has
a concurrency group. Keep the GitHub cron as a secondary trigger.

Do not put the fine-grained token in this repository, a workflow file, or a
public issue. The external scheduler must store it as a private secret/header.
After setup, verify that a `workflow_dispatch` run appears every 15 minutes
and that the production `data.json` timestamp advances after each successful
deployment.
