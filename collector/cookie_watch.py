"""Cookie寿命观察：每次重新注入Cookie打开w008，只记登录状态、有无验证页面、耗时。

由cron每2小时调用一次。出现未登录、验证页面，或超过截止时间，就记一行并把自己的cron删掉。
不采价格、不下图、不保存页面内容。
"""
import argparse
import csv
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

from collector.run import decrypt_cookies, read_watchlist, utc
from collector.single_probe import LOGIN, VERIFY, visible_text

FIELDS = ['checked_at', 'login_state', 'verification', 'seconds', 'error_type', 'action']


def remove_cron():
    current = subprocess.run(['crontab', '-l'], capture_output=True, text=True).stdout
    kept = ''.join(line + '\n' for line in current.splitlines() if 'collector.cookie_watch' not in line)
    subprocess.run(['crontab', '-'], input=kept, text=True, check=True)


def check(args, row):
    from playwright.sync_api import sync_playwright
    cookies = decrypt_cookies(args.cookie_file)
    nicks = {unquote(c['value']) for c in cookies if c['name'] in ('dnk', 'tracknick', 'lid', '_nk_', 'lgc') and c.get('value')}
    profile = Path('/dev/shm') / ('tmall-cookie-watch-' + datetime.now(timezone.utc).strftime('%H%M%S'))
    profile.mkdir(mode=0o700)
    t0 = time.monotonic()
    state, verification = 'unknown', False
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(profile), executable_path=args.executable, headless=True,
                                                    viewport={'width': 1440, 'height': 1000}, locale='zh-CN',
                                                    timezone_id='Asia/Shanghai')
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            ctx.add_cookies(cookies + [dict(c, domain='.taobao.com') for c in cookies])
            page.goto(row['source_url'], wait_until='domcontentloaded', timeout=30000)
            while time.monotonic() - t0 < 25:
                page.wait_for_timeout(500)
                if visible_text(page, VERIFY) is not None:
                    verification = True
                    break
                if (urlsplit(page.url).hostname or '').startswith(('login.', 'passport.')):
                    state = 'not_logged_in'
                    break
                body = page.locator('body').inner_text(timeout=3000)
                if any(n in body[:1600] for n in nicks):
                    state = 'page_shows_logged_in'
                    break
                if time.monotonic() - t0 > 6 and visible_text(page, LOGIN) is not None:
                    state = 'not_logged_in'
                    break
        finally:
            ctx.close()
            subprocess.run(['rm', '-rf', str(profile)])
    return state, verification, round(time.monotonic() - t0, 2)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--until', required=True, help='UTC ISO time to stop watching')
    p.add_argument('--log', default='results/cookie-watch.csv')
    p.add_argument('--watchlist', default='data/feasibility/watchlist.csv')
    p.add_argument('--cookie-file', default='/root/.config/tmall-feasibility/taobao-cookies.enc')
    p.add_argument('--executable', default='/opt/tmall-promo-monitor/feasibility/browsers/chromium-1254/chrome-linux64/chrome')
    args = p.parse_args()
    os.umask(0o077)
    log = Path(args.log)
    new = not log.exists()
    row = {'checked_at': utc(), 'login_state': '', 'verification': '', 'seconds': '', 'error_type': '', 'action': 'continue'}
    if datetime.now(timezone.utc) >= datetime.fromisoformat(args.until):
        row['action'] = 'stopped_deadline_reached'
    else:
        try:
            wl = next(r for r in read_watchlist(args.watchlist) if r['watch_id'] == 'w008')
            state, verification, seconds = check(args, wl)
            row.update(login_state=state, verification=verification, seconds=seconds)
            if verification:
                row['action'] = 'stopped_verification'
            elif state == 'not_logged_in':
                row['action'] = 'stopped_not_logged_in'
        except Exception as exc:
            row['error_type'] = type(exc).__name__
    with log.open('a', newline='') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    if row['action'].startswith('stopped'):
        remove_cron()


if __name__ == '__main__':
    main()
