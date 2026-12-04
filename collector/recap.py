"""复盘汇总：把每个商品的多次采集压成活动总览、按天日历、变动记录。

只做计算不读文件。输入是网页后台state里的商品结构（collector/web.py的build_state），
网页首页和复盘Excel共用这一份结果。日期一律按北京时间算。
"""
from datetime import date, datetime, timedelta, timezone

BJ = timezone(timedelta(hours=8))


def day(iso):
    return datetime.fromisoformat(iso).astimezone(BJ).strftime('%Y-%m-%d')


def rep_sku(p, main_sku):
    """代表规格：手动指定的优先；没指定就取最近一次价格最低的那一行。返回（规格行，是否自动选的）。"""
    rows = [s for s in p['skus'] if s['obs']]
    for s in rows:
        if main_sku and main_sku in (s.get('sku_ids') or [s['id']]):
            return s, False
    priced = [s for s in rows if s['obs'][-1]['displayed'] is not None]
    return (min(priced, key=lambda s: s['obs'][-1]['displayed']) if priced else rows[0] if rows else None), True


def runs_of(p):
    """商品级的每次采集：时间、页面优惠、当时的主图、首屏截图、优惠识别规则版本。"""
    info = {r['time']: r for r in p.get('runs') or []}
    offers = {}
    for s in p['skus']:
        for o in s['obs']:
            offers.setdefault(o['time'], o.get('offers') or [])
    out = []
    for t in sorted(offers):
        cover = None
        for g in p.get('galleries') or []:
            if g['time'] <= t and g['images']:
                cover = g['images'][0]
        out.append({'time': t, 'offers': [x['label'] for x in offers[t]], 'raw': offers[t], 'cover': cover,
                    'shot': info.get(t, {}).get('shot'), 'pv': info.get(t, {}).get('pv')})
    return out


def unique(items):
    return list(dict.fromkeys(items))


def recap(products, campaign=None, meta=None, reviewed=None):
    """campaign为空时汇总全部数据，此时没有「活动前价格」。"""
    start, end = (campaign or {}).get('start'), (campaign or {}).get('end')

    def inside(t):
        return (not start or day(t) >= start) and (not end or day(t) <= end)

    rows, events, all_days = [], [], set()
    for p in products:
        if not p.get('collected'):
            continue
        m = (meta or {}).get(p.get('watch_id')) or {}
        sku, auto = rep_sku(p, m.get('main_sku'))
        if not sku:
            continue
        price = {o['time']: o for o in sku['obs'] if o['displayed'] is not None}
        runs = runs_of(p)
        in_runs = [r for r in runs if inside(r['time'])]
        if not in_runs:
            continue  # 这个活动期内没采过它
        moved = {}  # 代表规格以外，每次采集有多少个规格改了价
        for s in p['skus']:
            if s is sku:
                continue
            for a, b in zip(s['obs'], s['obs'][1:]):
                if a['displayed'] is not None and b['displayed'] is not None and a['displayed'] != b['displayed']:
                    moved[b['time']] = moved.get(b['time'], 0) + len(s.get('sku_ids') or [1])
        evs = []
        for prev, cur in zip(runs, runs[1:]):
            a, b = price.get(prev['time']), price.get(cur['time'])
            e = {'product': p['id'], 'title': p['title'], 'from': prev['time'], 'time': cur['time'], 'shot': cur['shot'],
                 'price': None, 'others': moved.get(cur['time'], 0), 'added': [], 'removed': [], 'cover': None}
            if a and b and (a['displayed'] != b['displayed'] or a.get('displayed_label') != b.get('displayed_label')):
                e['price'] = {'label': b.get('displayed_label'), 'before_label': a.get('displayed_label'),
                              'before': a['displayed'], 'after': b['displayed'],
                              'diff': round(b['displayed'] - a['displayed'], 2)}
            if prev['pv'] == cur['pv']:  # 两次的优惠识别规则不同时，优惠增减不可比
                e['added'] = [x for x in cur['offers'] if x not in prev['offers']]
                e['removed'] = [x for x in prev['offers'] if x not in cur['offers']]
            if prev['cover'] and cur['cover'] and prev['cover'] != cur['cover']:
                e['cover'] = {'before': prev['cover'], 'after': cur['cover']}
            if e['price'] or e['others'] or e['added'] or e['removed'] or e['cover']:
                evs.append(e)

        days = {}
        for r in runs:
            o = price.get(r['time']) or {}
            days.setdefault(day(r['time']), {'runs': []})['runs'].append({
                'time': r['time'], 'price': o.get('displayed'), 'label': o.get('displayed_label'),
                'before': o.get('before'), 'offers': r['raw'], 'shot': r['shot'], 'cover': r['cover'], 'pv': r['pv']})
        last = None
        for k in sorted(days):
            d = days[k]
            ps = [x['price'] for x in d['runs'] if x['price'] is not None]
            d['price'] = min(ps) if ps else None  # 一天采几次，格子里放当天最低的
            d['label'] = next((x['label'] for x in d['runs'] if ps and x['price'] == d['price']), None)
            d['varied'] = len(set(ps)) > 1
            d['trend'] = None if not ps or last is None or d['price'] == last else 'down' if d['price'] < last else 'up'
            last = d['price'] if ps else last
            today = [e for e in evs if day(e['time']) == k]
            d['promo'] = any(e['added'] or e['removed'] for e in today)
            d['cover'] = any(e['cover'] for e in today)

        seen = [o for t, o in sorted(price.items()) if inside(t)]
        earlier = [o for t, o in sorted(price.items()) if start and day(t) < start]
        base = earlier[-1] if earlier else None
        low = min(seen, key=lambda o: o['displayed']) if seen else None  # 并列时取最早出现的那次
        now = seen[-1] if seen else None
        drop = round(base['displayed'] - low['displayed'], 2) if base and low else None
        pv = max(r['pv'] or 0 for r in in_runs)
        covers = unique(r['cover'] for r in in_runs if r['cover'])
        in_evs = [e for e in evs if inside(e['time'])]

        def point(o):
            return o and {'price': o['displayed'], 'label': o.get('displayed_label'), 'before': o.get('before'), 'time': o['time']}

        rows.append({
            'id': p['id'], 'watch_id': p.get('watch_id'), 'title': p['title'], 'shop': p.get('shop'),
            'group': m.get('group') or '', 'cover': covers[-1] if covers else None,
            'rep': {'id': sku['id'], 'name': sku['name'], 'auto': auto},
            'baseline': point(base), 'low': point(low), 'now': point(now), 'drop': drop,
            'drop_pct': round(drop / base['displayed'] * 100, 1) if drop is not None and base['displayed'] else None,
            # 旧识别规则会漏优惠，只用这段时间里最新规则采到的
            'used': unique(x for r in in_runs if (r['pv'] or 0) == pv for x in r['offers']),
            'image_mechs': unique(f"{x.get('type')}：{x.get('evidence_text')}" for sha in covers
                                  if ((reviewed or {}).get(sha) or {}).get('verdict') == 'ok'
                                  for x in reviewed[sha].get('mechs') or []),
            'promo_changes': sum(1 for e in in_evs if e['added'] or e['removed']),
            'cover_changes': sum(1 for e in in_evs if e['cover']),
            'days': {k: v for k, v in days.items() if (not start or k >= start) and (not end or k <= end)}})
        events.extend(in_evs)
        all_days.update(rows[-1]['days'])

    span = []
    if all_days:
        d, stop = date.fromisoformat(min(all_days)), date.fromisoformat(max(all_days))
        while d <= stop:  # 中间没采到的日子也留一列，空着比跳过去更不容易看错
            span.append(d.isoformat())
            d += timedelta(days=1)
    events.sort(key=lambda e: e['time'], reverse=True)
    return {'rows': rows, 'days': span, 'events': events}
