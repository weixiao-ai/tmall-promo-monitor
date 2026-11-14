"""受限上传入口的离线重传测试；不连接服务器或发送通知。"""
import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from collector import receive


class ReceiveRetryTest(unittest.TestCase):
    def test_identical_retry_is_accepted_but_changed_history_is_rejected(self):
        run_id = '20261116T040000Z'
        def payload(status):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode='w') as tar:
                data = json.dumps({'run_id': run_id, 'products': [], 'stopped': status}).encode()
                info = tarfile.TarInfo('batch.json')
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            return buf.getvalue()
        with tempfile.TemporaryDirectory() as d, patch.object(receive, 'ROOT', Path(d)), patch.dict(os.environ, {'RECEIVE_ROOT': d}):
            for _ in range(2):
                with patch('sys.stdin', io.TextIOWrapper(io.BytesIO(payload('login_required')))), patch('sys.stdout', new_callable=io.StringIO) as output:
                    receive.upload(run_id)
                    self.assertEqual(json.loads(output.getvalue())['received'], run_id)
            original = (Path(d) / 'full' / run_id / 'batch.json').read_bytes()
            with patch('sys.stdin', io.TextIOWrapper(io.BytesIO(payload('verification_required')))):
                with self.assertRaisesRegex(SystemExit, 'run_conflict'):
                    receive.upload(run_id)
            self.assertEqual((Path(d) / 'full' / run_id / 'batch.json').read_bytes(), original)
            self.assertFalse((Path(d) / 'incoming' / run_id).exists())


if __name__ == '__main__':
    unittest.main()
