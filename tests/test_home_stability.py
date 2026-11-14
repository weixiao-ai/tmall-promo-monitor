"""离线验收公共入口：真实批次编排配模拟浏览器/SSH，不访问任何站点。"""
import csv
import io
import json
import re
import subprocess
import tarfile
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from collector import home
from collector.collect_once import collect
from collector.home_state import HomeState, scheduled_slot
from collector.home_service import owner_lock, running
from collector.notify import batch_message


class Nodes:
    def __init__(self, text='', present=False):
        self.text, self.present = text, present

    def count(self):
        return int(self.present)

    def nth(self, i):
        return self

    def is_visible(self):
        return self.present

    def inner_text(self, **kwargs):
        return self.text


class Page:
    def __init__(self, scenario):
        self.scenario = scenario
        self.url = 'about:blank'
        self.frames = [self]
        self.main_frame = self
        self.handlers = {}
        self.closed = False
        self.scrolled = False
        self.shot = False
        self.mouse = self
        self.navigations = []

    def on(self, event, callback):
        self.handlers[event] = callback

    def goto(self, url, **kwargs):
        self.navigations.append(url)
        self.url = 'https://login.taobao.com/member/login.jhtml' if self.scenario == 'login' else url
        if self.scenario == 'exception':
            raise RuntimeError('SENSITIVE_FIXTURE_NOT_FOR_LOGS')
        if 'framenavigated' in self.handlers:
            self.handlers['framenavigated'](self)
        if 'response' in self.handlers:
            class Response:
                url = 'https://h5api.m.tmall.com/h5/mtop.taobao.detail.getdesc/1.0/'
                def text(self):
                    return '{}'
            self.handlers['response'](Response())

    def locator(self, selector):
        if self.scenario == 'postshot_error' and self.shot:
            raise RuntimeError('fixture execution context gone')
        if selector == 'body':
            return Nodes('fixture-nickname 商品价格 100元' if self.scenario != 'unknown' else '商品价格100元')
        return Nodes()

    def get_by_text(self, pattern):
        text = '获取验证码' if self.scenario == 'login' else ''
        if self.scenario == 'verify' or (self.scenario == 'late_verify' and self.scrolled):
            text = '请完成安全验证'
        return Nodes(text, bool(pattern.search(text)))

    def evaluate(self, script, *args):
        if '__ICE_APP_CONTEXT__' in script:
            return {'item': {'itemId': '123'}, 'componentsVO': {}}
        if 'enjoyedLabel' in script:
            return []
        return None

    def wait_for_timeout(self, timeout):
        pass

    def wheel(self, x, y):
        self.scrolled = True

    def screenshot(self, path, **kwargs):
        Path(path).write_bytes(b'fixture-screen')
        self.shot = True

    def close(self):
        self.closed = True

    def is_closed(self):
        return self.closed


class Browser:
    def __init__(self, scenarios):
        self.scenarios = iter(scenarios)
        self.pages = []
        self.closed = False

    def cookies(self):
        return [{'name': name, 'value': value, 'domain': '.tmall.com', 'path': '/'}
                for name, value in [('cookie2', 'fixture-session'), ('unb', 'fixture-account'), ('tracknick', 'fixture-nickname')]]

    def new_page(self):
        page = Page(next(self.scenarios))
        self.pages.append(page)
        return page

    def close(self):
        self.closed = True


class Clock(datetime):
    hour = 4
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 11, 16, cls.hour, 0, tzinfo=timezone.utc).astimezone(tz)


class StabilityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.uploads = []
        self.rows = [{'watch_id': f'w{i:03}', 'product_id': '123',
                      'source_url': 'https://detail.tmall.com/item.htm?id=123&campaign=keep'} for i in range(1, 4)]
        self.patches = [patch.object(home, 'DATA', self.root / 'data'),
                        patch.object(home, 'LOG', self.root / 'run.log'),
                        patch.object(home, 'EXPERIMENTS', self.root / 'experiments.csv'),
                        patch.object(home, 'datetime', Clock),
                        patch('subprocess.run', side_effect=self.remote),
                        patch('time.sleep'), patch('builtins.print')]
        self.tick = 0
        def monotonic():
            self.tick += 0.5
            return self.tick
        self.patches.append(patch('time.monotonic', side_effect=monotonic))
        for p in self.patches:
            p.start()
        Clock.hour = 4

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def remote(self, args, **kwargs):
        command = args[-1]
        if command == 'watchlist':
            return subprocess.CompletedProcess(args, 0, json.dumps(self.rows).encode(), b'')
        if command.startswith('upload '):
            self.uploads.append(kwargs['input'])
            return subprocess.CompletedProcess(args, 0, b'{}', b'')
        self.fail('Unexpected external command')

    def batch(self):
        with tarfile.open(fileobj=io.BytesIO(self.uploads[-1])) as tar:
            return json.load(tar.extractfile('batch.json'))

    def test_first_verification_stops_remaining_pages_and_survives_restart(self):
        browser = Browser(['verify'])
        self.assertEqual(home.run('', browser), 2)
        self.assertEqual(len(browser.pages), 1)
        batch = self.batch()
        self.assertEqual(batch['stopped'], 'verification_required')
        self.assertEqual([p['status'] for p in batch['products']], ['verification_required', 'skipped_batch_stopped', 'skipped_batch_stopped'])
        Clock.hour = 13
        self.assertEqual(home.run('', browser), 2)
        self.assertEqual(len(browser.pages), 1)
        self.assertEqual(HomeState(home.DATA / 'home-state.json').read()['paused'], 'verification_required')

    def test_login_page_is_not_misclassified_as_captcha(self):
        browser = Browser(['login'])
        home.run('', browser)
        self.assertEqual(self.batch()['stopped'], 'login_required')
        self.assertEqual(len(browser.pages[0].navigations), 1)

    def test_browser_and_cookies_remain_across_two_slots(self):
        self.rows = self.rows[:1]
        browser = Browser(['ok', 'ok'])
        self.assertEqual(home.run('', browser), 0)
        Clock.hour = 13
        self.assertEqual(home.run('', browser), 0)
        self.assertFalse(browser.closed)
        self.assertTrue(all(p.closed for p in browser.pages))
        self.assertEqual(len(self.uploads), 2)
        self.assertEqual(browser.pages[0].navigations, [self.rows[0]['source_url']])

    def test_manual_and_scheduled_runs_share_one_slot_budget(self):
        self.rows = self.rows[:1]
        browser = Browser(['ok'])
        self.assertEqual(home.run('w001', browser), 0)
        self.assertEqual(home.run('', browser), 2)
        self.assertEqual(len(browser.pages), 1)

    def test_missing_session_stops_without_opening_a_product(self):
        browser = Browser([])
        browser.cookies = lambda: []
        home.run('', browser)
        self.assertEqual(self.batch()['opened_pages'], 0)
        self.assertEqual(self.batch()['stopped'], 'login_required')

    def test_unknown_login_and_late_captcha_never_store_prices(self):
        for scenario, status in [('unknown', 'login_unconfirmed'), ('late_verify', 'verification_required')]:
            with self.subTest(scenario=scenario):
                browser = Browser([scenario])
                dest = self.root / scenario
                rec = collect(self.rows[0], None, {'fixture-nickname'},
                              type('Args', (), {'detail_limit': 3, 'image_root': str(self.root)})(), dest, 'fixture-run', ctx=browser)
                self.assertEqual(rec['status'], status)
                self.assertNotIn('observation', rec)
                self.assertFalse((dest / 'first-screen.jpg').exists())

    def test_browser_exception_stops_and_logs_no_exception_body(self):
        browser = Browser(['exception'])
        home.run('', browser)
        self.assertEqual(len(browser.pages), 1)
        self.assertEqual(self.batch()['stopped'], 'browser_error')
        for f in self.root.rglob('*'):
            if f.is_file():
                self.assertNotIn(b'SENSITIVE_FIXTURE_NOT_FOR_LOGS', f.read_bytes())

    def test_plan_and_actual_count_are_recorded_without_cookie_values(self):
        browser = Browser(['verify'])
        home.run('', browser)
        with home.EXPERIMENTS.open() as f:
            row = next(csv.DictReader(f))
        self.assertEqual(row['开页次数'], '计划最多3；实际1')
        self.assertEqual(row['结果'], 'verification_required')
        self.assertNotIn('fixture-session', home.EXPERIMENTS.read_text())

    def test_notification_explains_relogin_without_requesting_cookie(self):
        home.run('', Browser(['login']))
        lines = '\n'.join(batch_message(self.batch(), {}))
        self.assertIn('2-login.bat', lines)
        self.assertIn('保持专用Chrome打开', lines)
        self.assertNotIn('更新服务器上的Cookie', lines)

    def test_more_than_eleven_products_never_opens_pages(self):
        self.rows = [dict(self.rows[0], watch_id=f'w{i:03}') for i in range(12)]
        browser = Browser([])
        self.assertEqual(home.run('', browser), 2)
        self.assertEqual(browser.pages, [])

    def test_login_verification_is_uploaded_for_notification(self):
        browser = Browser(['verify'])
        self.assertEqual(home.login(browser), 2)
        self.assertEqual(self.batch()['stopped'], 'verification_required')
        self.assertEqual(self.batch()['purpose'], 'login')
        self.assertIn('程序不会自动过验证', '\n'.join(batch_message(self.batch(), {})))

    def test_unconfirmed_screenshot_is_never_packaged(self):
        batch_dir = self.root / 'batch'
        (batch_dir / 'w001').mkdir(parents=True)
        (batch_dir / 'batch.json').write_text('{}')
        (batch_dir / 'w001' / 'first-screen.jpg').write_bytes(b'UNCONFIRMED_LOGIN_QR')
        (batch_dir / 'w001' / 'observation.json').write_text(json.dumps({'status': 'browser_error'}))
        (batch_dir / 'unexpected-file').write_text('NOT_FOR_UPLOAD')
        with tarfile.open(fileobj=io.BytesIO(home.pack(batch_dir, 'fixture'))) as tar:
            self.assertNotIn('w001/first-screen.jpg', tar.getnames())
            self.assertNotIn('unexpected-file', tar.getnames())

    def test_post_screenshot_navigation_error_removes_unconfirmed_file(self):
        dest = self.root / 'postshot'
        with self.assertRaises(RuntimeError):
            collect(self.rows[0], None, {'fixture-nickname'},
                    type('Args', (), {'detail_limit': 3, 'image_root': str(self.root)})(),
                    dest, 'fixture-run', ctx=Browser(['postshot_error']))
        self.assertFalse((dest / 'first-screen.jpg').exists())

    def test_bad_old_batch_does_not_starve_next_pending_upload(self):
        old, new = '20261115T040000Z', '20261116T040000Z'
        for run_id in (old, new):
            d = home.DATA / 'full' / run_id
            d.mkdir(parents=True)
            (d / 'batch.json').write_text(json.dumps({'run_id': run_id}))
        def remote(args, **kwargs):
            if args[-1] == 'upload ' + old:
                return subprocess.CompletedProcess(args, 1, b'', b'fixture failure')
            return self.remote(args, **kwargs)
        with patch('subprocess.run', side_effect=remote):
            home.upload_pending()
            home.upload_pending()
        self.assertTrue((home.DATA / 'uploaded' / new).exists())


class BudgetTest(unittest.TestCase):
    def test_beijing_slots_and_no_catchup_after_ten_minutes(self):
        self.assertEqual(scheduled_slot(datetime(2026, 11, 15, 16, 30, tzinfo=timezone.utc)), '2026-11-16 00:30')
        self.assertIsNone(scheduled_slot(datetime(2026, 11, 15, 16, 40, tzinfo=timezone.utc)))

    def test_resume_does_not_reset_attempted_slot(self):
        with tempfile.TemporaryDirectory() as d:
            state = HomeState(Path(d) / 'state.json')
            now = datetime(2026, 11, 16, 4, tzinfo=timezone.utc)
            self.assertIsNone(state.reserve(now, 11))
            state.pause('login_required')
            state.resume_after_login()
            self.assertEqual(state.reserve(now, 11), 'slot_already_attempted')

    def test_before_first_slot_cannot_borrow_yesterdays_budget(self):
        with tempfile.TemporaryDirectory() as d:
            state = HomeState(Path(d) / 'state.json')
            self.assertEqual(state.reserve(datetime(2026, 11, 15, 16, 15, tzinfo=timezone.utc), 1), 'before_first_slot')

    def test_second_owner_is_rejected_and_crash_lock_is_reusable(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with owner_lock(root / 'owner.lock'):
                self.assertTrue(running(root))
            self.assertFalse(running(root))


if __name__ == '__main__':
    unittest.main()
