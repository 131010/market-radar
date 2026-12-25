import unittest

from scripts.backfill_financial_normalization import needs_backfill, write_batch


class FakeRequest:
    def __init__(self, client, batch):
        self.client = client
        self.batch = batch

    def execute(self):
        self.client.calls.append(len(self.batch))
        if len(self.batch) > self.client.max_batch:
            raise RuntimeError("canceling statement due to statement timeout")
        self.client.written.extend(self.batch)
        return {"data": self.batch}


class FakeTable:
    def __init__(self, client):
        self.client = client

    def upsert(self, batch, on_conflict=None):
        return FakeRequest(self.client, batch)


class FakeClient:
    def __init__(self, max_batch):
        self.max_batch = max_batch
        self.calls = []
        self.written = []

    def table(self, _name):
        return FakeTable(self)


class NormalizationBackfillTests(unittest.TestCase):
    def test_rows_at_current_schema_version_are_skipped(self):
        self.assertFalse(needs_backfill({"normalization_version": "2.0"}))
        self.assertTrue(needs_backfill({"normalization_version": "1.9"}))
        self.assertTrue(needs_backfill({"normalization_version": None}))
        self.assertTrue(needs_backfill({}))

    def test_statement_timeout_splits_batch_and_completes(self):
        client = FakeClient(max_batch=10)
        rows = list(range(20))
        write_batch(client, rows, "test batch")
        self.assertEqual(client.calls, [20, 10, 10])
        self.assertEqual(client.written, rows)


if __name__ == "__main__":
    unittest.main()
