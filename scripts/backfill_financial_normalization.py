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
WRITE_BATCH_SIZE = 100
MAX_RETRIES = 4


def execute_with_retry(operation, description):
    for attempt in range(MAX_RETRIES):
        try:
            return operation()
        except Exception:
            if attempt == MAX_RETRIES - 1:
                raise
            delay = min(2 ** (attempt + 1), 20)
            print(
                f"{description} failed (attempt {attempt + 1}/{MAX_RETRIES}); "
                f"retrying in {delay}s.",
                flush=True,
            )
            time.sleep(delay)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="Maximum rows; 0 means all")
    args = parser.parse_args()
    client = mdlib.supabase_client()
    updated = 0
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
                execute_with_retry(
                    lambda batch=batch: client.table("company_financial_statements")
                    .upsert(batch, on_conflict="id").execute(),
                    f"Write rows {updated + 1}-{updated + len(batch)}",
                )
                updated += len(batch)
                pending = []

                if args.limit and updated >= args.limit:
                    print(f"Backfilled {updated} financial statement rows.")
                    return

        if pending:
            batch = pending
            execute_with_retry(
                lambda batch=batch: client.table("company_financial_statements")
                .upsert(batch, on_conflict="id").execute(),
                f"Write rows {updated + 1}-{updated + len(batch)}",
            )
            updated += len(batch)

        last_id = rows[-1]["id"]
        print(f"Backfilled {updated} rows so far; last id {last_id}.", flush=True)
        if args.limit and updated >= args.limit:
            print(f"Backfilled {updated} financial statement rows.")
            return
        if len(rows) < PAGE_SIZE:
            break

    print(json_summary := f"Completed: {updated} existing financial statement rows normalised; id range {first_id}–{last_id}; schema {SCHEMA_VERSION}.")


if __name__ == "__main__":
    main()
