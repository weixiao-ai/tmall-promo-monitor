import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from collector import notify


class NotifyBatchTest(unittest.TestCase):
    def test_late_failed_upload_notifies_its_own_batch_once(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old, new = '20261116T003000Z', '20261116T120000Z'
            for run_id, stopped in [(old, 'verification_required'), (new, None)]:
                path = root / 'full' / run_id
                path.mkdir(parents=True)
                (path / 'batch.json').write_text(json.dumps({'run_id': run_id, 'source': 'home',
                    'started_at': '2026-11-16T00:30:00+00:00', 'products': [], 'stopped': stopped}))
            with patch.object(notify, 'FULL', root / 'full'), patch.object(notify, 'STATE', root / 'state.json'), \
                    patch.object(notify, 'send', return_value=0) as transport:
                notify.notify_batch(old)
                notify.notify_batch(old)
                self.assertEqual(transport.call_count, 1)
                self.assertIn('滑块', '\n'.join(transport.call_args.args[1]))


if __name__ == '__main__':
    unittest.main()
