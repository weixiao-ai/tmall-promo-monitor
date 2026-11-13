"""家里的Windows电脑上跑采集：用本机Chrome的一个专用资料夹（在里面登录过淘宝），按服务器上的清单逐个采，采完传回服务器。

用法（在安装目录里，由几个.bat调用）：
- setup：生成连服务器用的密钥、建三个每日定时任务、关掉接电源时的睡眠
- login：用普通Chrome打开专用资料夹，到淘宝扫码登录（不经过采集程序）
- check：测一下能不能连上服务器
- run：采一轮并上传；--only w001 只采指定商品（试采用）

不复制、不保存Cookie：登录状态留在专用资料夹里，和平常用浏览器一样。
遇到登录页或验证页就停下，不绕过；结果照样上传，服务器会发飞书通知。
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

HOME = Path(__file__).resolve().parent.parent  # 安装目录
DATA = HOME / 'data'
PROFILE = HOME / 'chrome-profile'
LOG = HOME / 'logs' / 'run.log'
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
        raise RuntimeError(f'服务器返回错误（{r.returncode}）：' + r.stderr.decode('utf-8', 'replace').strip()[-300:])
    return r.stdout


def setup():
    KEY.parent.mkdir(exist_ok=True)
    if not KEY.exists():
        subprocess.run(['ssh-keygen', '-t', 'ed25519', '-N', '', '-C', 'tmall-home', '-f', str(KEY)], check=True,
                       capture_output=True)
    run_bat = HOME / 'run.bat'
    for t in SLOTS:
        name = 'TmallMonitor-' + t.replace(':', '')
        subprocess.run(['schtasks', '/Create', '/F', '/SC', 'DAILY', '/ST', t, '/TN', name, '/TR', f'"{run_bat}"'],
                       check=True, capture_output=True)
    for opt in ('standby-timeout-ac', 'hibernate-timeout-ac'):
        subprocess.run(['powercfg', '/change', opt, '0'], capture_output=True)
    print('\n已完成：每天 ' + '、'.join(SLOTS) + ' 自动采集，接电源时不再自动睡眠。')
    print('\n请把下面这一整行发给Claude（这是公钥，可以公开，不是密码）：\n')
    print(KEY.with_suffix('.pub').read_text().strip())
    print()


def launch(pw):
    """采集和登录用同一种方式打开Chrome。登录必须在这里做：Mac上普通方式打开的Chrome用钥匙串加密Cookie，这里读不出来。"""
    return pw.chromium.launch_persistent_context(str(PROFILE), channel='chrome', headless=False,
                                                 viewport={'width': 1440, 'height': 1000}, locale='zh-CN',
                                                 timezone_id='Asia/Shanghai')


def login():
    from playwright.sync_api import sync_playwright
    PROFILE.mkdir(exist_ok=True)
    print('正在打开专用的Chrome窗口。请用手机淘宝扫码，登录88VIP账号。登录成功后窗口会自动关闭，最多等10分钟。')
    with sync_playwright() as pw:
        ctx = launch(pw)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto('https://login.taobao.com/member/login.jhtml', timeout=30000)
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                nick = next((unquote(c['value']) for c in ctx.cookies() if c['name'] in NICK and c.get('value')), None)
                if nick and any(c['name'] == 'cookie2' for c in ctx.cookies()):
                    page.wait_for_timeout(3000)  # 让淘宝把登录信息写完
                    print(f'登录成功：{nick}')
                    return
                page.wait_for_timeout(2000)
            print('10分钟内没有登录成功，请重新运行一次。')
        finally:
            ctx.close()


def check():
    rows = json.loads(ssh('watchlist', timeout=60))
    print(f'服务器连接正常，清单里有 {len(rows)} 个在监测的商品。')


def pack(batch_dir, run_id):
    """把这一轮的结果和服务器上还没有的图片打成一个包。"""
    obs = []
    for f in sorted(batch_dir.glob('w*/observation.json')):
        r = json.loads(f.read_text(encoding='utf-8'))
        obs.extend(i for i in (r.get('observation') or {}).get('images', []) if i.get('status') == 'ok')
    shas = sorted({i['sha256'] for i in obs})
    missing = set(ssh('missing', '\n'.join(shas).encode(), timeout=120).decode().split()) if shas else set()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as tar:
        for f in sorted(batch_dir.rglob('*')):
            if f.is_file() and not f.name.endswith('.tmp'):
                tar.add(f, arcname=f.relative_to(batch_dir).as_posix())
        for i in obs:
            if i['sha256'] in missing:
                p = DATA / i['server_relative_path'].replace('\\', '/')
                tar.add(p, arcname='images/' + p.relative_to(DATA / 'images').as_posix())
                missing.discard(i['sha256'])
    return buf.getvalue()


def run(only):
    from playwright.sync_api import sync_playwright
    from collector.collect_once import collect
    from collector.run import utc, write_json
    rows = json.loads(ssh('watchlist', timeout=60))
    if only:
        rows = [r for r in rows if r['watch_id'] in only.split(',')]
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    batch_dir = DATA / 'full' / run_id
    args = argparse.Namespace(image_root=str(DATA), detail_limit=3)
    batch = {'run_id': run_id, 'started_at': utc(), 'source': 'home', 'products': []}
    stopped = None
    say(f'开始采集 {run_id}，共 {len(rows)} 个商品')
    with sync_playwright() as pw:
        # 有界面的Chrome，用登录过淘宝的专用资料夹；整轮共用，淘宝刷新的Cookie自然留在资料夹里
        ctx = launch(pw)
        try:
            nicks = {unquote(c['value']) for c in ctx.cookies() if c['name'] in NICK and c.get('value')}
            if not nicks:  # 资料夹里没有登录信息，不去开商品页
                stopped = 'login_required'
            for i, row in enumerate(rows):
                if stopped:
                    batch['products'].append({'watch_id': row['watch_id'], 'status': 'skipped_batch_stopped'})
                    continue
                if i:
                    time.sleep(random.uniform(8, 15))
                try:
                    rec = collect(row, None, nicks, args, batch_dir / row['watch_id'], run_id, ctx=ctx)
                except Exception as exc:
                    rec = {'watch_id': row['watch_id'], 'status': 'error', 'error_type': type(exc).__name__}
                batch['products'].append({k: rec.get(k) for k in ('watch_id', 'product_id', 'status', 'login_state',
                                                                 'page_seconds', 'image_seconds', 'images_failed',
                                                                 'error_type')})
                say(f"{row['watch_id']} {rec['status']}")
                if rec['status'] in ('verification_required', 'login_required'):
                    stopped = rec['status']
        finally:
            ctx.close()
    batch.update(ended_at=utc(), stopped=stopped)
    write_json(batch_dir / 'batch.json', batch)
    for attempt in range(3):  # 家里网络偶尔抖动，隔一分钟再传
        try:
            ssh('upload ' + run_id, pack(batch_dir, run_id))
            say('已上传到服务器' + (f'，这一轮中断：{stopped}' if stopped else ''))
            return 0
        except Exception as exc:
            say(f'上传失败：{exc}')
            time.sleep(60)
    return 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['setup', 'login', 'check', 'run'])
    p.add_argument('--only', default='', help='只采这些watch_id，逗号分隔')
    a = p.parse_args()
    if a.only and not re.fullmatch(r'w\d+(,w\d+)*', a.only):
        raise SystemExit('--only 的格式是 w001,w002')
    try:
        if a.mode == 'setup':
            setup()
        elif a.mode == 'login':
            login()
        elif a.mode == 'check':
            check()
        else:
            sys.exit(run(a.only))
    except Exception as exc:
        say(f'出错：{type(exc).__name__}：{exc}')
        sys.exit(1)


if __name__ == '__main__':
    main()
