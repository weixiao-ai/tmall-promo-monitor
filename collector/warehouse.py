"""把服务器上的采集文件写进阿里云MySQL，分层见docs/data-model-draft-20261113.md第10节。

两步：files→ODS（原样追加，已有的不动），ODS→DIM、DWD（按ODS重算，同一条采集记录先删后插）。
变化事件dwd_change_event按watch_id整段重算，比较规则只在这里实现，见docs/warehouse-redesign-20261204.md第5节。
活动、商品登记表、代表规格、审核结果仍以results/state和watchlist.csv为准，每次整份同步到DIM。

用法（在/opt/tmall-promo-monitor/feasibility下，先载入cookie-key.env）：
  python -m collector.warehouse init               建库建表、建视图
  python -m collector.warehouse load [--run-id X]  导入全部或某一轮，再同步配置和识图
  python -m collector.warehouse check              文件和库里的条数逐轮对账
"""
import argparse
import csv
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from collector.collect_once import strip_countdown

BJ = timezone(timedelta(hours=8))
SLOTS = ((0, 30), (12, 0), (20, 30))
SLOT_SPAN = 90  # 定时轮次从整点开始最多跑这么多分钟，超出算手动
CAPTURE_TABLES = ('dwd_item_capture', 'dwd_sku_price', 'dwd_promo', 'dwd_image_occurrence')
FINGERPRINTS = {'gallery': 'gallery_fingerprint', 'sku': 'sku_image_fingerprint', 'detail': 'detail_fingerprint',
                'banner': 'banner_fingerprint'}
OK_STATUS = ('complete', 'partial')


def utc_dt(iso):
    if not iso:
        return None
    return datetime.fromisoformat(iso.replace('Z', '+00:00')).astimezone(timezone.utc).replace(tzinfo=None)


def slot_of(run_id):
    """批次号是这一轮开始的UTC时间。返回（北京日期，时段）。"""
    t = datetime.strptime(run_id, '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).astimezone(BJ)
    minutes = t.hour * 60 + t.minute
    for h, m in SLOTS:
        if 0 <= minutes - (h * 60 + m) < SLOT_SPAN:
            return t.date(), f'{h:02d}:{m:02d}'
    return t.date(), '手动'


def price_cols(prefix, p):
    p = p or {}
    return {f'{prefix}_label': p.get('label'), f'{prefix}_fen': p.get('fen'), f'{prefix}_qualifier': p.get('qualifier')}


def real_promos(promos):
    """把「17元红包21:38」这类带剩余时间的条目当成「17元红包」（11-20修复前入库的数据里还有），剩余时间每次都变，会被当成优惠增减。"""
    out = {}
    for p in promos:
        text = strip_countdown(p['text'])
        out.setdefault(text, {**p, 'text': text})
    return list(out.values())


def offers_of(promos):
    """页面优惠展示：横幅里的标题已经出现在页面优惠行里就不重复；活动行（如送淘金币）记为可参加。"""
    promos = real_promos(promos)
    texts = [p['text'] for p in promos]
    out = []
    for p in promos:
        if p.get('source_type') == 'PROMOTION_BANNER' and any(p['text'] in t and t != p['text'] for t in texts):
            continue
        state = p['state']
        if state == 'unknown' and p.get('group_title') == '活动':
            state = 'available'
        out.append({'label': p['text'], 'state': state,
                    'evidence': p['text'] + ('（新客专享，看账号）' if p.get('account_specific') else '')})
    return out


def parser_version(obs):
    # 20:34那次已用新规则但还没写版本号，按新规则才有的account_specific字段认
    if 'page_coupon_rows' in obs:
        return 3  # 3：以页面上已享受、可再享两行为准
    if obs.get('parser_version'):
        return obs['parser_version']
    return 2 if any('account_specific' in p for p in obs.get('promos', [])) else 1


def capture_rows(rec, agent):
    """一条采集记录（observation.json）拆成DWD各表的行和要更新的维度。只做计算。"""
    key = {'run_id': rec['run_id'], 'watch_id': rec['watch_id']}
    pid = rec['product_id']
    bj_date, slot = slot_of(rec['run_id'])
    obs = rec.get('observation')
    seen = utc_dt(rec.get('observed_at'))
    when = {'observed_at': seen, 'bj_date': bj_date, 'slot': slot}
    cap = {**key, 'product_id': pid, 'shop_id': None, 'status': rec['status'], 'agent': agent, **when,
           'screenshot_path': (rec.get('screenshot') or {}).get('path')}
    out = {t: [] for t in CAPTURE_TABLES}
    out['dim_shop'], out['dim_product'], out['dim_sku'], out['dim_image'] = [], [], [], []
    out['dwd_item_capture'].append(cap)
    if not obs:
        return out
    shop, item, rank, belt = obs.get('shop') or {}, obs['item'], obs.get('rank') or {}, obs.get('campaign_belt') or {}
    cap.update(shop_id=shop.get('shopId'), title=item.get('title'), sales_text=item.get('sales_text'),
               **price_cols('price', obs['page_price'].get('price')),
               **price_cols('extra_price', obs['page_price'].get('extra_price')),
               rank_name=rank.get('rankName'), rank_type=rank.get('rankTypeName'), rank_number=rank.get('rankNumber'),
               belt_start=belt.get('start'), belt_end=belt.get('end'),
               detail_image_total=obs.get('detail_image_total'),
               dom_check_match=(obs.get('dom_check') or {}).get('match'), parser_version=parser_version(obs),
               # 页面这次没下发参数信息时为空，比较时跳过这次
               props_json=json.dumps(obs['props'], ensure_ascii=False) if 'props' in obs else None,
               promos_json=json.dumps(offers_of(obs['promos']), ensure_ascii=False))
    if shop.get('shopId'):
        out['dim_shop'].append({'shop_id': shop['shopId'], 'seller_id': shop.get('sellerId'),
                                'shop_name': shop.get('shopName'), 'seller_type': shop.get('sellerType'),
                                'first_seen_at': seen, 'last_seen_at': seen})
    out['dim_product'].append({'product_id': pid, 'shop_id': shop.get('shopId'), 'title': item.get('title'),
                               'first_seen_at': seen, 'last_seen_at': seen})
    for i, s in enumerate(obs['skus'], 1):
        out['dwd_sku_price'].append({**key, 'sku_id': s['sku_id'], 'seq': i, 'product_id': pid, **when, 'sku_name': s['name'],
                                     **price_cols('price', s['price']), **price_cols('sub_price', s['sub_price']),
                                     'stock_text': s['stock_text'], 'buy_limit': s['limit'],
                                     # 某一轮这个规格整个没采到价格，是没采到，不算改价
                                     'has_price': (s['price'] or {}).get('fen') is not None
                                                  or (s['sub_price'] or {}).get('fen') is not None})
        out['dim_sku'].append({'sku_id': s['sku_id'], 'product_id': pid, 'sku_name': s['name'],
                               'prop_path': s['prop_path'], 'first_seen_at': seen, 'last_seen_at': seen})
    for i, p in enumerate(obs['promos'], 1):
        out['dwd_promo'].append({**key, 'seq': i, 'product_id': pid, 'source_type': p['source_type'],
                                 'group_title': p['group_title'], 'promo_text': strip_countdown(p['text']),
                                 'raw_text': p['text'], 'sku_scope': p['sku_scope'], 'state': p['state'],
                                 'included_in_price': p['included_in_displayed_price'],
                                 'account_specific': p.get('account_specific')})
    roles = {}
    for i, im in enumerate(obs['images'], 1):
        ok = im['status'] == 'ok'
        out['dwd_image_occurrence'].append({**key, 'seq': i, 'product_id': pid, 'role': im['role'],
                                            'position': im['position'], 'sku_id': im['sku_id'], 'note': im.get('note'),
                                            'sha256': im.get('sha256') if ok else None, 'source_url': im['source_url'],
                                            'status': im['status'], 'downloaded_at': utc_dt(im.get('downloaded_at'))})
        roles.setdefault(im['role'], []).append(im.get('sha256') if ok else None)
        if ok:
            out['dim_image'].append({'sha256': im['sha256'], 'server_path': im['server_relative_path'],
                                     'byte_size': im['byte_size'], 'width': im['width'], 'height': im['height'],
                                     'format': im['format'], 'first_seen_at': seen})
    for role, col in FINGERPRINTS.items():
        shas = roles.get(role)
        # 有图没下载成功，不能判断这组图变没变
        cap[col] = hashlib.sha256(','.join(shas).encode()).hexdigest() if shas and None not in shas else None
    gallery = sorted((im for im in obs['images'] if im['role'] == 'gallery'), key=lambda im: im['position'])
    cap['cover_sha256'] = gallery[0].get('sha256') if gallery and gallery[0]['status'] == 'ok' else None
    return out


def price_text(s):
    return ' '.join(f"{s[f'{k}_label'] or ''}{s[f'{k}_fen'] / 100:g}" for k in ('price', 'sub_price')
                    if s[f'{k}_fen'] is not None)


def change_rows(caps):
    """同一个watch_id的全部capture_rows结果→变化事件。只比相邻两次成功采集；
    图片、首图、参数某次没拿到时，跟最近一次拿到的比。"""
    ok = sorted((c for c in caps if c['dwd_item_capture'][0]['status'] in OK_STATUS),
                key=lambda c: c['dwd_item_capture'][0]['observed_at'])
    out = []
    known = {}  # 最近一次拿到的首图、各角色指纹、参数
    for i, c in enumerate(ok):
        cur, skus = c['dwd_item_capture'][0], {s['sku_id']: s for s in c['dwd_sku_price']}
        if i:
            prev, old = ok[i - 1]['dwd_item_capture'][0], {s['sku_id']: s for s in ok[i - 1]['dwd_sku_price']}

            def add(kind, subject, before, after, diff=None, display=None):
                out.append({'run_id': cur['run_id'], 'watch_id': cur['watch_id'], 'change_type': kind,
                            'subject': subject, 'product_id': cur['product_id'], 'observed_at': cur['observed_at'],
                            'bj_date': cur['bj_date'], 'slot': cur['slot'], 'prev_run_id': prev['run_id'],
                            'prev_observed_at': prev['observed_at'], 'before_value': before, 'after_value': after,
                            'diff_fen': diff, 'display_changed': display})

            for sid, s in skus.items():
                o = old.get(sid)
                if not o:
                    add('规格新增', sid, None, s['sku_name'])
                elif any(o[k + '_fen'] is not None and s[k + '_fen'] is not None and
                         (o[k + '_fen'] != s[k + '_fen'] or o[k + '_label'] != s[k + '_label'])
                         for k in ('price', 'sub_price')):
                    both_sub = o['sub_price_fen'] is not None and s['sub_price_fen'] is not None
                    if both_sub and o['sub_price_fen'] != s['sub_price_fen']:
                        diff = s['sub_price_fen'] - o['sub_price_fen']
                    elif o['price_fen'] is not None and s['price_fen'] is not None:
                        diff = s['price_fen'] - o['price_fen']
                    else:
                        diff = None
                    add('改价', sid, price_text(o), price_text(s), diff, both_sub and (
                        o['sub_price_fen'] != s['sub_price_fen'] or o['sub_price_label'] != s['sub_price_label']))
            if i >= 2:  # 决定D14：连续两次成功采集都没出现才算下架
                for s in ok[i - 2]['dwd_sku_price']:
                    if s['sku_id'] not in old and s['sku_id'] not in skus:
                        add('规格下架', s['sku_id'], s['sku_name'], None)
            if prev['parser_version'] == cur['parser_version']:  # 识别规则不同（旧版会漏），优惠增减不可比
                a, b = ([x['label'] for x in json.loads(r['promos_json'])] for r in (prev, cur))
                for t in b:
                    if t not in a:
                        add('新优惠', t, None, t)
                for t in a:
                    if t not in b:
                        add('优惠结束', t, t, None)
            if known.get('cover') and cur['cover_sha256'] and known['cover'] != cur['cover_sha256']:
                add('换主图', 'cover', known['cover'], cur['cover_sha256'])
            for role, col in FINGERPRINTS.items():
                if known.get(col) and cur[col] and known[col] != cur[col]:
                    add('换图', role, known[col], cur[col])
            if known.get('props') is not None and cur['props_json'] is not None:
                pa, pb = ({x['title']: x['value'] for x in json.loads(p)} for p in (known['props'], cur['props_json']))
                for t in [*pb, *(t for t in pa if t not in pb)]:
                    if pa.get(t) != pb.get(t):
                        add('参数变化', t, pa.get(t), pb.get(t))
            if prev['belt_end'] != cur['belt_end']:
                add('横幅结束时间', 'belt_end', prev['belt_end'], cur['belt_end'])
        for k, col in (('cover', 'cover_sha256'), *((c_, c_) for c_ in FINGERPRINTS.values()), ('props', 'props_json')):
            if cur[col] is not None:
                known[k] = cur[col]
    return out


def mechanism_rows(vision, reviews):
    """vision：{sha256: 识图结果}；reviews：reviews.json。审核过的用审核结果。"""
    out = []
    for sha, v in vision.items():
        rv = reviews.get(sha)
        if rv and rv.get('mechs') is not None:
            mechs, source, verdict = rv['mechs'], '人工审核', rv.get('verdict')
        else:
            mechs, source, verdict = (v.get('output') or {}).get('mechanisms') or [], '模型', None
        for i, m in enumerate(mechs, 1):
            out.append({'sha256': sha, 'seq': i, 'source': source, 'model': v.get('model'), 'review_verdict': verdict,
                        'mech_type': m.get('type'), 'evidence_text': m.get('evidence_text'),
                        'amount_yuan': m.get('amount_yuan'), 'threshold_yuan': m.get('threshold_yuan'),
                        'quantity': m.get('quantity'), 'gifts_json': json.dumps(m.get('gifts') or [], ensure_ascii=False),
                        'applicable_spec': m.get('applicable_spec'),
                        'conditions_json': json.dumps(m.get('conditions') or [], ensure_ascii=False)})
    return out


def config_rows(watchlist, paused, meta, campaigns):
    items = [{'watch_id': r['watch_id'], 'product_id': r['product_id'], 'source_url': r['source_url'],
              'shop_hint': r.get('shop_hint') or None, 'category_hint': r.get('category_hint') or None,
              'paused': r['watch_id'] in paused, 'group_name': (meta.get(r['watch_id']) or {}).get('group') or None,
              'main_sku_id': (meta.get(r['watch_id']) or {}).get('main_sku') or None} for r in watchlist]
    camps, members = [], []
    for c in campaigns:
        camps.append({'campaign_id': c['id'], 'name': c['name'], 'brand': c.get('brand') or None,
                      'start_date': c['start'], 'end_date': c['end'],
                      'phases_json': json.dumps(c.get('phases') or [], ensure_ascii=False),
                      'shops_json': json.dumps(c.get('shops') or [], ensure_ascii=False)})
        excluded = set(c.get('excluded') or [])
        rows = {}
        for x in c.get('links') or []:
            rows[x['product_id']] = {'source': '指定商品', 'source_url': x['url'], 'shop_key': None,
                                     'first_day': None, 'best_rank': None}
        for pid, m in (c.get('members') or {}).items():
            rows.setdefault(pid, {'source': '店铺榜单', 'source_url': None, 'shop_key': m['shop'],
                                  'first_day': m['first'], 'best_rank': m['best']})
        for pid, r in rows.items():
            members.append({'campaign_id': c['id'], 'product_id': pid, **r, 'excluded': pid in excluded})
    return {'dim_watch_item': items, 'dim_campaign': camps, 'dim_campaign_product': members}


# ---- 数据库读写 ----

def insert(cur, table, rows, verb='INSERT'):
    if not rows:
        return
    cols = list(rows[0])
    sql = f"{verb} INTO {table} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})"
    cur.executemany(sql, [[r[c] for c in cols] for r in rows])


# 维度的当前值列：这次不比库里旧就用这次的（这次为空时保留旧值），否则保留旧值（旧值为空时用这次的）
DIM_VALUES = {'dim_shop': ('seller_id', 'shop_name', 'seller_type'), 'dim_product': ('shop_id', 'title'),
              'dim_sku': ('sku_name', 'prop_path')}


def upsert_dims(cur, rows):
    for t, values in DIM_VALUES.items():
        if not rows[t]:
            continue
        names = list(rows[t][0])
        newer = f'n.last_seen_at>={t}.last_seen_at'
        # 赋值从左到右生效，先改当前值，最后再改时间
        update = [f'{c}=IF({newer},COALESCE(n.{c},{t}.{c}),COALESCE({t}.{c},n.{c}))' for c in values]
        update += [f'first_seen_at=LEAST({t}.first_seen_at,n.first_seen_at)',
                   f'last_seen_at=GREATEST({t}.last_seen_at,n.last_seen_at)']
        cur.executemany(
            f"INSERT INTO {t} ({','.join(names)}) VALUES ({','.join(['%s'] * len(names))}) AS n "
            f"ON DUPLICATE KEY UPDATE {','.join(update)}",
            [[r[c] for c in names] for r in rows[t]])
    if rows['dim_image']:
        cols = list(rows['dim_image'][0])
        cur.executemany(
            f"INSERT INTO dim_image ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) AS n "
            f"ON DUPLICATE KEY UPDATE first_seen_at=LEAST(dim_image.first_seen_at,n.first_seen_at)",
            [[r[c] for c in cols] for r in rows['dim_image']])


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def load_files(conn, results, run_id=None):
    """files→ODS。返回这次涉及的（批次，watch_id）。"""
    full = Path(results) / 'full'
    runs = [full / run_id] if run_id else sorted(p for p in full.iterdir() if p.is_dir())
    keys, run_shas = [], set()
    with conn.cursor() as cur:
        for d in runs:
            b = read_json(d / 'batch.json')
            if b:
                insert(cur, 'ods_crawl_batch', [{
                    'run_id': d.name, 'source': b.get('source'), 'agent': b.get('agent'),
                    'started_at': utc_dt(b.get('started_at')), 'ended_at': utc_dt(b.get('ended_at')),
                    'stopped': b.get('stopped'), 'stopped_at': b.get('stopped_at'),
                    'raw_json': json.dumps(b, ensure_ascii=False)}], 'INSERT IGNORE')
            for f in sorted(d.glob('*/observation.json')):
                raw = f.read_text()
                r = json.loads(raw)
                comp = f.parent / 'components.json'
                insert(cur, 'ods_item_capture', [{
                    'run_id': r['run_id'], 'watch_id': r['watch_id'], 'product_id': r['product_id'],
                    'status': r['status'], 'login_state': r.get('login_state'), 'collector': r.get('collector'),
                    'started_at': utc_dt(r.get('started_at')), 'observed_at': utc_dt(r.get('observed_at')),
                    'ended_at': utc_dt(r.get('ended_at')), 'page_seconds': r.get('page_seconds'),
                    'image_seconds': r.get('image_seconds'), 'images_failed': r.get('images_failed'),
                    'screenshot_path': (r.get('screenshot') or {}).get('path'), 'verify_note': r.get('verify_note'),
                    'record_json': raw, 'components_json': comp.read_text() if comp.exists() else None}],
                    'INSERT IGNORE')
                keys.append((r['run_id'], r['watch_id']))
                for im in (r.get('observation') or {}).get('images') or []:
                    if im.get('status') == 'ok' and im.get('sha256'):
                        run_shas.add(im['sha256'])
        rank_glob = f'{slot_of(run_id)[0].isoformat()}/*.json' if run_id else '*/*.json'
        for f in sorted((Path(results) / 'rankings').glob(rank_glob)):
            raw = f.read_text()
            r = json.loads(raw)
            insert(cur, 'ods_shop_ranking', [{'rank_day': f.parent.name, 'key_hash': f.stem, 'shop_key': r['key'],
                                              'status': r['status'], 'read_at': utc_dt(r.get('read_at')),
                                              'raw_json': raw}], 'INSERT IGNORE')
        loaded_vision = set()
        if run_id:
            cur.execute('SELECT DISTINCT sha256 FROM ods_image_recognition')
            loaded_vision = {row[0] for row in cur.fetchall()}
        for f in sorted((Path(results) / 'vision').glob('*.json')):
            if run_id and f.stem in loaded_vision and f.stem not in run_shas:
                continue
            raw = f.read_text()
            v = json.loads(raw)
            insert(cur, 'ods_image_recognition', [{
                'sha256': v['sha256'], 'model': v['model'], 'prompt_sha256': v['prompt_sha256'],
                'status': v.get('status'), 'started_at': utc_dt(v.get('started_at')),
                'finished_at': utc_dt(v.get('finished_at')), 'returned_model': v.get('returned_model'),
                'cost_cny': v.get('standard_cost_cny'), 'raw_json': raw}], 'INSERT IGNORE')
    conn.commit()
    return keys


def rebuild(conn, keys):
    """ODS→DIM、DWD，逐条采集记录一个事务；再按watch_id重算变化事件。"""
    with conn.cursor() as cur:
        cur.execute('SELECT run_id, agent FROM ods_crawl_batch')
        agents = dict(cur.fetchall())
    for run_id, watch_id in keys:
        with conn.cursor() as cur:
            cur.execute('SELECT record_json FROM ods_item_capture WHERE run_id=%s AND watch_id=%s', (run_id, watch_id))
            rec = json.loads(cur.fetchone()[0])
            rows = capture_rows(rec, agents.get(run_id))
            for t in CAPTURE_TABLES:
                cur.execute(f'DELETE FROM {t} WHERE run_id=%s AND watch_id=%s', (run_id, watch_id))
                insert(cur, t, rows[t])
            upsert_dims(cur, rows)
        conn.commit()
    for watch_id in sorted({w for _, w in keys}):
        with conn.cursor() as cur:
            cur.execute('SELECT record_json FROM ods_item_capture WHERE watch_id=%s', (watch_id,))
            events = change_rows([capture_rows(json.loads(r[0]), None) for r in cur.fetchall()])
            cur.execute('DELETE FROM dwd_change_event WHERE watch_id=%s', (watch_id,))
            insert(cur, 'dwd_change_event', events)
        conn.commit()


def sync_state(conn, results, watchlist):
    """活动、登记表、代表规格、识图审核：整份替换。"""
    from collector.run import read_watchlist
    state = Path(results) / 'state'
    rows = config_rows(read_watchlist(watchlist), set(read_json(state / 'paused.json', [])),
                       read_json(state / 'meta.json', {}), read_json(state / 'campaigns.json', []))
    with conn.cursor() as cur:
        cur.execute('SELECT sha256, raw_json FROM ods_image_recognition ORDER BY finished_at')
        vision = {sha: json.loads(raw) for sha, raw in cur.fetchall()}  # 同一张图识别过多次时用最后一次
        rows['dim_image_mechanism'] = mechanism_rows(vision, read_json(state / 'reviews.json', {}))
        for t, r in rows.items():
            cur.execute(f'DELETE FROM {t}')
            insert(cur, t, r)
    conn.commit()


def init(database):
    from collector.dbconf import connect
    conn = connect(database=None)
    with conn.cursor() as cur:
        cur.execute(f'CREATE DATABASE IF NOT EXISTS {database} DEFAULT CHARACTER SET utf8mb4')
        cur.execute(f'USE {database}')
        sql = (Path(__file__).parent / 'warehouse.sql').read_text()
        sql = '\n'.join(line for line in sql.splitlines() if not line.lstrip().startswith('--'))
        for stmt in sql.split(';'):
            if stmt.strip():
                cur.execute(stmt)
    conn.commit()


def check(conn, results):
    """每一轮：文件里的商品记录数、库里ODS和DWD的条数，三者对不上就列出来。"""
    full = Path(results) / 'full'
    files = {d.name: len(list(d.glob('*/observation.json'))) for d in full.iterdir() if d.is_dir()}
    with conn.cursor() as cur:
        cur.execute('SELECT run_id, COUNT(*) FROM ods_item_capture GROUP BY run_id')
        ods = dict(cur.fetchall())
        cur.execute('SELECT run_id, COUNT(*) FROM dwd_item_capture GROUP BY run_id')
        dwd = dict(cur.fetchall())
    bad = [(r, files.get(r, 0), ods.get(r, 0), dwd.get(r, 0)) for r in sorted(set(files) | set(ods))
           if not files.get(r, 0) == ods.get(r, 0) == dwd.get(r, 0)]
    print(f'轮次{len(files)}，文件记录{sum(files.values())}，ODS{sum(ods.values())}，DWD{sum(dwd.values())}')
    for r in bad:
        print('对不上', *r)
    return not bad


def main():
    from collector.dbconf import DATABASE, connect
    p = argparse.ArgumentParser()
    p.add_argument('cmd', choices=('init', 'load', 'check'))
    p.add_argument('--run-id')
    p.add_argument('--results', default='results')
    p.add_argument('--watchlist', default='data/feasibility/watchlist.csv')
    a = p.parse_args()
    if a.cmd == 'init':
        return init(DATABASE)
    conn = connect()
    if a.cmd == 'load':
        rebuild(conn, load_files(conn, a.results, a.run_id))
        sync_state(conn, a.results, a.watchlist)
        print('入库完成', a.run_id or '全部')
    else:
        raise SystemExit(0 if check(conn, a.results) else 1)


if __name__ == '__main__':
    main()
