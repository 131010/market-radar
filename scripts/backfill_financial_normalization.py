"""Backfill canonical financial classifications without re-fetching providers.

Writes are batched by primary key to avoid one HTTP request per statement row.
Existing row fields are preserved; only normalised fields are changed.
"""
import argparse
import sys
import time

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import mdlib
from financial_normalization import normalize_statement_row, SCHEMA_VERSION

PAGE_SIZE = 100
WRITE_BATCH_SIZE = 20
MAX_RETRIES = 4


def needs_backfill(row):
    return str(row.get("normalization_version") or "") != SCHEMA_VERSION


def execute_with_retry(operation, description, retry_statement_timeout=True):
    for attempt in range(MAX_RETRIES):
        try:
            return operation()
        except Exception as exc:
            if not retry_statement_timeout and "statement timeout" in str(exc).lower():
                raise
            if attempt == MAX_RETRIES - 1:
                raise
            delay = min(2 ** (attempt + 1), 20)
            print(
                f"{description} failed (attempt {attempt + 1}/{MAX_RETRIES}); "
                f"retrying in {delay}s.",
                flush=True,
            )
            time.sleep(delay)


def write_batch(client, batch, description):
    """Write small batches and split automatically if Supabase times out."""
    try:
        execute_with_retry(
            lambda: client.table("company_financial_statements")
            .upsert(batch, on_conflict="id").execute(),
            description,
            retry_statement_timeout=False,
        )
    except Exception as exc:
        if "statement timeout" not in str(exc).lower() or len(batch) <= 1:
            raise
        midpoint = max(1, len(batch) // 2)
        print(
            f"{description} timed out at {len(batch)} rows; retrying as "
            f"{midpoint}-row chunks.",
            flush=True,
        )
        write_batch(client, batch[:midpoint], f"{description} first chunk")
        write_batch(client, batch[midpoint:], f"{description} second chunk")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="Maximum rows; 0 means all")
    args = parser.parse_args()
    client = mdlib.supabase_client()
    updated = 0
    scanned = 0
    last_id = None
    first_id = None

    while True:
        def read_page():
            query = client.table("company_financial_statements").select("*")
            if last_id is not None:
                query = query.gt("id", last_id)
            return query.order("id").range(0, PAGE_SIZE - 1).execute().data or []

        rows = execute_with_retry(
            read_page,
            f"Read next page after id {last_id or '(start)'}",
        )
        if not rows:
            break

        if first_id is None:
            first_id = rows[0]["id"]
        pending = []
        for row in rows:
            scanned += 1
            if not needs_backfill(row):
                continue
            # Upsert requires the existing NOT NULL columns to be present.
            # Start with the complete stored row so no provider/source fields
            # are accidentally replaced with NULL, then change only these two.
            pending.append({
                **row,
                "normalized_data": normalize_statement_row(row),
                "normalization_version": SCHEMA_VERSION,
            })

            batch_target = min(WRITE_BATCH_SIZE, args.limit - updated) if args.limit else WRITE_BATCH_SIZE
            if len(pending) >= batch_target:
                batch = pending
                write_batch(
                    client, batch, f"Write rows {updated + 1}-{updated + len(batch)}"
                )
                updated += len(batch)
                pending = []

                if args.limit and updated >= args.limit:
                    print(f"Backfilled {updated} financial statement rows.")
                    return

        if pending:
            batch = pending
            write_batch(
                client, batch, f"Write rows {updated + 1}-{updated + len(batch)}"
            )
            updated += len(batch)

        last_id = rows[-1]["id"]
        print(f"Scanned {scanned} rows; backfilled {updated} rows so far; last id {last_id}.", flush=True)
        if args.limit and updated >= args.limit:
            print(f"Backfilled {updated} financial statement rows.")
            return
        if len(rows) < PAGE_SIZE:
            break

    print(json_summary := f"Completed: scanned {scanned} rows; normalised {updated} rows; id range {first_id}–{last_id}; schema {SCHEMA_VERSION}.")


if __name__ == "__main__":
    main()
