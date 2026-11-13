import copy
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from archive import archive_pending, check_cdn, verify_archive
from store import connect, import_records


def png(rgb):
    def chunk(name, data):
        return (struct.pack('>I', len(data)) + name + data
                + struct.pack('>I', zlib.crc32(name + data)))
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b'\x00' + bytes(rgb)))
            + chunk(b'IEND', b''))


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = connect(self.root / 'monitor.sqlite3')
        fixture = Path(__file__).resolve().parents[1] / 'data/pilot-observations.json'
        self.record = json.loads(fixture.read_text())['observations'][0]
        self.a, self.b = png((255, 0, 0)), png((0, 0, 255))

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_same_url_changed_bytes_retains_versions_and_reuses_returned_content(self):
        records = []
        for index in range(3):
            record = copy.deepcopy(self.record)
            record['observation_id'] = f'version-{index}'
            record['observed_at'] = f'2026-11-{13 + index}T08:00:00Z'
            records.append(record)
        import_records(self.db, records)
        payloads = iter([self.a, self.b, self.a])
        result = archive_pending(self.db, self.root, fetcher=lambda u: (next(payloads), u))
        self.assertEqual(result, {'archived': 3, 'failed': 0})
        hashes = [r[0] for r in self.db.execute('SELECT sha256 FROM archived_images ORDER BY snapshot_id')]
        self.assertEqual(hashes[0], hashes[2])
        self.assertNotEqual(hashes[0], hashes[1])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM image_blobs').fetchone()[0], 2)
        self.assertEqual(verify_archive(self.db, self.root), {'checked': 2, 'errors': []})

    def test_successful_snapshot_is_not_silently_replaced_on_retry(self):
        import_records(self.db, [self.record])
        archive_pending(self.db, self.root, fetcher=lambda u: (self.a, u))
        result = archive_pending(self.db, self.root, fetcher=lambda u: self.fail('should not refetch old snapshot'))
        self.assertEqual(result, {'archived': 0, 'failed': 0})

    def test_html_failure_can_be_retried_and_failure_evidence_is_retained(self):
        import_records(self.db, [self.record])
        result = archive_pending(self.db, self.root, fetcher=lambda u: (b'<html>login</html>', u))
        self.assertEqual(result['failed'], 1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM image_blobs').fetchone()[0], 0)
        result = archive_pending(self.db, self.root, fetcher=lambda u: (self.a, u))
        self.assertEqual(result['archived'], 1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM image_archive_attempts').fetchone()[0], 2)
        self.assertEqual(self.db.execute('SELECT archive_status FROM archived_images').fetchone()[0], 'ok')

    def test_failed_download_preserves_snapshot(self):
        import_records(self.db, [self.record])
        def fail(url):
            raise TimeoutError('test timeout')
        self.assertEqual(archive_pending(self.db, self.root, fetcher=fail)['failed'], 1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0], 1)

    def test_local_file_backfill_and_corruption_detection(self):
        import_records(self.db, [self.record])
        source = self.root / 'browser.png'
        source.write_bytes(self.a)
        result = archive_pending(self.db, self.root,
            local_sources={self.record['images'][0]['url']: source})
        self.assertEqual(result['archived'], 1)
        row = self.db.execute('SELECT * FROM archived_images').fetchone()
        self.assertEqual((row['acquisition'], row['timing']), ('browser_download', 'backfill'))
        (self.root / row['relative_path']).write_bytes(self.b)
        self.assertTrue(verify_archive(self.db, self.root)['errors'])

    def test_missing_archive_file_is_reported(self):
        import_records(self.db, [self.record])
        archive_pending(self.db, self.root, fetcher=lambda u: (self.a, u))
        path = self.db.execute('SELECT relative_path FROM image_blobs').fetchone()[0]
        (self.root / path).unlink()
        self.assertTrue(verify_archive(self.db, self.root)['errors'])

    def test_unsafe_cdn_target_is_rejected(self):
        check_cdn('https://img.alicdn.com/a.jpg')
        for url in ('http://img.alicdn.com/a', 'https://127.0.0.1/a',
                    'https://img.alicdn.com.evil.example/a', 'https://user:secret@img.alicdn.com/a'):
            with self.assertRaises(ValueError):
                check_cdn(url)

    def test_reopening_existing_database_keeps_old_snapshots(self):
        import_records(self.db, [self.record])
        self.db.close()
        self.db = connect(self.root / 'monitor.sqlite3')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT archive_status FROM archived_images').fetchone()[0], 'pending')


if __name__ == '__main__':
    unittest.main()
