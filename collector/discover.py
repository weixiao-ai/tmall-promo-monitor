"""Find where the first-screen all-SKU data lives on a product page (w008 only).

Saves only: where the data was found, its key skeleton (no values), and the
whitelisted extract() result. Never saves full HTML, full objects, or cookies.
"""
import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from collector.extract import extract, parse_response, result_code, skeleton
from collector.run import decrypt_cookies, read_watchlist, utc, write_json
from collector.single_probe import LOGIN, VERIFY, visible_text

FIND_JS = r'''() => {
  const hits = [];
  const seen = new Set();
  function walk(v, path, depth) {
    if (!v || typeof v !== 'object' || depth > 7 || seen.has(v)) return;
    seen.add(v);
    let keys;
    try { keys = Object.keys(v); } catch (e) { return; }  // cross-origin frames
    if (keys.includes('skuCore') || keys.includes('skuBase')) {
      hits.push({path, keys: keys.slice(0, 60)});
      return;
    }
    for (const k of keys.slice(0, 400)) {
      let c; try { c = v[k]; } catch (e) { continue; }
      if (c && typeof c === 'object') walk(c, path + '.' + k, depth + 1);
    }
  }
  for (const k of Object.keys(window)) {
    if (/^(webkit|on|chrome|document|location|navigator|performance|frames|self|parent|top|window)$/i.test(k)) continue;
    let v; try { v = window[k]; } catch (e) { continue; }
    if (v && typeof v === 'object') walk(v, 'window.' + k, 0);
  }
  const scripts = [];
  document.querySelectorAll('script').forEach((s, i) => {
    const t = s.textContent || '';
    if (t.includes('sku2info') || t.includes('skuBase')) scripts.push({index: i, length: t.length, type: s.type || ''});
  });
  return {hits, scripts};
}'''

GET_JS = r'''(path) => path.split('.').slice(1).reduce((o, k) => o && o[k], window)'''


def run(args):
    from playwright.sync_api import sync_playwright
    os.umask(0o077)
    row = read_watchlist(args.watchlist)[7]
    if row['product_id'] != '13106528311':
        raise ValueError('eighth_product_mismatch')
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    dest = Path(args.output) / run_id
    dest.mkdir(parents=True)
    record = {'run_id': run_id, 'started_at': utc(), 'product_id': row['product_id'], 'status': 'running'}
    cookies = decrypt_cookies(args.cookie_file)
    profile = Path('/dev/shm') / ('tmall-discover-' + run_id)
    profile.mkdir(mode=0o700)
    apis = []
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(profile), executable_path=args.executable, headless=True,
            viewport={'width': 1440, 'height': 1000}, locale='zh-CN', timezone_id='Asia/Shanghai')
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()

            def on_response(resp):
                u = urlsplit(resp.url)
                m = re.fullmatch(r'/h5/(mtop\.[a-z0-9.]+)/([0-9.]+)/?', u.path)
                if u.hostname in ('h5api.m.tmall.com', 'h5api.m.taobao.com') and m:
                    apis.append({'api': m.group(1), 'status': resp.status})

            page.on('response', on_response)
            ctx.add_cookies(cookies + [dict(c, domain='.taobao.com') for c in cookies])
            page.goto(row['source_url'], wait_until='domcontentloaded', timeout=30000)
            started = time.monotonic()
            gate = None
            while time.monotonic() - started < 12:
                page.wait_for_timeout(500)
                if visible_text(page, VERIFY) is not None:
                    gate = 'verification_required'
                    break
            if gate is None and visible_text(page, LOGIN) is not None:
                gate = 'login_required'
            record['gate'] = gate
            if gate:
                record['status'] = gate
            else:
                found = page.evaluate(FIND_JS)
                record['data_sources'] = found
                if found['hits']:
                    path = found['hits'][0]['path']
                    obj = page.evaluate(GET_JS, path)
                    wrapped = {'data': obj}
                    record['data_path'] = path
                    write_json(dest / 'skeleton.json', skeleton(obj))
                    write_json(dest / 'extract.json', extract(wrapped))
                    record['status'] = 'found'
                else:
                    record['status'] = 'not_found_in_window'
        finally:
            ctx.close()
    record['api_events'] = apis
    record['ended_at'] = utc()
    write_json(dest / 'result.json', record)
    print(json.dumps({'dir': str(dest), 'status': record['status']}))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--watchlist', default='data/feasibility/watchlist.csv')
    p.add_argument('--output', default='results/discover')
    p.add_argument('--cookie-file', default='/root/.config/tmall-feasibility/taobao-cookies.enc')
    p.add_argument('--executable', default='/opt/tmall-promo-monitor/feasibility/browsers/chromium-1254/chrome-linux64/chrome')
    run(p.parse_args())
