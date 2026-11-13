import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from store import connect, import_records

ROOT = Path(__file__).resolve().parents[1]


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = connect(Path(self.temp.name) / 'test.sqlite3')
        self.records = json.loads((ROOT / 'data/pilot-observations.json').read_text())['observations']

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def count(self, table):
        return self.db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]

    def test_real_batch_relationships_and_exact_prices(self):
        self.assertEqual(import_records(self.db, self.records), 4)
        self.assertEqual(self.count('shops'), 1)
        self.assertEqual(self.count('products'), 1)
        self.assertEqual(self.count('variants'), 4)
        self.assertEqual(self.count('image_assets'), 9)
        self.assertEqual(self.count('offers'), 8)
        row = self.db.execute('SELECT * FROM snapshots ORDER BY id LIMIT 1').fetchone()
        self.assertEqual(row['displayed_price_fen'], 56232)
        self.assertEqual(row['estimated_coupon_price_fen'], 50232)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_idempotent_retry(self):
        import_records(self.db, self.records)
        self.assertEqual(import_records(self.db, self.records), 0)
        self.assertEqual(self.count('snapshots'), 4)
        self.assertEqual(self.count('snapshot_images'), 9)

    def test_same_image_returning_preserves_each_observation(self):
        a = copy.deepcopy(self.records[0])
        b, a_again = copy.deepcopy(a), copy.deepcopy(a)
        b.update(observation_id='later-b', observed_at='2026-11-14T08:32:54Z')
        b['images'][0]['url'] = self.records[1]['images'][0]['url']
        a_again.update(observation_id='later-a', observed_at='2026-11-15T08:32:54Z')
        import_records(self.db, [a, b, a_again])
        self.assertEqual(self.count('image_assets'), 2)
        self.assertEqual(self.count('snapshot_images'), 3)
        ids = [r[0] for r in self.db.execute('SELECT image_id FROM snapshot_images ORDER BY snapshot_id')]
        self.assertEqual(ids[0], ids[2])
        self.assertNotEqual(ids[0], ids[1])

    def test_conflicting_retry_rolls_back_whole_batch(self):
        import_records(self.db, [self.records[0]])
        conflict = copy.deepcopy(self.records[0])
        conflict['prices']['displayed_fen'] = 1
        with self.assertRaises(ValueError):
            import_records(self.db, [self.records[1], conflict])
        self.assertEqual(self.count('snapshots'), 1)
        self.assertEqual(self.count('variants'), 1)

    def test_sku_mismatch_rejected(self):
        record = copy.deepcopy(self.records[0])
        record['variant']['id'] = 'wrong-sku'
        with self.assertRaises(ValueError):
            import_records(self.db, [record])
        self.assertEqual(self.count('snapshots'), 0)

    def test_bad_money_or_naive_time_rejected(self):
        for value in (562.32, -1, True):
            record = copy.deepcopy(self.records[0])
            record['prices']['displayed_fen'] = value
            with self.assertRaises(ValueError):
                import_records(self.db, [record])
        record = copy.deepcopy(self.records[0])
        record['observed_at'] = '2026-11-13T08:32:54'
        with self.assertRaises(ValueError):
            import_records(self.db, [record])

    def test_unknown_coupon_price_remains_null(self):
        import_records(self.db, [self.records[1]])
        row = self.db.execute('SELECT * FROM snapshot_export').fetchone()
        self.assertIsNone(row['estimated_coupon_price_yuan'])
        self.assertEqual(row['displayed_price_yuan'], 748.88)

    def test_constraint_failure_is_atomic(self):
        record = copy.deepcopy(self.records[1])
        record['images'][0]['role'] = 'unknown'
        with self.assertRaises(sqlite3.IntegrityError):
            import_records(self.db, [self.records[0], record])
        self.assertEqual(self.count('snapshots'), 0)
        self.assertEqual(self.count('shops'), 0)


if __name__ == '__main__':
    unittest.main()
