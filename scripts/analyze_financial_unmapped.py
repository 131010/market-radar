"""Profile unmapped financial statement fields across the complete Supabase dataset."""
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mdlib
from financial_normalization import normalize_statement_row

PAGE_SIZE = 500
STATEMENTS = ("income", "balance_sheet", "cash_flow")


def main():
    client = mdlib.supabase_client()
    counts = {name: Counter() for name in STATEMENTS}
    examples = {name: defaultdict(list) for name in STATEMENTS}
    provider_counts = {name: Counter() for name in STATEMENTS}
    totals = Counter()
    offset = 0
    last_id = None

    while True:
        query = client.table("company_financial_statements").select(
            "id,symbol,statement,period_type,period_end,provider,data,unit,currency,basis"
        )
        if last_id is not None:
            query = query.gt("id", last_id)
        rows = query.order("id").range(0, PAGE_SIZE - 1).execute().data or []
        if not rows:
            break
        for row in rows:
            statement = row.get("statement")
            if statement not in STATEMENTS:
                continue
            totals[statement] += 1
            provider = row.get("provider") or "unknown"
            provider_counts[statement][provider] += 1
            normalized = normalize_statement_row(row)
            for field, value in (normalized.get("unmapped") or {}).items():
                counts[statement][field] += 1
                if len(examples[statement][field]) < 3:
                    examples[statement][field].append({
                        "symbol": row.get("symbol"),
                        "period_end": row.get("period_end"),
                        "period_type": row.get("period_type"),
                        "provider": provider,
                        "value": value,
                    })
        offset += len(rows)
        last_id = rows[-1]["id"]
        print(f"Scanned {offset} rows; last id {last_id}...", flush=True)
        if len(rows) < PAGE_SIZE:
            break

    report = {
        "rows_scanned": offset,
        "statements": {},
    }
    for statement in STATEMENTS:
        report["statements"][statement] = {
            "record_count": totals[statement],
            "providers": dict(provider_counts[statement]),
            "unique_unmapped_field_count": len(counts[statement]),
            "unmapped_field_occurrences": sum(counts[statement].values()),
            "fields": [
                {"field": field, "row_count": count, "examples": examples[statement][field]}
                for field, count in counts[statement].most_common()
            ],
        }
    report_json = json.dumps(report, indent=2, default=str)
    with open("unmapped-financial-fields-report.json", "w", encoding="utf-8") as handle:
        handle.write(report_json + "\\n")
    print("UNMAPPED_FIELD_PROFILE_JSON_BEGIN")
    print(report_json)
    print("UNMAPPED_FIELD_PROFILE_JSON_END")
    for statement, details in report["statements"].items():
        print(
            f"UNMAPPED_SUMMARY {statement}: "
            f"{details['unmapped_field_occurrences']} occurrences across "
            f"{details['unique_unmapped_field_count']} fields"
        )


if __name__ == "__main__":
    main()
