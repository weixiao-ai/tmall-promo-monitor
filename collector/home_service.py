"""单个本机进程持有Chrome；命令经私有目录传递，不开放调试端口或HTTP端口。"""
import json
import os
import re
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from collector.home_state import scheduled_slot
from collector.run import write_json


@contextmanager
def owner_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as f:
        f.seek(0)
        if os.name == 'nt':
            import msvcrt
            if path.stat().st_size == 0:
                f.write(b'0')
                f.flush()
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise RuntimeError('resident_already_running') from None
        else:
            import fcntl
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise RuntimeError('resident_already_running') from None
        try:
            yield
        finally:
            if os.name == 'nt':
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def running(root):
    try:
        with owner_lock(root / 'owner.lock'):
            return False
    except RuntimeError:
        return True


def submit(root, mode, only='', timeout=1200):
    """命令只允许人工登录和受频率限制的采集；启动本身不访问淘宝。"""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if mode not in ('login', 'run') or (only and not re.fullmatch(r'w\d+(,w\d+)*', only)):
        raise ValueError('invalid_command')
    if not running(root):
        options = {'creationflags': subprocess.CREATE_NEW_CONSOLE} if os.name == 'nt' else {'start_new_session': True}
        subprocess.Popen([sys.executable, '-m', 'collector.home', 'serve'],
                         cwd=Path(__file__).resolve().parent.parent, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
    request_id = uuid.uuid4().hex
    request = root / (request_id + '.request.json')
    response = root / (request_id + '.response.json')
    write_json(request, {'mode': mode, 'only': only, 'created': time.time()})
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if response.exists():
            result = json.loads(response.read_text(encoding='utf-8'))
            response.unlink()
            return result['code']
        time.sleep(1)
    request.unlink(missing_ok=True)
    raise TimeoutError('resident_command_timeout')


def serve(home):
    from playwright.sync_api import sync_playwright
    root = home.DATA / 'runtime'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with owner_lock(root / 'owner.lock'), sync_playwright() as pw:
        ctx = home.launch(pw)
        # 常驻一张空白页，所有商品标签都在采完后关闭。
        idle = ctx.pages[0] if ctx.pages else ctx.new_page()
        idle.goto('about:blank')
        for page in ctx.pages[1:]:
            page.close()
        last_slot = None
        last_upload = time.monotonic()
        home.say('专用Chrome已常驻。保持此窗口打开；定时采集按北京时间执行。')
        try:
            while not idle.is_closed():
                for request in sorted(root.glob('*.request.json')):
                    response = root / request.name.replace('.request.json', '.response.json')
                    try:
                        data = json.loads(request.read_text(encoding='utf-8'))
                        request.unlink()
                        if time.time() - data['created'] > 300:
                            code = 2  # 排队过久的人工请求作废，避免迟到开页。
                        elif data.get('mode') == 'login' and not data.get('only'):
                            code = home.login(ctx)
                        elif data.get('mode') == 'run' and re.fullmatch(r'(?:w\d+(?:,w\d+)*)?', data.get('only', '')):
                            code = home.run(data.get('only', ''), ctx)
                        else:
                            code = 2
                    except Exception as exc:
                        home.say('本机命令失败：' + type(exc).__name__)
                        code = 1
                    write_json(response, {'code': code})
                slot = scheduled_slot(datetime.now(timezone.utc))
                if slot and slot != last_slot:
                    last_slot = slot
                    try:
                        home.run('', ctx)
                    except Exception as exc:
                        home.say('定时采集未完成：' + type(exc).__name__)
                if time.monotonic() - last_upload >= 60:
                    home.upload_pending()
                    last_upload = time.monotonic()
                idle.wait_for_timeout(1000)
        finally:
            ctx.close()
            home.say('专用Chrome已停止；下次启动可能需要本人重新登录。')
