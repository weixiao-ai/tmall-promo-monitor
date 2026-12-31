"""工作台后台：把服务器上的采集结果交给网页，并接收网页上添加、暂停商品的操作。

只用Python标准库（导出Excel另需openpyxl、Pillow）。监听127.0.0.1，由nginx把/monitor/api/转发过来。
采集结果和变化记录从阿里云MySQL读（collector/warehouse.py入库，库结构见collector/warehouse.sql）。其余是文件：
- 一轮采集的进度和结果 results/full/<批次>/batch.json（扩展上传时由collector/ingest.py写）
- 原图 results/images/<哈希前2位>/<哈希>.<格式>
- 监测清单 data/feasibility/watchlist.csv（这里追加，collect_once.py读）
- 暂停名单 results/state/paused.json
- 监测活动 results/state/campaigns.json：名称、品牌、起止、阶段、锁定的店铺和指定链接，以及榜单读进来的商品（排期规则见collector/schedule.py）
- 店铺销量榜 results/rankings/<北京日期>/<店铺键哈希>.json，每天每家店一份
- 商品的竞品组和代表规格 results/state/meta.json
"""
import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit

from collector import ingest, queue, schedule
from collector.notify import REASON
from collector.recap import recap
from collector.run import read_watchlist

WATCHLIST = Path('data/feasibility/watchlist.csv')
FULL = Path('results/full')
IMAGES = Path('results/images')
PAUSED = Path('results/state/paused.json')
REVIEWS = Path('results/state/reviews.json')
VISION = Path('results/vision')
CAMPAIGNS = Path('results/state/campaigns.json')
META = Path('results/state/meta.json')
RANKINGS = Path('results/rankings')
QUEUE_FILE = Path('results/state/queue.json')
AGENTS = Path('results/state/agents.json')
RANK_STATUSES = {'ok', 'empty', 'unknown_layout', 'shop_mismatch', 'keyword_lost'}
LOCK = threading.Lock()
STATE_LOCK = threading.Lock()
_cache = {'at': 0, 'key': None, 'state': None}


INGEST_KEY = Path('/root/.config/tmall-feasibility/ingest-key')
INGEST_MAX = 8 * 1024 * 1024
_seen_sigs = set()


def active_rows():
    paused = paused_ids()
    return [r for r in read_watchlist(WATCHLIST) if r['watch_id'] not in paused]


def after_ingest(run_id):
    _cache['key'] = None
    subprocess.Popen(['bash', 'collector/after-upload.sh', run_id], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def ingest_service():
    from collector.run import archive_image
    return ingest.Ingest(Path('results'), active_rows, archive=archive_image, after=after_ingest,
                         due=due_rows, async_archive=True)


def queue_service():
    return queue.TaskQueue(QUEUE_FILE)


def touch_agent(agent, account_id=None, version=None, event='ping', detail=''):
    if not isinstance(agent, str) or not ingest.AGENT_RE.fullmatch(agent):
        return
    with LOCK:
        data = load_json(AGENTS, {})
        prev = data.get(agent) or {}
        data[agent] = {
            'agent': agent,
            'account_id': account_id or prev.get('account_id') or 'default_88vip',
            'version': str(version or prev.get('version') or '')[:20],
            'last_seen': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'event': str(event)[:30],
            'detail': str(detail)[:80],
        }
        save_json(AGENTS, data)


def ranking_changed_today(today):
    out = set()
    for f in (RANKINGS / today).glob('*.json'):
        r = load_json(f, {})
        out.update(r.get('changed_ids') or [])
    return out


def previous_ranking_items(today, key):
    fname = hashlib.sha1(key.encode()).hexdigest()[:12] + '.json'
    days = sorted((d.name for d in RANKINGS.glob('*') if d.is_dir() and d.name < today), reverse=True)
    for d in days:
        r = load_json(RANKINGS / d / fname, {})
        if r.get('status') == 'ok':
            return r.get('items') or []
    return []


def bj_today():
    return datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d')


def collected_today(today):
    """北京时间今天已经采到的商品编号。批次号是UTC时间，北京0点是UTC前一天16点。"""
    since = (datetime.fromisoformat(today) - timedelta(hours=8)).strftime('%Y%m%dT%H%M%SZ')
    out = set()
    for d in FULL.glob('*'):
        if d.name >= since:
            for f in d.glob('w*/observation.json'):
                r = json.loads(f.read_text())
                if r.get('status') in ('complete', 'partial', 'archiving'):
                    out.add(r['product_id'])
    return out


def ranking_file(day, key):
    return RANKINGS / day / (hashlib.sha1(key.encode()).hexdigest()[:12] + '.json')


def due_rows():
    """这一轮要采的商品：按监测活动排期算（活动前每天一次，活动期按策略全量或分层+异动），没有活动覆盖就是空的。"""
    today = bj_today()
    due = set(schedule.due_products(load_json(CAMPAIGNS, []), today, collected_today(today),
                                    list_changed=ranking_changed_today(today)))
    return [r for r in active_rows() if r['product_id'] in due]


def shops_due():
    today = bj_today()
    read = {json.loads(f.read_text())['key'] for f in (RANKINGS / today).glob('*.json')}
    return schedule.shops_due(load_json(CAMPAIGNS, []), today, read)


def save_ranking(p):
    """扩展读到的一家店的销量榜：每天留一份；与上次榜对比标出价变/新进/跃升商品，并登记进榜商品。"""
    key, status, today = str(p.get('key') or ''), p.get('status'), bj_today()
    if status not in RANK_STATUSES:
        raise ValueError('bad_status')
    if key not in {x['key'] for x in schedule.shops_due(load_json(CAMPAIGNS, []), today, set())}:
        return {'new': 0, 'skipped': 0, 'changed': 0, 'note': 'shop_not_in_campaign'}  # 读榜途中活动被改掉了
    items, skipped = [], 0
    for x in (p.get('items') or [])[:20] if status == 'ok' else []:
        parsed, err = parse_link(str(x.get('sourceUrl') or ''))
        if err or parsed[1] != str(x.get('itemId')):
            skipped += 1
            continue
        items.append({'rank': int(x['rank']), 'itemId': parsed[1], 'sourceUrl': parsed[0],
                      'title': str(x.get('title') or '')[:80], 'priceText': str(x.get('priceText') or '')[:20]})
    diff = schedule.diff_ranking(previous_ranking_items(today, key), items) if status == 'ok' else {'changed_ids': [], 'details': {}}
    rec = {'key': key, 'status': status, 'read_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
           'shop_id': str(p.get('shopId') or '')[:20], 'seller_id': str(p.get('sellerId') or '')[:20],
           'items': items, 'skipped': skipped, 'changed_ids': diff['changed_ids'], 'diff': diff['details']}
    with LOCK:
        f = ranking_file(today, key)
        if load_json(f, {}).get('status') == 'ok':
            return {'new': 0, 'skipped': skipped, 'changed': 0, 'note': 'already_read_today'}  # 两台电脑都读了，留先到的好榜
        save_json(f, rec)
        camps = load_json(CAMPAIGNS, [])
        new = schedule.apply_ranking(camps, key, items, today)
        save_json(CAMPAIGNS, camps)
    add_products('\n'.join(x['sourceUrl'] for x in items if x['itemId'] in new))
    return {'new': len(new), 'skipped': skipped, 'changed': len(diff['changed_ids'])}


def load_rankings():
    """{店铺键: [{日期, 状态, 前几名}]}，按日期排，给网页看每天的名次变化。"""
    out = {}
    for f in sorted(RANKINGS.glob('*/*.json')):
        r = json.loads(f.read_text())
        out.setdefault(r['key'], []).append({'date': f.parent.name, 'status': r['status'], 'shop_id': r.get('shop_id'),
                                             'items': [{k: x[k] for k in ('rank', 'itemId', 'title')} for x in r['items']]})
    return out


def ingest_check(handler, method, path, body):
    """扩展请求的签名校验；密钥文件不存在时整个接口不可用。"""
    try:
        key = bytes.fromhex(INGEST_KEY.read_text().strip())
    except (OSError, ValueError):
        raise PermissionError('ingest_not_configured')
    with LOCK:
        if len(_seen_sigs) > 5000:
            _seen_sigs.clear()
        ingest.verify(key, {k: handler.headers.get(k) for k in ('X-Ts', 'X-Sig')}, method, path, body, seen=_seen_sigs)


def paused_ids():
    try:
        return set(json.loads(PAUSED.read_text()))
    except (OSError, ValueError):
        return set()


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(path)
    _cache['key'] = None


def yuan(fen):
    return None if fen is None else fen / 100


def utc_iso(dt):
    return dt.replace(tzinfo=timezone.utc).isoformat() if dt else None


def load_db():
    """成功的采集、规格价格、图片、变化事件，从阿里云MySQL读（collector/warehouse.py入库）。
    变化在入库时算好，比较规则只在那里有一份。一轮传完要等识图和入库跑完，网页上才看得到。"""
    from pymysql.cursors import DictCursor

    from collector.dbconf import connect
    conn = connect()
    try:
        with conn.cursor(DictCursor) as cur:
            cur.execute("SELECT c.run_id, c.watch_id, c.status, c.observed_at, c.title, sh.shop_id, sh.shop_name, "
                        "c.parser_version, c.cover_sha256, c.props_json, c.promos_json, c.screenshot_path, c.belt_end "
                        "FROM dwd_item_capture c LEFT JOIN dim_product p ON p.product_id = c.product_id "
                        "LEFT JOIN dim_shop sh ON sh.shop_id = COALESCE(c.shop_id, p.shop_id) "
                        "WHERE c.status IN ('complete', 'partial') ORDER BY c.observed_at")
            caps = cur.fetchall()
            cur.execute('SELECT run_id, watch_id, sku_id, sku_name, price_label, price_fen, sub_price_label, sub_price_fen, '
                        'stock_text FROM dwd_sku_price ORDER BY run_id, watch_id, seq')
            skus = cur.fetchall()
            cur.execute('SELECT run_id, watch_id, role, sku_id, sha256, status FROM dwd_image_occurrence '
                        'ORDER BY run_id, watch_id, position, seq')
            images = cur.fetchall()
            cur.execute('SELECT * FROM ads_change_alert ORDER BY observed_at')
            alerts = cur.fetchall()
    finally:
        conn.close()
    return caps, skus, images, alerts


ROLE_NAMES = {'gallery': '轮播图', 'sku': '规格图', 'detail': '详情图', 'banner': '活动横幅'}


def change_row(e):
    """ads_change_alert的一行变成变化记录页的一行。"""
    kind, subject, before, after = e['change_type'], e['subject'], e['before_value'], e['after_value']
    sku = '商品'
    if kind in ('改价', '规格新增', '规格下架'):
        sku = e['sku_name'] or subject
    elif kind in ('新优惠', '优惠结束'):
        sku = '全部规格'
    elif kind == '换图':
        kind, before, after = f'换图：{ROLE_NAMES.get(subject, subject)}', None, None  # 前后值是图片指纹，只用来比较
    elif kind == '参数变化':
        kind, sku = f'参数变了：{subject}', '商品参数'
    elif kind == '横幅结束时间':
        before, after = (beijing(x) if x else '没有横幅' for x in (before, after))
    return {'sku': sku, 'kind': kind, 'before': before or '—', 'after': after or '—',
            'diff': None if e['diff_fen'] is None else e['diff_fen'] / 100,
            'product': e['product_id'], 'from': utc_iso(e['prev_observed_at']), 'to': utc_iso(e['observed_at'])}


SIZE_RE = re.compile(r'^(\d{2}(\.5)?|\d{2,3}码|[2-5]?X{0,3}[SML]|XX?XL|均码|F)$', re.I)


def split_size(name):
    """'米色/沙色 / 37.5' -> ('米色/沙色', '37.5')；没有尺码层就原样返回。"""
    parts = [x.strip() for x in (name or '').split(' / ')]
    sizes = [x for x in parts if SIZE_RE.match(x)]
    if len(parts) < 2 or len(sizes) != 1:
        return name, None
    return ' / '.join(x for x in parts if x != sizes[0]), sizes[0]


def size_label(base, sizes):
    if len(sizes) == 1:
        return f'{base} / {sizes[0]}'
    if len(sizes) <= 6:  # 码数不多就逐个列出，避免「XS到2XL」被误读成一整段
        return f"{base}（{'、'.join(sizes)}）"
    return f'{base}（{len(sizes)}个尺码：{sizes[0]}到{sizes[-1]}）'


def collapse_changes(rows):
    """同一变化只是尺码不同，合成一行。"""
    out, seen = [], {}
    for c in rows:
        base, size = split_size(c['sku'])
        key = (base, c['kind'], c['before'], c['after'], c['diff']) if size else None
        if key and key in seen:
            seen[key]['_sizes'].append(size)
            continue
        c = dict(c, _sizes=[size] if size else [])
        if key:
            seen[key] = c
        out.append(c)
    for c in out:
        sizes = c.pop('_sizes')
        if sizes:
            c['sku'] = size_label(split_size(c['sku'])[0], sizes)
    return out


def build_state():
    rows = read_watchlist(WATCHLIST)
    paused = paused_ids()
    meta = load_json(META, {})
    caps, sku_rows, image_rows, alerts = load_db()
    hist_of, skus_of, images_of, alerts_of = {}, {}, {}, {}
    for c in caps:
        c['time'] = utc_iso(c['observed_at'])
        hist_of.setdefault(c['watch_id'], []).append(c)
    for s in sku_rows:
        skus_of.setdefault((s['run_id'], s['watch_id']), []).append(s)
    for i in image_rows:
        images_of.setdefault((i['run_id'], i['watch_id']), []).append(i)
    for e in alerts:
        alerts_of.setdefault(e['watch_id'], []).append(e)

    def shas(c, role):
        return [i['sha256'] for i in images_of.get((c['run_id'], c['watch_id']), []) if i['role'] == role and i['status'] == 'ok']

    def shot(c):
        return f"api/shot/{c['run_id']}/{c['watch_id']}" if c['screenshot_path'] else None

    products, changes, histories = [], [], {}
    for row in rows:
        hist = hist_of.get(row['watch_id'], [])
        base = {'id': row['product_id'], 'watch_id': row['watch_id'], 'url': row['source_url'],
                'status': 'paused' if row['watch_id'] in paused else 'active',
                'group': (meta.get(row['watch_id']) or {}).get('group') or '',
                'main_sku': (meta.get(row['watch_id']) or {}).get('main_sku') or ''}
        if not hist:
            products.append({**base, 'title': None, 'shop': None, 'collected': False, 'skus': [],
                             'galleries': [], 'extras': {}, 'last': None})
            continue
        latest = hist[-1]
        snapshots = {c['time']: json.loads(c['promos_json']) for c in hist}
        history = histories[row['watch_id']] = {}
        for c in hist:
            for s in skus_of.get((c['run_id'], c['watch_id']), []):
                history.setdefault(s['sku_id'], {'id': s['sku_id'], 'obs': []})['obs'].append({
                    'time': c['time'], 'name': s['sku_name'] or s['sku_id'], 'before': yuan(s['price_fen']),
                    'displayed': yuan(s['sub_price_fen']), 'displayed_label': s['sub_price_label'],
                    'method': '定时采集', 'coupon': None, 'stock': s['stock_text'],
                    'activity': f"活动到{beijing(c['belt_end'])[5:]}" if c['belt_end'] else None,
                    'offers': snapshots[c['time']]})
        skus = []
        for s in skus_of.get((latest['run_id'], latest['watch_id']), []):
            obs_rows = history[s['sku_id']]['obs']
            img = next((i['sha256'] for i in images_of.get((latest['run_id'], latest['watch_id']), [])
                        if i['role'] == 'sku' and i['sku_id'] == s['sku_id'] and i['status'] == 'ok'), None)
            skus.append({'id': s['sku_id'], 'name': s['sku_name'] or s['sku_id'], 'image': img, 'image_text': None,
                         'obs': obs_rows})
        # 只差尺码、价格历史完全一样的规格合成一行
        groups = {}
        for sk in skus:
            size_base, size = split_size(sk['name'])
            sig = tuple((o['time'], o['before'], o['displayed'], o['displayed_label'], o.get('stock')) for o in sk['obs'])  # 价格和库存都一样才合并
            key = (size_base, sig) if size else (sk['id'],)
            g = groups.setdefault(key, {**sk, 'sizes': [], 'sku_ids': []})
            g['sku_ids'].append(sk['id'])
            if size:
                g['sizes'].append(size)
                g['image'] = g['image'] or sk['image']
        sku_total = len(skus)
        skus = []
        for g in groups.values():
            if g['sizes']:
                g['name'] = size_label(split_size(g['name'])[0], g['sizes'])
            skus.append(g)
        galleries, last_set = [], None
        for c in hist:
            g = shas(c, 'gallery')
            if g and g != last_set:
                galleries.append({'time': c['time'], 'images': g})
                last_set = g
        evs = alerts_of.get(row['watch_id'], [])
        products.append({**base, 'title': latest['title'], 'shop': latest['shop_name'], 'shop_id': latest['shop_id'],
                         'collected': True, 'skus': skus, 'cover': latest['cover_sha256'],
                         'sku_total': sku_total,
                         'galleries': galleries, 'last': latest['time'],
                         'runs': [{'time': c['time'], 'pv': c['parser_version'], 'shot': shot(c),
                                   'cover': c['cover_sha256'], 'offers': snapshots[c['time']]} for c in hist],
                         'props': next(({'time': c['time'], 'items': json.loads(c['props_json'])}
                                        for c in reversed(hist) if c['props_json'] and json.loads(c['props_json'])), None),
                         'extras': {'banner': shas(latest, 'banner'), 'detail': shas(latest, 'detail')},
                         'screenshot': shot(latest), 'screenshot_time': latest['time'],
                         # 复盘（collector/recap.py）用的变化事件
                         'events': [{'time': utc_iso(e['observed_at']), 'from': utc_iso(e['prev_observed_at']),
                                     'type': e['change_type'], 'subject': e['subject'], 'before': e['before_value'],
                                     'after': e['after_value'], 'display_changed': e['display_changed']} for e in evs]})
        by_run = {}
        for e in evs:
            by_run.setdefault(e['run_id'], []).append(change_row(e))
        for rs in by_run.values():
            changes.extend(collapse_changes(rs))
    changes.sort(key=lambda c: c['to'], reverse=True)
    titles = {p['watch_id']: p['title'] for p in products}
    batches = []
    for d in sorted(FULL.iterdir()):
        if not d.is_dir() or (d / 'observation.json').exists():
            continue  # 最早那次单商品试采的目录格式不同，不算一轮
        bf = d / 'batch.json'
        if bf.exists():
            b = json.loads(bf.read_text())
            ps, started, running = b['products'], b['started_at'], False
        else:
            # 还没写batch.json说明这一轮正在跑：按已经写出的商品结果显示进度
            if time.time() - d.stat().st_mtime > 3600:
                continue
            ps = []
            for f in sorted(d.glob('w*/observation.json')):
                try:
                    r = json.loads(f.read_text())
                    ps.append({'watch_id': r['watch_id'], 'status': r['status']})
                except (OSError, ValueError, KeyError):
                    pass
            started, running = datetime.strptime(d.name, '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).isoformat(), True
        ok = [x for x in ps if x['status'] == 'complete']
        skus = sum(len(skus_of.get((d.name, x['watch_id']), [])) for x in ok)
        imgs = sum(len(images_of.get((d.name, x['watch_id']), [])) for x in ok)
        single = len(ps) == 1 and not running
        method = '单独采集' if single else '整轮采集'
        if running:
            status, note = 'running', f'已采完{len(ps)}个，还在继续'
        elif b.get('stopped'):
            status, note = 'partial', f"中途停止：{REASON.get(b['stopped'], b['stopped'])}"
        else:
            status = 'done' if len(ok) == len(ps) else 'partial'
            note = '全部成功' if len(ok) == len(ps) else f'{len(ps) - len(ok)}个没采成功'
            if single and ok:
                note = f"单件采集：{(titles.get(ps[0]['watch_id']) or ps[0]['watch_id'])[:24]}"
        batches.append({'id': d.name, 'time': started, 'method': method, 'products': len(ok),
                        'skus': skus, 'images': imgs, 'status': status, 'note': note})
    reviews, seen = [], set()
    for p in products:
        sha = p.get('cover')
        if not sha:
            continue
        f = VISION / f'{sha}.json'
        if sha in seen or not f.exists():
            continue
        v = json.loads(f.read_text())
        if v.get('status') != 'ok':
            continue
        seen.add(sha)
        reviews.append({'sha': sha, 'role': '轮播图', 'position': 1, 'sku': None, 'product': p['title'],
                        'product_id': p['id'], 'model': v['model'],
                        'max': {'output': v['output'], 'cost': v.get('standard_cost_cny') or 0,
                                'seconds': v.get('elapsed_seconds')}})
    reviewed, campaigns, today = load_reviews(), load_json(CAMPAIGNS, []), bj_today()
    recap_products = [{**p, 'skus': list(histories[p['watch_id']].values())} for p in products if p['collected']]
    recaps = {'all': recap(recap_products, None, meta, reviewed)}
    for c in campaigns:
        c['stage'], c['product_ids'] = schedule.stage(c, today), schedule.products(c)
        ids = set(c['product_ids'])
        recaps[c['id']] = recap([p for p in recap_products if p['id'] in ids], c, meta, reviewed)
    return {'live': True, 'generated_at': time.time(), 'today': today, 'products': products, 'changes': changes,
            'batches': batches, 'reviews': reviews, 'reviewed': reviewed, 'campaigns': campaigns, 'recaps': recaps,
            'rankings': load_rankings(), 'agents': list(load_json(AGENTS, {}).values()), 'queues': queue_service().summary()}


def state():
    mtime = lambda p: p.stat().st_mtime if p.exists() else 0
    with STATE_LOCK:
        key = (mtime(WATCHLIST), mtime(PAUSED), mtime(CAMPAIGNS), mtime(META), mtime(REVIEWS),
               max((p.stat().st_mtime for p in FULL.glob('*')), default=0))
        if _cache['key'] != key or time.time() - _cache['at'] > 60:
            _cache.update(state=build_state(), key=key, at=time.time())
        return _cache['state']


def parse_link(raw):
    raw = raw.strip()
    try:
        u = urlsplit(raw if '://' in raw else 'https://' + raw)
    except ValueError:
        return None, '不是链接'
    if u.hostname not in ('detail.tmall.com', 'item.taobao.com'):
        return None, '只支持detail.tmall.com或item.taobao.com的商品链接（手机分享的短链接请先在浏览器里打开再复制）'
    pid = parse_qs(u.query).get('id', [''])[0]
    if not re.fullmatch(r'\d{6,20}', pid):
        return None, '链接里没有商品ID'
    return (urlunsplit(('https', u.hostname, u.path, u.query, '')), pid), None


def add_products(text):
    links = [x for x in re.split(r'\s+', text or '') if x]
    results, new_ids = [], []
    with LOCK:
        rows = read_watchlist(WATCHLIST)
        have = {r['product_id'] for r in rows}
        n = max((int(r['watch_id'][1:]) for r in rows if re.fullmatch(r'w\d+', r['watch_id'])), default=0)
        fields = list(rows[0].keys()) if rows else ['watch_id', 'product_id', 'source_url', 'shop_hint', 'category_hint']
        for raw in links:
            parsed, err = parse_link(raw)
            if err:
                results.append({'input': raw[:120], 'ok': False, 'msg': err})
                continue
            url, pid = parsed
            if pid in have:
                results.append({'input': pid, 'ok': False, 'msg': '已登记'})
                continue
            n += 1
            row = dict.fromkeys(fields, '')
            row.update(watch_id=f'w{n:03d}', product_id=pid, source_url=url)
            rows.append(row)
            have.add(pid)
            new_ids.append(row['watch_id'])
            results.append({'input': pid, 'ok': True, 'msg': '已登记；要采它，在监测活动里勾选这个商品', 'watch_id': row['watch_id']})
        if new_ids:
            tmp = WATCHLIST.with_suffix('.tmp')
            with tmp.open('w', newline='') as f:
                w = csv.DictWriter(f, fieldnames=fields)
                w.writeheader()
                w.writerows(rows)
            read_watchlist(tmp)  # 写坏的清单会让整轮采集失败，先校验再替换
            tmp.replace(WATCHLIST)
    return results


def load_reviews():
    try:
        return json.loads(REVIEWS.read_text())
    except (OSError, ValueError):
        return {}


def save_review(sha, body):
    """审核结论存服务器，两个人看到的是同一份。"""
    if not re.fullmatch(r'[0-9a-f]{64}', sha):
        raise ValueError('bad_sha')
    with LOCK:
        data = load_reviews()
        if body.get('verdict') == 'undo':
            data.pop(sha, None)
        elif body.get('verdict') in ('ok', 'reject'):
            mechs = body.get('mechs') if isinstance(body.get('mechs'), list) else []
            data[sha] = {'verdict': body['verdict'], 'mechs': mechs[:30], 'by': str(body.get('by', ''))[:20],
                         'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
        else:
            raise ValueError('bad_verdict')
        REVIEWS.parent.mkdir(parents=True, exist_ok=True)
        tmp = REVIEWS.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        tmp.replace(REVIEWS)
    _cache['key'] = None
    return data.get(sha)


DATE_RE = re.compile(r'\d{4}-\d{2}-\d{2}')


def span_of(x):
    """校验一段起止日期，返回（开始，结束）。"""
    a, b = str(x.get('start', '')), str(x.get('end', ''))
    if not (DATE_RE.fullmatch(a) and DATE_RE.fullmatch(b)):
        raise ValueError('bad_date')
    datetime.strptime(a, '%Y-%m-%d'), datetime.strptime(b, '%Y-%m-%d')
    if a > b:
        raise ValueError('start_after_end')
    return a, b


NOT_SHOP_HOSTS = {'www', 'detail', 'item', 'list', 's', 'login', 'passport', 'cart', 'buy', 'member', 'chaoshi', 'pages',
                  'store', 'shop', 'favorite', 'h5', 'm', 'i', 'world', 'ju', 'temai', 'trade', 'help', 'service'}


def shop_url(raw):
    """店铺链接统一成店铺首页：shop数字.taobao.com、带shop_id参数的店铺页、或品牌名.tmall.com。"""
    u = urlsplit(raw if '://' in raw else 'https://' + raw)
    host = (u.hostname or '').lower()
    sid = parse_qs(u.query).get('shop_id', [''])[0]
    m = re.fullmatch(r'shop(\d+)\.(taobao|tmall)\.com', host)
    if m or (re.fullmatch(r'\d{5,15}', sid) and host.endswith(('.taobao.com', '.tmall.com'))):
        return f'https://shop{m.group(1) if m else sid}.taobao.com/'
    sub = host.split('.')[0]
    if re.fullmatch(r'[a-z0-9-]+\.tmall\.com', host) and sub not in NOT_SHOP_HOSTS:
        return f'https://{host}/'
    raise ValueError('bad_shop_url')


def save_campaigns(body):
    """整份替换监测活动列表。榜单读进来的商品（members）由服务器维护，网页上只能排除，不能直接改。"""
    items = body.get('campaigns')
    if not isinstance(items, list) or len(items) > 20:
        raise ValueError('bad_campaigns')
    out, ids = [], set()
    for i, c in enumerate(items):
        name = str(c.get('name', '')).strip()[:30]
        if not name:
            raise ValueError('name_required')
        start, end = span_of(c)
        cid = str(c.get('id') or '')
        if not re.fullmatch(r'c\d{1,16}', cid) or cid in ids:
            cid = f'c{int(time.time() * 1000) + i}'
        ids.add(cid)
        phases = []
        for ph in (c.get('phases') or [])[:8]:
            pname = str(ph.get('name', '')).strip()[:12]
            if pname:
                a, b = span_of(ph)
                phases.append({'name': pname, 'start': a, 'end': b})
        shops = []
        for sh in (c.get('shops') or [])[:10]:
            if int(sh.get('top') or 0) not in (5, 10, 20):
                raise ValueError('bad_top')
            shops.append({'url': shop_url(str(sh.get('url') or '').strip()),
                          'keyword': str(sh.get('keyword') or '').strip()[:20].strip(), 'top': int(sh['top'])})
        links = []
        for raw in (c.get('links') or [])[:50]:
            parsed, err = parse_link(str(raw))
            if err:
                raise ValueError('bad_link')
            links.append({'product_id': parsed[1], 'url': parsed[0]})
        cadence = c.get('cadence') if c.get('cadence') in ('full', 'smart') else 'full'
        core_top = int(c.get('core_top') or 5) if str(c.get('core_top') or '5').isdigit() else 5
        core_top = core_top if core_top in (5, 10, 20) else 5
        out.append({'id': cid, 'name': name, 'brand': str(c.get('brand') or '').strip()[:20], 'start': start, 'end': end,
                    'cadence': cadence, 'core_top': core_top,
                    'phases': phases, 'shops': shops, 'links': links, 'excluded': [str(x) for x in c.get('excluded') or []]})
    with LOCK:
        # 榜单读进来的商品由服务器维护，在锁里取最新的，免得冲掉刚写进来的榜单。
        # 删掉店铺或改了搜索词，这家店原来带进来的商品不再采；只调小前几名的，已进来的照采（2026-11-20定）
        old = {c['id']: c for c in load_json(CAMPAIGNS, [])}
        for c in out:
            keys = {schedule.shop_key(s['url'], s['keyword']) for s in c['shops']}
            c['members'] = {pid: m for pid, m in ((old.get(c['id']) or {}).get('members') or {}).items() if m['shop'] in keys}
            have = {l['product_id'] for l in c['links']} | set(c['members'])
            c['excluded'] = [x for x in dict.fromkeys(c['excluded']) if x in have]
        save_json(CAMPAIGNS, out)
    add_products('\n'.join(l['url'] for c in out for l in c['links']))
    return out


def save_meta(watch_id, body):
    """商品的竞品组和代表规格。"""
    if watch_id not in {r['watch_id'] for r in read_watchlist(WATCHLIST)}:
        raise ValueError('unknown_product')
    sku = str(body.get('main_sku') or '')
    if sku and not re.fullmatch(r'\w{1,40}', sku):
        raise ValueError('bad_sku')
    with LOCK:
        data = load_json(META, {})
        data[watch_id] = {'group': str(body.get('group') or '').strip()[:20], 'main_sku': sku}
        save_json(META, data)
    return data[watch_id]


def toggle(watch_id):
    with LOCK:
        ids = paused_ids()
        ids.symmetric_difference_update({watch_id})
        save_json(PAUSED, sorted(ids))
    return watch_id in ids


def export_xlsx():
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font
    from PIL import Image
    wb = Workbook()
    ws = wb.active
    ws.title = '最新价格'
    reviewed = load_reviews()
    ws.append(['采集时间（北京）', '店铺', '商品ID', '商品', '规格', '优惠前', '价格标签', '价格', '优惠和活动', '图上机制（已审核）', '库存', '规格图'])
    for c in ws[1]:
        c.font = Font(bold=True)
    for col, w in zip('ABCDEFGHIJKL', [18, 16, 14, 36, 30, 9, 12, 9, 34, 40, 14, 14]):
        ws.column_dimensions[col].width = w
    r = 2
    st = state()
    for p in st['products']:
        for s in p['skus']:
            o = s['obs'][-1]
            ws.append([beijing(o['time']), p['shop'], p['id'], p['title'], s['name'], o['before'],
                       o['displayed_label'], o['displayed'], '；'.join(x['evidence'] for x in o['offers']),
                       '；'.join(f"{m.get('type')}：{m.get('evidence_text')}" for sha in [p.get('cover')]
                                for m in (reviewed.get(sha, {}).get('mechs') or []) if reviewed.get(sha, {}).get('verdict') == 'ok'),
                       o['stock'], ''])
            for c in ws[r]:
                c.alignment = Alignment(vertical='center', wrap_text=True)
            cover = s['image'] or p.get('cover')
            f = image_file(cover) if cover else None  # 没有规格图就用当时最新的第一张主图
            if f:
                im = Image.open(f).convert('RGB')
                im.thumbnail((90, 90))
                buf = io.BytesIO()
                im.save(buf, 'PNG')
                buf.seek(0)
                ws.add_image(XLImage(buf), f'L{r}')
                ws.row_dimensions[r].height = 72
            r += 1
    ws2 = wb.create_sheet('变化')
    ws2.append(['商品ID', '规格', '变化项', '之前', '之后', '差额（元）', '之前时间（北京）', '之后时间（北京）'])
    for c in st['changes']:
        ws2.append([c['product'], c['sku'], c['kind'], c['before'], c['after'], c['diff'], beijing(c['from']), beijing(c['to'])])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


class CampaignNotFound(LookupError):
    pass


def export_recap(cid, group):
    """复盘Excel：活动总览（带当时的主图）、按天价格、变动记录。和首页用同一份汇总。"""
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font
    from PIL import Image
    st = state()
    if cid not in st['recaps']:
        raise CampaignNotFound(cid)
    data = st['recaps'][cid]
    camp = next((c for c in st['campaigns'] if c['id'] == cid), None)
    rows = [r for r in data['rows'] if group is None or r['group'] == group]
    ids = {r['id'] for r in rows}
    wb = Workbook()
    ws = wb.active
    ws.title = '活动总览'
    ws.append([f"范围：{camp['name']}（{camp['start']}到{camp['end']}）" if camp else '范围：全部采集数据',
               '价格是代表规格在页面上显示的价格，标签照抄页面；没算进「可再享」的优惠'])
    ws.append(['主图', '竞品组', '店铺', '商品', '代表规格', '活动前价格', '活动期最低', '最低出现时间（北京）', '最大降幅（元）',
               '降幅%', '最近一次价格标签', '最近一次价格', '优惠前', '用过的玩法（页面优惠）', '主图上写的机制（已审核）',
               '玩法变动次数', '主图更换次数', '末轮时间（北京）', '有价轮次', '采到商品轮次', '活动前价格标签', '最低价标签'])
    for c in ws[2]:
        c.font = Font(bold=True)
    for col, w in zip('ABCDEFGHIJKLMNOPQRSTUV', [14, 12, 16, 36, 24, 11, 11, 18, 12, 8, 14, 11, 9, 44, 40, 11, 11, 21, 12, 15, 20, 20]):
        ws.column_dimensions[col].width = w
    for n, r in enumerate(rows, 3):
        base, low, now = r['baseline'] or {}, r['low'] or {}, r['now'] or {}
        ws.append(['', r['group'], r['shop'], r['title'], r['rep']['name'] + ('（自动选的最低价规格）' if r['rep']['auto'] and r['low'] else ''),
                   base.get('price'), low.get('price'), beijing(low['time']) if low else None, r['drop'], r['drop_pct'],
                   now.get('label'), now.get('price'), now.get('before'), '；'.join(r['used']), '；'.join(r['image_mechs']),
                   r['promo_changes'], r['cover_changes'], beijing(r['last_time']), r['priced_runs'], r['total_runs'],
                   base.get('label'), low.get('label')])
        for c in ws[n]:
            c.alignment = Alignment(vertical='center', wrap_text=True)
        f = image_file(r['cover']) if r['cover'] else None
        if f:
            im = Image.open(f).convert('RGB')
            im.thumbnail((90, 90))
            buf = io.BytesIO()
            im.save(buf, 'PNG')
            buf.seek(0)
            ws.add_image(XLImage(buf), f'A{n}')
            ws.row_dimensions[n].height = 72
    ws.freeze_panes = 'E3'
    ws2 = wb.create_sheet('按天价格')
    ws2.freeze_panes = 'C2'
    ws2.append(['商品', '代表规格'] + data['days'])
    for r in rows:
        ws2.append([r['title'], r['rep']['name']] + [(r['days'].get(d) or {}).get('price') for d in data['days']])
    ws2.column_dimensions['A'].width, ws2.column_dimensions['B'].width = 36, 24
    ws3 = wb.create_sheet('变动记录')
    ws3.append(['时间（北京）', '商品', '变动'])
    for e in data['events']:
        if e['product'] in ids:
            ws3.append([beijing(e['time']), e['title'], '；'.join(event_lines(e))])
    ws3.column_dimensions['A'].width, ws3.column_dimensions['B'].width, ws3.column_dimensions['C'].width = 18, 36, 80
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def event_lines(e):
    out = []
    if e['price']:
        x = e['price']
        out.append(f"{x['before_label'] or ''}{x['before']:g} 变成 {x['label'] or ''}{x['after']:g}（{x['diff']:+g}元）")
    if e['added']:
        out.append('新增优惠：' + '、'.join(e['added']))
    if e['removed']:
        out.append('不再显示：' + '、'.join(e['removed']))
    if e['cover']:
        out.append('主图换了')
    if e['others']:
        out.append(f"另有{e['others']}个规格改价")
    return out


def beijing(iso):
    from datetime import datetime, timedelta, timezone
    return datetime.fromisoformat(iso).astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')


def image_file(sha):
    if not re.fullmatch(r'[0-9a-f]{64}', sha or ''):
        return None
    return next(iter((IMAGES / sha[:2]).glob(sha + '.*')), None)


TYPES = {'.jpg': 'image/jpeg', '.png': 'image/png', '.gif': 'image/gif', '.webp': 'image/webp'}


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        try:
            if path == '/api/state':
                return self.send(200, state(), extra={'Cache-Control': 'no-store'})
            m = re.fullmatch(r'/api/shot/(\d{8}T\d{6}Z)/(w\d{1,4})', path)
            if m:
                f = FULL / m.group(1) / m.group(2) / 'first-screen.jpg'
                if not f.exists():
                    return self.send(404, {'error': 'not_found'})
                return self.send(200, f.read_bytes(), 'image/jpeg', {'Cache-Control': 'public, max-age=31536000, immutable'})
            if path.startswith('/api/img/'):
                f = image_file(path.rsplit('/', 1)[-1])
                if not f:
                    return self.send(404, {'error': 'not_found'})
                return self.send(200, f.read_bytes(), TYPES.get(f.suffix, 'application/octet-stream'),
                                 {'Cache-Control': 'public, max-age=31536000, immutable'})
            if path == '/api/export.xlsx':
                return self.send(200, export_xlsx(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                                 {'Content-Disposition': "attachment; filename*=UTF-8''%E7%AB%9E%E5%93%81%E7%9B%91%E6%B5%8B.xlsx"})
            if path == '/api/ingest/watchlist':
                ingest_check(self, 'GET', path, b'')
                return self.send(200, {'rows': ingest_service().watchlist(), 'active_count': len(active_rows()),
                                       'server_time': time.time()}, extra={'Cache-Control': 'no-store'})
            if path == '/api/ingest/probe':
                ingest_check(self, 'GET', path, b'')
                q = parse_qs(urlsplit(self.path).query)
                limit = int(q.get('limit', ['1'])[0]) if q.get('limit', ['1'])[0].isdigit() else 1
                due = due_rows()
                rows = ingest_service().probe_watchlist(limit)
                return self.send(200, {'rows': rows, 'source_reason': 'due' if due else 'probe_fallback',
                                       'active_count': len(active_rows()), 'server_time': time.time()},
                                 extra={'Cache-Control': 'no-store'})
            if path == '/api/ingest/shops':
                ingest_check(self, 'GET', path, b'')
                return self.send(200, {'shops': shops_due()}, extra={'Cache-Control': 'no-store'})
            if path == '/api/recap.xlsx':
                q = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                return self.send(200, export_recap(q.get('c', ['all'])[0], q['g'][0] if 'g' in q else None),
                                 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                                 {'Content-Disposition': "attachment; filename*=UTF-8''%E6%B4%BB%E5%8A%A8%E5%A4%8D%E7%9B%98.xlsx"})
            self.send(404, {'error': 'not_found'})
        except CampaignNotFound:
            self.send(404, {'error': 'campaign_not_found'})
        except PermissionError as exc:
            self.send(403, {'error': str(exc)[:40]})
        except Exception as exc:
            self.send(500, {'error': type(exc).__name__})

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            size = int(self.headers.get('Content-Length') or 0)
            if path.startswith('/api/ingest/'):  # Chrome扩展上传：先验签名再解析
                if size > INGEST_MAX:
                    return self.send(413, {'error': 'too_large'})
                raw = self.rfile.read(size)
                ingest_check(self, 'POST', path, raw)
                payload = json.loads(raw or b'{}')
                if path == '/api/ingest/queue/start':
                    mode = payload.get('mode') if payload.get('mode') in ('scheduled', 'probe') else 'scheduled'
                    limit = int(payload.get('limit') or 0)
                    agent = payload.get('agent')
                    account_id = payload.get('account_id') or 'default_88vip'
                    touch_agent(agent, account_id, payload.get('version'), 'queue_start', mode)
                    today = bj_today()
                    due = due_rows()
                    if mode == 'probe':
                        rows = due if due else active_rows()
                        source_reason = 'due' if due else 'probe_fallback'
                    else:
                        rows = due
                        source_reason = 'due'
                    if limit > 0:
                        rows = rows[:limit]
                    tiers = schedule.item_tiers(load_json(CAMPAIGNS, []), today, list_changed=ranking_changed_today(today))
                    out = queue_service().start(rows, mode=mode, agent=agent, account_id=account_id,
                                                source_reason=source_reason, resume_run_id=payload.get('resume_run_id'),
                                                tiers=tiers)
                    return self.send(200, out)
                if path == '/api/ingest/queue/claim':
                    touch_agent(payload.get('agent'), payload.get('account_id'), payload.get('version'),
                                'queue_claim', str(payload.get('run_id') or ''))
                    out = queue_service().claim(payload.get('run_id'), payload.get('agent'), payload.get('count', 1))
                    return self.send(200, out)
                if path == '/api/ingest/queue/finish':
                    touch_agent(payload.get('agent'), payload.get('account_id'), payload.get('version'),
                                'queue_finish', str(payload.get('stopped') or 'ok'))
                    closed = queue_service().close(payload.get('run_id'), payload.get('stopped'))
                    if not closed:
                        return self.send(200, ingest_service().finish(payload))
                    fin_payload = {**payload, 'products': closed['products'], 'stopped': closed['stopped'],
                                   'account_id': closed.get('account_id') or payload.get('account_id')}
                    out = ingest_service().finish(fin_payload)
                    out['remaining_rows'] = closed.get('remaining_rows') or []
                    return self.send(200, out)
                if path == '/api/ingest/item':
                    touch_agent(payload.get('agent'), payload.get('account_id'), payload.get('version'),
                                'item', str(payload.get('watch_id') or ''))
                    out = ingest_service().item(payload)
                    queue_service().complete(payload.get('run_id'), payload.get('watch_id'), out['status'])
                    _cache['key'] = None
                    return self.send(200, out)
                if path == '/api/ingest/ranking':
                    touch_agent(payload.get('agent'), payload.get('account_id'), payload.get('version'),
                                'ranking', str(payload.get('key') or ''))
                    out = save_ranking(payload)
                    return self.send(200, out)
                if path == '/api/ingest/finish':
                    touch_agent(payload.get('agent'), payload.get('account_id'), payload.get('version'),
                                'finish', str(payload.get('stopped') or 'ok'))
                    queue_service().close(payload.get('run_id'), payload.get('stopped'))
                    return self.send(200, ingest_service().finish(payload))
                return self.send(404, {'error': 'not_found'})
            if size > 20000:
                return self.send(413, {'error': 'too_large'})
            body = json.loads(self.rfile.read(size) or b'{}')
            if path == '/api/products':
                return self.send(200, {'results': add_products(str(body.get('links', '')))})
            m = re.fullmatch(r'/api/reviews/([0-9a-f]{64})', path)
            if m:
                return self.send(200, {'review': save_review(m.group(1), body)})
            if path == '/api/campaigns':
                return self.send(200, {'campaigns': save_campaigns(body)})
            m = re.fullmatch(r'/api/products/(w\d{1,4})/meta', path)
            if m:
                return self.send(200, {'meta': save_meta(m.group(1), body)})
            m = re.fullmatch(r'/api/products/(w\d{1,4})/toggle', path)
            if m:
                return self.send(200, {'paused': toggle(m.group(1))})
            self.send(404, {'error': 'not_found'})
        except PermissionError as exc:
            self.send(403, {'error': str(exc)[:40]})
        except ValueError as exc:
            self.send(400, {'error': str(exc)[:40]})
        except Exception as exc:
            self.send(500, {'error': type(exc).__name__})

    def log_message(self, fmt, *args):  # 不记请求日志里的查询参数
        pass


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port', type=int, default=8601)
    a = p.parse_args()
    ThreadingHTTPServer(('127.0.0.1', a.port), Handler).serve_forever()
