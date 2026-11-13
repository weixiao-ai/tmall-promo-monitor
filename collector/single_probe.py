"""Explicitly scoped w008 probe; never starts the batch collector or a scheduler."""
import argparse
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

from collector.extract import parse_response, result_code
from collector.run import decrypt_cookies, gate_screenshot, read_watchlist, utc, write_json


VERIFY = re.compile(r'请拖动.*滑块|拖动滑块|滑动验证|请完成.*验证|访问验证|验证失败|验证码')
LOGIN = re.compile(r'亲，请登录|密码登录|扫码登录|登录后查看')


def visible_text(page, pattern):
    for frame in page.frames:
        candidates = frame.get_by_text(pattern)
        for i in range(min(candidates.count(), 12)):
            candidate = candidates.nth(i)
            if candidate.is_visible():
                return candidate
    return None


def prices(text):
    output = {}
    for label in ('补贴后', '平台加补后', '优惠前'):
        match = re.search(re.escape(label) + r'\s*[¥￥]?\s*(\d+(?:\.\d{1,2})?)(?![\d.])', text)
        if match:
            output[label] = match.group(1)
    return output


def price_structure(page):
    # Only price labels and numeric leaves under a price/belt class. No full DOM/text.
    return page.locator('body').evaluate('''body => Array.from(body.querySelectorAll('*'))
      .filter(e => { const r=e.getBoundingClientRect();return !e.children.length&&r.width>0&&r.height>0; })
      .map(e => ({tag:e.tagName,cls:typeof e.className==='string'?e.className:'',
        text:(e.innerText||'').trim(),
        parents:[e.parentElement,e.parentElement?.parentElement,e.parentElement?.parentElement?.parentElement]
          .map(x=>typeof x?.className==='string'?x.className:'')}))
      .filter(e=>/^(补贴后|优惠前|优惠后|券后|到手价|预估到手)$/.test(e.text)||
        (e.parents.some(p=>/price|belt/i.test(p))&&/^[¥￥\\d.,\\s]+$/.test(e.text)))
      .slice(0,40)''')


def observe(page, nicknames, api_events, directory):
    started = time.monotonic()
    result = {'started_at': utc(), 'login_state': 'unknown', 'prices_yuan': {},
              'verification': False, 'nickname_visible': False, 'api_events': api_events}
    while time.monotonic() - started < 30:
        page.wait_for_timeout(250)
        if visible_text(page, VERIFY) is not None or any(
                e.get('result') == 'VERIFICATION_REQUIRED' for e in api_events):
            result.update(status='verification_required', verification=True)
            result['screenshot'] = gate_screenshot(page, directory, 'verification_required')
            break
        try:
            body = page.locator('body').inner_text(timeout=750)
        except Exception:
            continue
        # Match credentials only in memory and only against visible top-of-page text.
        header = body[:1600]
        nickname_visible = any(n in header for n in nicknames)
        login_visible = visible_text(page, LOGIN) is not None
        host = urlsplit(page.url).hostname or ''
        login_host = host.startswith(('login.', 'passport.'))
        result.update(nickname_visible=nickname_visible, prices_yuan=prices(body),
                      page_host=host if host.endswith(('.tmall.com', '.taobao.com')) else 'other')
        if login_visible or login_host:
            if time.monotonic() - started < 3:
                continue  # Allow initial rendering; verification above has no grace period.
            result.update(status='login_required', login_state='not_logged_in')
            result['screenshot'] = gate_screenshot(page, directory, 'login_required')
            break
        if nickname_visible:
            result['login_state'] = 'page_shows_logged_in'
        subsidy_label = next((label for label in ('补贴后', '平台加补后')
                              if label in result['prices_yuan']), None)
        if nickname_visible and subsidy_label and time.monotonic() - started >= 5:
            result['status'] = 'success'
            amount = result['prices_yuan'][subsidy_label]
            from_price = bool(re.search(re.escape(subsidy_label) + r'\s*[¥￥]?\s*' +
                                       re.escape(amount) + r'\s*起', body))
            result['visible_subsidy_price'] = {'label': subsidy_label, 'amount_yuan': amount,
                                               'qualifier': '起' if from_price else None,
                                               'sku_id': None, 'sku_mapping_verified': False}
            # Only the exact price text element is captured, never buyer/address regions.
            price_pattern = re.compile('^' + re.escape(subsidy_label) + r'\s*[¥￥]?\s*' +
                                       re.escape(amount) + r'\s*(?:起)?\s*$')
            loc = visible_text(page, price_pattern)
            if loc is not None:
                loc.screenshot(path=str(directory / 'subsidy-price.png'))
                result['screenshot'] = {'path': 'subsidy-price.png', 'scope': 'price_text_only'}
            break
    else:
        result['status'] = 'price_not_visible' if result['nickname_visible'] else 'login_state_unknown'
        result['price_structure'] = price_structure(page)
    result.update(ended_at=utc(), elapsed_seconds=round(time.monotonic() - started, 3))
    return result


def run(args):
    from playwright.sync_api import sync_playwright
    os.umask(0o077)
    row = read_watchlist(args.watchlist)[7]
    if row['product_id'] != '13106528311' or row['watch_id'] != 'w008':
        raise ValueError('eighth_product_mismatch')
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    dest = Path(args.output) / run_id
    dest.mkdir(parents=True)
    record = {'run_id': run_id, 'started_at': utc(), 'watch_id': row['watch_id'],
              'product_id': row['product_id'], 'watchlist_row': 8, 'source_url': row['source_url'],
              'source_url_sha256': hashlib.sha256(row['source_url'].encode()).hexdigest(),
              'scope': 'single_product_login_and_visible_price', 'attempts': [],
              'vip_status': 'unverified', 'status': 'running'}
    write_json(dest / 'result.json', record)
    try:
        cookies = decrypt_cookies(args.cookie_file)
        nicknames = {unquote(c['value']) for c in cookies
                     if c['name'] in ('dnk', 'tracknick', 'lid', '_nk_', 'lgc') and c.get('value')}
        profile = Path('/dev/shm') / ('tmall-single-probe-' + run_id)
        profile.mkdir(mode=0o700)
        record['profile'] = str(profile)
        with sync_playwright() as pw:
            context = pw.chromium.launch_persistent_context(
                str(profile), executable_path=args.executable, headless=True,
                viewport={'width': 1440, 'height': 1000}, locale='zh-CN', timezone_id='Asia/Shanghai')
            try:
                record['browser_version'] = context.browser.version
                page = context.pages[0] if context.pages else context.new_page()
                events = []

                def on_response(response):
                    parsed = urlsplit(response.url)
                    match = re.fullmatch(r'/h5/(mtop\.[a-z0-9.]*detail[a-z0-9.]*)/([0-9.]+)/?', parsed.path)
                    if parsed.hostname not in ('h5api.m.tmall.com', 'h5api.m.taobao.com') or not match:
                        return
                    event = {'api': match.group(1), 'http_status': response.status}
                    try:
                        event['result'] = result_code(parse_response(response.text()))
                    except Exception as exc:
                        event['parse_error_type'] = type(exc).__name__
                    events.append(event)

                page.on('response', on_response)
                context.add_cookies(cookies)
                scope_options = (['.tmall.com', '.taobao.com'],) if args.taobao_fallback_only else (
                    ['.tmall.com'], ['.tmall.com', '.taobao.com'])
                for attempt, scopes in enumerate(scope_options, 1):
                    if '.taobao.com' in scopes:
                        context.add_cookies([dict(c, domain='.taobao.com') for c in cookies])
                    events.clear()
                    attempt_dir = dest / ('attempt-' + str(attempt))
                    attempt_dir.mkdir()
                    navigation_error = None
                    try:
                        page.goto(row['source_url'], wait_until='commit', timeout=20000)
                    except Exception as exc:
                        navigation_error = type(exc).__name__
                    result = observe(page, nicknames, events, attempt_dir)
                    result.update(cookie_domains=scopes, navigation_error_type=navigation_error)
                    # Copy the list: the next attempt clears the listener's mutable list.
                    result['api_events'] = list(events)
                    record['attempts'].append(result)
                    record['status'] = result['status']
                    write_json(dest / 'result.json', record)
                    if result['status'] != 'login_required':
                        break
            finally:
                context.close()
    except Exception as exc:
        record.update(status='error', error_type=type(exc).__name__)
    record['ended_at'] = utc()
    write_json(dest / 'result.json', record)
    print(json.dumps({'result_path': str(dest / 'result.json'), 'status': record['status']}))
    return 0 if record['status'] == 'success' else 2


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watchlist', default='data/feasibility/watchlist.csv')
    parser.add_argument('--output', default='results/single-product')
    parser.add_argument('--cookie-file', default='/root/.config/tmall-feasibility/taobao-cookies.enc')
    parser.add_argument('--executable', required=True)
    parser.add_argument('--taobao-fallback-only', action='store_true',
                        help='Manual continuation only after an already recorded not-logged-in observation.')
    raise SystemExit(run(parser.parse_args()))
