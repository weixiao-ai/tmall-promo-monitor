"""家里的Windows电脑上跑采集：用本机Chrome的一个专用资料夹（在里面登录过淘宝），按服务器上的清单逐个采，采完传回服务器。

用法（在安装目录里，由几个.bat调用）：
- setup：生成连服务器用的密钥、建三个每日定时任务、关掉接电源时的睡眠
- login：通知常驻Chrome打开一次登录页，由本人扫码
- check：测一下能不能连上服务器
- run：采一轮并上传；--only w001 只采指定商品（试采用）

不复制、不保存Cookie：登录状态留在专用资料夹里，和平常用浏览器一样。
serve常驻进程保持Chrome打开，按北京时间定时采集。遇到拦截暂停，必须本人处理后恢复。
"""
import argparse
import io
import json
import os
import random
import re
import subprocess
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from collector.home_state import ExperimentLog, HomeState, STOP_STATES, current_slot

HOME = Path(__file__).resolve().parent.parent  # 安装目录
DATA = HOME / 'data'
PROFILE = HOME / 'chrome-profile'
LOG = HOME / 'logs' / 'run.log'
EXPERIMENTS = HOME / 'docs' / 'tickets' / '02-experiments.csv'
KEY = Path(os.environ.get('TMALL_HOME_KEY') or Path.home() / '.ssh' / 'tmall_monitor')  # 放在用户目录：Windows的ssh要求私钥文件只有本人能读
SERVER = 'root@8.159.157.142'
SLOTS = ('00:30', '12:00', '20:30')
NICK = ('dnk', 'tracknick', 'lid', '_nk_', 'lgc')


def say(msg):
    line = f"{datetime.now().strftime('%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as f:
        f.write(line + '\n')


def ssh(command, data=b'', timeout=600):
    """所有和服务器的往来都走这一个受限密钥，服务器那边只允许调用接收程序。"""
    r = subprocess.run(['ssh', '-i', str(KEY), '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new',
                        '-o', 'ConnectTimeout=20', SERVER, command], input=data, capture_output=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f'ssh_exit_{r.returncode}')
    return r.stdout


def setup():
    KEY.parent.mkdir(exist_ok=True)
    if not KEY.exists():
        subprocess.run(['ssh-keygen', '-t', 'ed25519', '-N', '', '-C', 'tmall-home', '-f', str(KEY)], check=True,
                       capture_output=True)
    run_bat = HOME / 'run.bat'
    subprocess.run(['schtasks', '/Create', '/F', '/SC', 'ONLOGON', '/IT', '/TN', 'TmallMonitor-Resident',
                    '/TR', f'"{run_bat}"'], check=True, capture_output=True)
    settings_script = (
        "$ErrorActionPreference='Stop'; "
        "$settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew; "
        "Set-ScheduledTask -TaskName 'TmallMonitor-Resident' -Settings $settings | Out-Null; "
        "if ((Get-ScheduledTask -TaskName 'TmallMonitor-Resident').Settings.ExecutionTimeLimit -ne 'PT0S') { exit 1 }")
    subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', settings_script],
                   check=True, capture_output=True)
    # 新常驻任务创建成功后，移除旧的逐轮启动任务，避免两个调度器。
    for t in SLOTS:
        name = 'TmallMonitor-' + t.replace(':', '')
        subprocess.run(['schtasks', '/Delete', '/F', '/TN', name], capture_output=True)
    for opt in ('standby-timeout-ac', 'hibernate-timeout-ac'):
        subprocess.run(['powercfg', '/change', opt, '0'], capture_output=True)
    print('\n已完成：登录Windows后启动常驻程序，每天北京时间 ' + '、'.join(SLOTS) + ' 自动采集。')
    print('\n请把下面这一整行发给Claude（这是公钥，可以公开，不是密码）：\n')
    print(KEY.with_suffix('.pub').read_text().strip())
    print()


def launch(pw):
    """采集和登录用同一种方式打开Chrome。登录必须在这里做：Mac上普通方式打开的Chrome用钥匙串加密Cookie，这里读不出来。"""
    return pw.chromium.launch_persistent_context(str(PROFILE), channel='chrome', headless=False,
                                                 viewport={'width': 1440, 'height': 1000}, locale='zh-CN',
                                                 timezone_id='Asia/Shanghai')


def login(ctx):
    """仅显式的人工命令可开登录页；不靠旧昵称Cookie提前宣告成功。"""
    from urllib.parse import urlsplit
    from collector.collect_once import verification_gate
    from collector.single_probe import visible_text, LOGIN
    state = HomeState(DATA / 'home-state.json')
    log = ExperimentLog(EXPERIMENTS)
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    entry = log.plan(run_id, 1, '用户主动扫码登录')
    say('计划打开1个登录页；请用88VIP账号扫码。遇到安全验证立即停止，不自动处理。')
    page, opened, result = None, 0, 'login_required'
    try:
        page = ctx.new_page()
        opened = 1
        page.goto('https://login.taobao.com/member/login.jhtml', wait_until='domcontentloaded', timeout=30000)
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            if verification_gate(page):
                result = 'verification_required'
                break
            host = urlsplit(page.url).hostname or ''
            on_product_site = host in ('www.taobao.com', 'www.tmall.com', 'detail.tmall.com', 'item.taobao.com')
            cookies = ctx.cookies()
            names = {c['name'] for c in cookies if c.get('value')}
            nicknames = {unquote(c['value']) for c in cookies if c['name'] in NICK and c.get('value')}
            body = page.locator('body').inner_text(timeout=3000)
            if (on_product_site and {'cookie2', 'unb'} <= names and any(n in body[:1600] for n in nicknames)
                    and not visible_text(page, LOGIN)):
                result = 'logged_in'
                state.resume_after_login()
                say('登录已完成，Chrome保持打开。已尝试过的轮次不会自动重试。')
                return 0
            page.wait_for_timeout(1000)
        state.pause(result)
        say('登录未完成，采集保持暂停。请在专用Chrome中由本人处理，之后再运行2-login.bat。')
        return 2
    except Exception:
        result = 'browser_error'
        state.pause(result)
        raise
    finally:
        if page is not None and not page.is_closed():
            page.close()
        log.finish(entry, opened, result)
        if result != 'logged_in':
            from collector.run import utc, write_json
            write_json(DATA / 'full' / run_id / 'batch.json', {
                'run_id': run_id, 'source': 'home', 'purpose': 'login', 'started_at': utc(), 'ended_at': utc(),
                'products': [], 'stopped': result, 'planned_pages': 1, 'opened_pages': opened})
            upload_pending()


def check():
    rows = json.loads(ssh('watchlist', timeout=60))
    print(f'服务器连接正常，清单里有 {len(rows)} 个在监测的商品。')


def pack(batch_dir, run_id):
    """把这一轮的结果和服务器上还没有的图片打成一个包。"""
    obs = []
    files = [batch_dir / 'batch.json']
    for f in sorted(batch_dir.glob('w*/observation.json')):
        r = json.loads(f.read_text(encoding='utf-8'))
        files.append(f)
        screenshot = f.parent / 'first-screen.jpg'
        if (r.get('status') in ('complete', 'partial') and r.get('login_state') == 'page_shows_logged_in'
                and (r.get('screenshot') or {}).get('path') == 'first-screen.jpg' and screenshot.is_file()):
            files.append(screenshot)
        obs.extend(i for i in (r.get('observation') or {}).get('images', []) if i.get('status') == 'ok')
    shas = sorted({i['sha256'] for i in obs})
    missing = set(ssh('missing', '\n'.join(shas).encode(), timeout=120).decode().split()) if shas else set()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as tar:
        for f in files:
            tar.add(f, arcname=f.relative_to(batch_dir).as_posix())
        for i in obs:
            if i['sha256'] in missing:
                p = DATA / i['server_relative_path'].replace('\\', '/')
                tar.add(p, arcname='images/' + p.relative_to(DATA / 'images').as_posix())
                missing.discard(i['sha256'])
    return buf.getvalue()


def upload_pending(limit=1):
    """断网上传重试只读本地结果，不重新打开商品页。"""
    from collector.run import write_json
    sent = DATA / 'uploaded'
    cursor_file = sent / '.retry-cursor'
    cursor = cursor_file.read_text().strip() if cursor_file.exists() else ''
    pending = [d for d in sorted((DATA / 'full').glob('*'))
               if (d / 'batch.json').is_file() and not (sent / d.name).exists()]
    # 失败批次轮转，避免最早的坏包永远占据重传机会。
    pending = [d for d in pending if d.name > cursor] + [d for d in pending if d.name <= cursor]
    attempted = 0
    for batch_dir in pending:
        if attempted >= limit:
            break
        attempted += 1
        sent.mkdir(parents=True, exist_ok=True)
        cursor_file.write_text(batch_dir.name)
        try:
            ssh('upload ' + batch_dir.name, pack(batch_dir, batch_dir.name), timeout=180)
            write_json(sent / batch_dir.name, {'uploaded': True})
            say('已上传到服务器：' + batch_dir.name)
        except Exception as exc:
            say('上传待重试：' + type(exc).__name__)


def run(only, ctx):
    from collector.collect_once import collect
    from collector.run import utc, write_json
    rows = json.loads(ssh('watchlist', timeout=60))
    if only:
        rows = [r for r in rows if r['watch_id'] in only.split(',')]
    # 远端清单属于输入：导航前校验，保留原链接的全部参数。
    from urllib.parse import parse_qs, urlsplit
    for row in rows:
        u = urlsplit(row['source_url'])
        if (u.scheme != 'https' or u.hostname not in ('detail.tmall.com', 'item.taobao.com')
                or not re.fullmatch(r'w\d{1,4}', row['watch_id'])
                or parse_qs(u.query).get('id') != [row['product_id']]):
            raise ValueError('invalid_watchlist')
    if len({r['watch_id'] for r in rows}) != len(rows):
        raise ValueError('duplicate_watch_id')
    now = datetime.now(timezone.utc)
    state = HomeState(DATA / 'home-state.json')
    refused = state.reserve(now, len(rows))
    if refused:
        say('本轮不开页面：' + refused + '。暂停时请先运行2-login.bat；同一时段不能反复试采。')
        return 2
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    batch_dir = DATA / 'full' / run_id
    args = argparse.Namespace(image_root=str(DATA), detail_limit=3)
    batch = {'run_id': run_id, 'started_at': utc(), 'source': 'home', 'products': [],
             'slot': current_slot(now), 'planned_pages': len(rows), 'opened_pages': 0}
    stopped = None
    log = ExperimentLog(EXPERIMENTS)
    entry = log.plan(run_id, len(rows))
    say(f'计划 {run_id} 最多打开{len(rows)}个商品页，间隔8至15秒；首次拦截即停。')
    changed = set()
    try:
        values = ctx.cookies()
        before = {(c['name'], c.get('domain'), c.get('path')): c['value'] for c in values}
        nicks = {unquote(c['value']) for c in values if c['name'] in NICK and c.get('value')}
        if not nicks or not {'cookie2', 'unb'} <= {c['name'] for c in values if c.get('value')}:
            stopped = 'login_required'
        for i, row in enumerate(rows):
            if stopped:
                batch['products'].append({'watch_id': row['watch_id'], 'status': 'skipped_batch_stopped'})
                continue
            if i:
                time.sleep(random.uniform(8, 15))
            # 每个商品只准一次导航，collect不会重试。
            batch['opened_pages'] += 1
            try:
                rec = collect(row, None, nicks, args, batch_dir / row['watch_id'], run_id, ctx=ctx)
            except Exception as exc:
                rec = {'watch_id': row['watch_id'], 'status': 'browser_error', 'error_type': type(exc).__name__}
            batch['products'].append({k: rec.get(k) for k in ('watch_id', 'product_id', 'status', 'login_state',
                                                             'page_seconds', 'image_seconds', 'images_failed', 'error_type')})
            say(f"{row['watch_id']} {rec['status']}")
            if rec['status'] in STOP_STATES:
                stopped = rec['status']
    except Exception as exc:
        stopped = 'browser_error'
        batch['error_type'] = type(exc).__name__
        present = {p['watch_id'] for p in batch['products']}
        batch['products'].extend({'watch_id': r['watch_id'], 'status': 'skipped_batch_stopped'}
                                 for r in rows if r['watch_id'] not in present)
    finally:
        if stopped:
            state.pause(stopped)
        try:
            after = {(c['name'], c.get('domain'), c.get('path')): c['value'] for c in ctx.cookies()}
            changed = {key[0] for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
        except Exception:
            pass  # 浏览器已关闭时无法读取，不能据此声称Cookie未变化。
        log.finish(entry, batch['opened_pages'], stopped or 'completed', changed)
    batch.update(ended_at=utc(), stopped=stopped)
    write_json(batch_dir / 'batch.json', batch)
    for attempt in range(3):  # 家里网络偶尔抖动，隔一分钟再传
        try:
            ssh('upload ' + run_id, pack(batch_dir, run_id))
            write_json(DATA / 'uploaded' / run_id, {'uploaded': True})
            say('已上传到服务器' + (f'，这一轮中断：{stopped}' if stopped else ''))
            return 2 if stopped else 0
        except Exception as exc:
            say('上传失败，结果已保留：' + type(exc).__name__)
            if attempt < 2:
                time.sleep(60)
    return 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['setup', 'login', 'check', 'run', 'serve'])
    p.add_argument('--only', default='', help='只采这些watch_id，逗号分隔')
    a = p.parse_args()
    if a.only and not re.fullmatch(r'w\d+(,w\d+)*', a.only):
        raise SystemExit('--only 的格式是 w001,w002')
    try:
        os.umask(0o077)
        if a.mode == 'setup':
            setup()
        elif a.mode == 'check':
            check()
        elif a.mode == 'serve':
            from collector.home_service import serve
            serve(sys.modules[__name__])
        else:
            from collector.home_service import submit
            say('正在联系常驻程序；日志见logs/run.log，请保留专用Chrome窗口。')
            sys.exit(submit(DATA / 'runtime', a.mode, a.only))
    except Exception as exc:
        say(f'出错：{type(exc).__name__}。详情请检查安装和网络；不输出可能含凭据的异常正文。')
        sys.exit(1)


if __name__ == '__main__':
    main()
