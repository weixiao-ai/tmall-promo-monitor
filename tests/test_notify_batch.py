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

    def test_extension_round_interrupted_by_sleep_is_not_reported_as_login_problem(self):
        lines = '\n'.join(notify.batch_message({'source': 'chrome_extension', 'started_at': '2026-11-15T12:44:38+00:00',
            'stopped': 'interrupted', 'products': [{'watch_id': 'w001', 'status': 'complete'},
                                                   {'watch_id': 'w002', 'status': 'skipped_batch_stopped'}]}, {}))
        self.assertIn('睡眠', lines)
        self.assertIn('不是登录问题', lines)
        self.assertNotIn('扫码', lines)
        self.assertNotIn('没有登录信息', lines)

    def test_message_names_the_collecting_computer(self):
        lines = '\n'.join(notify.batch_message({'source': 'chrome_extension', 'agent': 'server', 'started_at': '2026-11-16T12:45:00+00:00',
            'stopped': 'verification_required', 'products': [{'watch_id': 'w001', 'status': 'verification_required'}]}, {}))
        self.assertIn('采集电脑：server', lines)

    def test_watchdog_stays_silent_when_nothing_due(self):
        from collector import web
        with patch.object(web, 'due_rows', return_value=[]), patch.object(web, 'shops_due', return_value=[]), \
                patch.object(notify, 'send') as transport:
            notify.notify_watchdog()
            self.assertEqual(transport.call_count, 0)


if __name__ == '__main__':
    unittest.main()
