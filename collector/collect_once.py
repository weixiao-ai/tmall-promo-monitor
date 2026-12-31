"""按清单采商品（默认全部，逐个串行）：全部规格价格、优惠、活动横幅、四类图片原图。

数据来源（2026-11-13在w008上实测）：
- 首屏数据 window.__ICE_APP_CONTEXT__.loaderData.home.data.res，结构和 pcdetail.data.adjust 的 data 相同，
  打开页面就带全部规格的价格，不用切换规格。
- 详情页图片来自页面自己发出的 mtop.taobao.detail.getdesc 响应，只取图片链接。

只保存白名单字段。不保存完整页面数据、收货地址（deliveryVO、getaddresslist）、
账号专属提示（如消费券待使用横条）和Cookie。遇到登录页或验证页立即停止。
"""
import argparse
import hashlib
import json
import os
import random
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

from collector.extract import image_url
from collector.run import archive_image, decrypt_cookies, read_watchlist, utc, write_json
from collector.single_probe import LOGIN, VERIFY, prices, visible_text

DATA_JS = '() => window.__ICE_APP_CONTEXT__?.loaderData?.home?.data?.res || null'
PROMO_TYPES = {'DAILY_COUPON': '优惠', 'ACTIVITIES': '活动'}


def fen(text):
    if type(text) is int and text >= 0:
        return text
    return int(text) if isinstance(text, str) and text.isdigit() else None


def ms_to_iso(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat(timespec='seconds')
    except (TypeError, ValueError):
        return None


def price_view(p):
    if not isinstance(p, dict):
        return None
    return {'label': p.get('priceTitle'), 'fen': fen(p.get('priceMoney')),
            'text': p.get('priceText'), 'qualifier': p.get('priceDesc') or None}


def parse(res, desc_text, detail_limit):
    """Whitelist the first-screen data into one observation."""
    c = res.get('componentsVO') or {}
    out = {'item': {'item_id': (res.get('item') or {}).get('itemId'),
                    'title': ((c.get('titleVO') or {}).get('title') or {}).get('title'),
                    'sales_text': (c.get('titleVO') or {}).get('salesDesc')},
           'shop': {k: (res.get('seller') or {}).get(k) for k in ('shopId', 'sellerId', 'shopName', 'sellerType')}}
    names, images = {}, []
    for prop in (res.get('skuBase') or {}).get('props') or []:
        for v in prop.get('values') or []:
            names[f"{prop.get('pid')}:{v.get('vid')}"] = (v.get('name'), image_url(v.get('image')))
    info = (res.get('skuCore') or {}).get('sku2info') or {}
    skus = []
    for d in (res.get('skuBase') or {}).get('skus') or []:
        sid = str(d.get('skuId'))
        row = info.get(sid) or {}
        # propPath可能有多层规格，如"1627207:111;122216431:222"，名字按层拼起来，图取第一个有图的层
        parts = [names.get(x, (None, None)) for x in str(d.get('propPath') or '').split(';') if x]
        name = ' / '.join(n for n, _ in parts if n) or None
        img = next((i for _, i in parts if i), None)
        skus.append({'sku_id': sid, 'name': name, 'prop_path': d.get('propPath'),
                     'price': price_view(row.get('price')), 'sub_price': price_view(row.get('subPrice')),
                     'stock_text': row.get('quantityText'), 'limit': row.get('limit')})
        if img:
            images.append({'role': 'sku', 'position': 1, 'sku_id': sid, 'source_url': img})
    out['skus'] = skus
    pv = c.get('priceVO') or {}
    out['page_price'] = {'price': price_view(pv.get('price')), 'extra_price': price_view(pv.get('extraPrice'))}
    belt = pv.get('mainBelt') or {}
    right = belt.get('rightBelt') or {}
    out['campaign_belt'] = {'start': ms_to_iso(right.get('startTime')), 'end': ms_to_iso(right.get('endTime')),
                            'countdown': right.get('countdown')}
    for pos, key in enumerate(('priceBeltImg', 'logo'), 1):
        url = image_url(belt.get(key))
        if url:
            images.append({'role': 'banner', 'position': pos, 'sku_id': None, 'source_url': url,
                           'note': 'price_belt' if key == 'priceBeltImg' else 'belt_logo'})
    promos = []
    for group in (c.get('extensionInfoVO') or {}).get('infos') or []:
        # 不同商品的分组type不一样（OLAY是DAILY_COUPON，鬼塚虎不是），按type或标题认
        if group.get('type') not in PROMO_TYPES and group.get('title') not in ('优惠', '活动', '促销'):
            continue
        for item in group.get('items') or []:
            for text in item.get('text') or []:
                promos.append({'source_type': group.get('type'), 'group_title': group.get('title'), 'text': text,
                               'sku_scope': 'product', 'state': 'unknown', 'included_in_displayed_price': 'unknown'})
    for b in (c.get('promotionBannerVO') or {}).get('promotionBannerVOList') or []:
        if b.get('promotionTitle'):  # 如「首单礼金店铺新客专享」，金额在横幅图上
            promos.append({'source_type': 'PROMOTION_BANNER', 'group_title': '优惠横幅', 'text': b['promotionTitle'],
                           'sku_scope': 'product', 'state': 'unknown', 'included_in_displayed_price': 'unknown'})
    for pr in promos:
        # 新客、首单这类只有当前账号是这家店新客时才有，换账号可能就没有
        pr['account_specific'] = bool(re.search(r'新客|首单|新人', pr['text']))
    out['promos'] = promos
    rank = c.get('rankEndorsePcDetailVO') or {}
    out['rank'] = {k: rank.get(k) for k in ('rankBizName', 'rankTypeName', 'rankName', 'rankNumber')} if rank else None
    endorse = (c.get('itemEndorseVO') or {}).get('endorseList') or []
    out['endorse'] = [{'type': e.get('type'), 'text': e.get('textList')} for e in endorse]
    for pos, url in enumerate(((c.get('headImageVO') or {}).get('images') or []), 1):
        if image_url(url):
            images.append({'role': 'gallery', 'position': pos, 'sku_id': None, 'source_url': image_url(url)})
    detail = []
    for raw in re.findall(r'(?:https:)?//img\.alicdn\.com/[^"\s\\<>]+?\.(?:jpg|jpeg|png|gif|webp)', desc_text or '', re.I):
        url = image_url(raw)
        if url and url not in detail:
            detail.append(url)
    out['detail_image_total'] = len(detail)
    for pos, url in enumerate(detail[:detail_limit], 1):
        images.append({'role': 'detail', 'position': pos, 'sku_id': None, 'source_url': url})
    out['images'] = images
    return out


COUPON_ROWS_JS = r"""() => {
  // 价格区下面的优惠行：每行一个「已享受:」或「可再享:」标签，后面是一个个优惠
  const rows = [];
  for (const lab of document.querySelectorAll('[class*="enjoyedLabel"]')) {
    const label = (lab.innerText || '').replace(/[:：\s]/g, '');
    const row = lab.parentElement;
    const items = [];
    for (const el of row.children) {
      if (el === lab) continue;
      for (const t of (el.innerText || '').split('\n')) { const x = t.trim(); if (x && !items.includes(x)) items.push(x); }
    }
    if (label) rows.push({label, items});
  }
  return rows;
}"""


MASK_JS = r"""(nicks) => {
  // 截图前把账号相关的地方模糊掉：昵称、收货地址、账号专属的消费券提示
  const hit = t => nicks.some(n => n && t.includes(n)) || /消费券待使用|待使用，请尽快/.test(t) || /\S+\s*至\s*\S+(省|市|区|县)/.test(t);
  let n = 0;
  for (const el of document.querySelectorAll('body *')) {
    if (el.children.length > 3) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height || r.height > 90 || r.top > 1100) continue;
    if (hit(el.innerText || '')) { el.style.filter = 'blur(9px)'; n++; }
  }
  return n;
}"""


def verification_gate(page):
    """明确的挑战组件或提示；普通登录页上的“获取验证码”不算挑战。"""
    for frame in page.frames:
        for selector in ('#nocaptcha', '.nc-container', 'iframe[src*="captcha"]', 'iframe[src*="punish"]'):
            nodes = frame.locator(selector)
            for i in range(min(nodes.count(), 10)):
                if nodes.nth(i).is_visible():
                    return True
    return visible_text(page, re.compile(r'请拖动.*滑块|拖动滑块|滑动验证|请完成.*验证|访问验证|验证失败|请输入验证码|安全验证')) is not None


def page_gate(page):
    host = urlsplit(page.url).hostname or ''
    if host.startswith(('login.', 'passport.')) and host.endswith(('.taobao.com', '.tmall.com')):
        return 'login_required'
    if verification_gate(page):
        return 'verification_required'
    if visible_text(page, LOGIN) is not None:
        return 'login_required'
    return None


def first_screen(page, nicks, dest):
    """首屏截图（主图、价格、优惠区），按用户要求不打码，存JPEG。"""
    try:
        page.evaluate('window.scrollTo(0, 0)')
        # 2026-11-13用户要求首屏截图不打码（MASK_JS保留，要恢复打码就重新调用它）
        masked = 0
        page.wait_for_timeout(300)
        page.screenshot(path=str(dest / 'first-screen.jpg'), type='jpeg', quality=72, full_page=False)
        return {'path': 'first-screen.jpg', 'masked_elements': masked}
    except Exception as exc:
        return {'error_type': type(exc).__name__}


COUNTDOWN = re.compile(r'(.+?)\s*\d{1,2}:\d{2}(?::\d{2})?')


def strip_countdown(text):
    m = COUNTDOWN.fullmatch(text)
    return m.group(1) if m else text


def base_props(res):
    """详情页「参数信息」（功效、备案号、净含量……），按页面顺序。"""
    for info in ((res.get('componentsVO') or {}).get('extensionInfoVO') or {}).get('infos') or []:
        if info.get('type') == 'BASE_PROPS':
            return [{'title': i['title'], 'value': ' '.join(i['text'])} for i in info['items']]
    return None


def build_observation(res, desc_text, body, coupon_rows, detail_limit):
    """首屏数据加页面文字、优惠行，组装成一条观察。Playwright采集和Chrome扩展上传（collector/ingest.py）共用。"""
    obs = parse(res, desc_text, detail_limit)
    extra = (obs['page_price'].get('extra_price') or {})
    label = extra.get('label') or ''
    # 价格标签各商品不同（平台加补后、店铺优惠后……），按数据里的标签去页面文字里找
    m = re.search(re.escape(label) + r'\s*[¥￥]?\s*(\d+(?:\.\d{1,2})?)(?![\d.])', body) if label else None
    dom_after = m.group(1) if m else None
    obs['dom_visible_prices'] = dict(prices(body), **({label: dom_after} if dom_after else {}))
    obs['parser_version'] = 3  # 3：优惠按分组标题识别、含优惠横幅，并以页面上已享受、可再享两行为准
    obs['dom_check'] = {'label': extra.get('label'), 'data_text': extra.get('text'), 'dom_text': dom_after,
                        'match': dom_after == extra.get('text') if dom_after else None}
    # 页面价格下面的「已享受:」「可再享:」两行，按页面上看到的原样记录（当前默认选中的规格）。
    # 这两行的内容不一定都在上面解析的数据组件里（淡斑小白瓶的满200减25、官方立减就不在），以页面为准。
    # 红包后面会带剩余时间，如「17元红包21:38」，有时还另有一条不带的。剩余时间每次都不一样，会被误判成新优惠，一律去掉
    for row_ in coupon_rows:
        row_['items'] = list(dict.fromkeys(strip_countdown(t) for t in row_['items']))
    obs['page_coupon_rows'] = coupon_rows
    props = base_props(res)
    if props is not None:  # 页面这次没下发参数信息就不记，免得和下一轮比出整组参数增减
        obs['props'] = props
    have = {pr['text']: pr for pr in obs['promos']}
    for row_ in coupon_rows:
        state = {'已享受': 'applied', '可再享': 'available'}.get(row_['label'], 'unknown')
        for text in row_['items']:
            pr = have.get(text)
            if not pr:
                pr = {'source_type': 'PAGE_COUPON_ROW', 'group_title': row_['label'], 'text': text,
                      'sku_scope': 'selected_sku', 'included_in_displayed_price': 'unknown',
                      'account_specific': bool(re.search(r'新客|首单|新人', text))}
                obs['promos'].append(pr)
                have[text] = pr
            pr['state'] = state
    return obs


def collect(row, cookies, nicks, args, dest, run_id, ctx=None):
    """Collect one watchlist row into dest/observation.json; returns the record.

    ctx为空时（服务器）每个商品新开一个浏览器并注入Cookie；
    家用电脑传入整轮共用、已经登录的Chrome，每个商品开一个新标签页，不注入Cookie。
    """
    dest.mkdir(parents=True)
    rec = {'run_id': run_id, 'watch_id': row['watch_id'], 'product_id': row['product_id'],
           'source_url_sha256': hashlib.sha256(row['source_url'].encode()).hexdigest(),
           'started_at': utc(), 'status': 'running', 'vip_status': 'unverified'}
    desc = {}
    t0 = time.monotonic()

    def visit(page):
        navigation_gate = None

        def on_navigation(frame):
            nonlocal navigation_gate
            if frame == page.main_frame:
                host = urlsplit(frame.url).hostname or ''
                if host.startswith(('login.', 'passport.')) and host.endswith(('.taobao.com', '.tmall.com')):
                    navigation_gate = 'login_required'

        def gate_now():
            return navigation_gate or page_gate(page)

        def on_response(resp):
            if '/h5/mtop.taobao.detail.getdesc/' in resp.url:
                try:
                    desc['text'] = resp.text()
                except Exception as exc:
                    desc['error'] = type(exc).__name__

        page.on('response', on_response)
        page.on('framenavigated', on_navigation)
        page.goto(row['source_url'], wait_until='domcontentloaded', timeout=30000)
        res, gate = None, None
        while time.monotonic() - t0 < 25:
            gate = gate_now()
            if gate:
                break
            try:
                res = page.evaluate(DATA_JS)
            except Exception:
                res = None  # 页面正在跳转，下一圈再读
            if res:
                break
            page.wait_for_timeout(500)
        # 页头（昵称、登录提示）比商品数据加载得晚：最多再等8秒，看到昵称或登录提示再下结论
        body, login = '', 'unknown'
        deadline = time.monotonic() + 8
        while not gate:
            gate = gate_now()
            if gate:
                break
            body = page.locator('body').inner_text(timeout=5000)
            if any(n in body[:1600] for n in nicks):
                login = 'page_shows_logged_in'
                break
            if visible_text(page, LOGIN) is not None:
                login = 'not_logged_in'
                break
            if time.monotonic() > deadline:
                break
            page.wait_for_timeout(500)
        rec['login_state'] = login
        if login == 'not_logged_in' and not gate:
            gate = 'login_required'  # 页面能打开但显示未登录：价格不是88VIP视角，不入库
        if login == 'unknown' and not gate:
            gate = 'login_unconfirmed'  # 无法确认登录的价格不能作为会员观察入库。
        if gate or not res:
            rec['status'] = gate or 'data_not_found'
        else:
            rec['observed_at'] = utc()
            page.mouse.wheel(0, 5000)  # 详情图在往下滚动后才加载
            deadline = time.monotonic() + 15
            while 'text' not in desc and 'error' not in desc and time.monotonic() < deadline:
                gate = gate_now()
                if gate:
                    rec['status'] = gate
                    rec.pop('observed_at', None)
                    return
                page.wait_for_timeout(500)
            gate = gate_now()
            if gate:
                rec['status'] = gate
                rec.pop('observed_at', None)
                return
            obs = build_observation(res, desc.get('text'), body, page.evaluate(COUPON_ROWS_JS), args.detail_limit)
            obs['detail_source'] = 'getdesc' if 'text' in desc else desc.get('error', 'getdesc_not_seen')
            gate = gate_now()
            if gate:
                rec['status'] = gate
                rec.pop('observed_at', None)
                return
            rec['screenshot'] = first_screen(page, nicks, dest)
            try:
                gate = gate_now()
            except Exception:
                (dest / 'first-screen.jpg').unlink(missing_ok=True)
                rec.pop('screenshot', None)
                raise
            if gate:
                (dest / 'first-screen.jpg').unlink(missing_ok=True)
                rec.pop('screenshot', None)
                rec.pop('observed_at', None)
                rec['status'] = gate
                return
            rec['observation'] = obs
            rec['status'] = 'collected'

    if ctx is not None:
        page = ctx.new_page()
        try:
            visit(page)
        finally:
            page.close()
    else:
        from playwright.sync_api import sync_playwright
        profile = Path('/dev/shm') / ('tmall-collect-' + run_id + '-' + row['watch_id'])
        profile.mkdir(mode=0o700)
        with sync_playwright() as pw:
            c = pw.chromium.launch_persistent_context(
                str(profile), executable_path=args.executable, headless=True,
                viewport={'width': 1440, 'height': 1000}, locale='zh-CN', timezone_id='Asia/Shanghai')
            try:
                page = c.pages[0] if c.pages else c.new_page()
                c.add_cookies(cookies + [dict(x, domain='.taobao.com') for x in cookies])
                visit(page)
            finally:
                c.close()
                shutil.rmtree(profile, ignore_errors=True)
    rec['page_seconds'] = round(time.monotonic() - t0, 2)
    if rec['status'] == 'collected':
        t1 = time.monotonic()
        archived = [archive_image(dict(o), args.image_root) for o in rec['observation']['images']]
        for a in archived:
            a.pop('requested_original_url', None)
        rec['observation']['images'] = archived
        rec['image_seconds'] = round(time.monotonic() - t1, 2)
        failed = sum(a['status'] != 'ok' for a in archived)
        rec['status'] = 'complete' if not failed else 'partial'
        rec['images_failed'] = failed
    rec['ended_at'] = utc()
    write_json(dest / 'observation.json', rec)
    return rec


def run(args):
    os.umask(0o077)
    rows = read_watchlist(args.watchlist)
    if args.watch_id == 'all':
        try:  # 网页上暂停的商品，定时采集跳过
            paused = set(json.loads(Path('results/state/paused.json').read_text()))
        except (OSError, ValueError):
            paused = set()
        rows = [r for r in rows if r['watch_id'] not in paused]
    else:
        wanted = set(args.watch_id.split(','))
        rows = [r for r in rows if r['watch_id'] in wanted]
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    batch_dir = Path(args.output) / run_id
    cookies = decrypt_cookies(args.cookie_file)  # 只能解密一次：解密后密钥会从环境变量里移除
    nicks = {unquote(c['value']) for c in cookies if c['name'] in ('dnk', 'tracknick', 'lid', '_nk_', 'lgc') and c.get('value')}
    batch = {'run_id': run_id, 'started_at': utc(), 'products': []}
    stopped = None
    shared = None
    if args.shared_browser:
        # 试验（2026-11-14）：整轮只开一个浏览器、只放一次Cookie，淘宝中途换发的Cookie由浏览器自己带着往下用
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        profile = Path('/dev/shm') / ('tmall-collect-' + run_id)
        profile.mkdir(mode=0o700)
        shared = pw.chromium.launch_persistent_context(
            str(profile), executable_path=args.executable, headless=True,
            viewport={'width': 1440, 'height': 1000}, locale='zh-CN', timezone_id='Asia/Shanghai')
        shared.add_cookies(cookies + [dict(c, domain='.taobao.com') for c in cookies])
    snap = lambda: {(c['name'], c['domain']): hashlib.sha256(c['value'].encode()).hexdigest() for c in shared.cookies()}
    try:
        for i, row in enumerate(rows):
            if stopped:
                batch['products'].append({'watch_id': row['watch_id'], 'status': 'skipped_batch_stopped'})
                continue
            if i:
                time.sleep(random.uniform(8, 15))  # 商品之间随机间隔，同一时间只开一个页面
            before = snap() if shared else None
            try:
                rec = collect(row, cookies, nicks, args, batch_dir / row['watch_id'], run_id, ctx=shared)
            except Exception as exc:
                rec = {'watch_id': row['watch_id'], 'status': 'error', 'error_type': type(exc).__name__}
            batch['products'].append({k: rec.get(k) for k in ('watch_id', 'product_id', 'status', 'login_state',
                                                             'page_seconds', 'image_seconds', 'images_failed', 'error_type')})
            if shared:  # 只记被淘宝换掉的Cookie名字，不记内容
                after = snap()
                batch['products'][-1]['cookies_changed'] = sorted({f'{n}@{d}' for (n, d), v in after.items() if before.get((n, d)) != v})
            print(json.dumps(batch['products'][-1], ensure_ascii=False), flush=True)
            if rec['status'] in ('verification_required', 'login_required'):
                stopped = rec['status']
    finally:
        if shared:
            shared.close()
            pw.stop()
            shutil.rmtree(profile, ignore_errors=True)
    batch.update(ended_at=utc(), stopped=stopped)
    write_json(batch_dir / 'batch.json', batch)
    return 0 if all(p['status'] == 'complete' for p in batch['products']) else 2


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--watch-id', default='all', help='清单里的watch_id，或all按清单逐个采')
    p.add_argument('--watchlist', default='data/feasibility/watchlist.csv')
    p.add_argument('--output', default='results/full')
    p.add_argument('--image-root', default='results')
    p.add_argument('--detail-limit', type=int, default=3)
    p.add_argument('--shared-browser', action='store_true', help='整轮共用一个浏览器（试验）')
    p.add_argument('--cookie-file', default='/root/.config/tmall-feasibility/taobao-cookies.enc')
    p.add_argument('--executable', default='/opt/tmall-promo-monitor/feasibility/browsers/chromium-1254/chrome-linux64/chrome')
    raise SystemExit(run(p.parse_args()))
