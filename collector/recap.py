"""复盘汇总：把每个商品的多次采集压成活动总览、按天日历、变动记录。

只做计算不读文件。输入是网页后台state里的商品结构（collector/web.py的build_state），变化事件来自MySQL的dwd_change_event，
网页首页和复盘Excel共用这一份结果。日期一律按北京时间算。
"""
from datetime import date, datetime, timedelta, timezone

BJ = timezone(timedelta(hours=8))


def day(iso):
    return datetime.fromisoformat(iso).astimezone(BJ).strftime('%Y-%m-%d')


def rep_sku(p, main_sku, times):
    """优先指定规格，否则选范围内最后一个有价时点的最低价规格。"""
    rows = []
    for s in p['skus']:
        within = [o for o in s['obs'] if o['time'] in times]
        if not within:
            continue
        row = {**s, 'name': within[-1].get('name') or s.get('name') or s['id']}
        if main_sku and main_sku in (s.get('sku_ids') or [s['id']]):
            return row, False
        rows.extend((o['time'], o['displayed'], row) for o in within)
    priced = [x for x in rows if x[1] is not None]
    if not priced:
        return max(rows, key=lambda x: x[0])[2] if rows else None, True
    latest = max(x[0] for x in priced)
    return min((x for x in priced if x[0] == latest), key=lambda x: x[1])[2], True


def runs_of(p):
    """商品级的每次采集：时间、页面优惠、当时的主图、首屏截图、优惠识别规则版本。"""
    info = {r['time']: r for r in p.get('runs') or []}
    offers = {t: r['offers'] for t, r in info.items() if 'offers' in r}
    for s in p['skus']:
        for o in s['obs']:
            offers.setdefault(o['time'], o.get('offers') or [])
    out = []
    for t in sorted(offers):
        run = info.get(t, {})
        cover = run.get('cover')
        if 'cover' not in run:
            for g in p.get('galleries') or []:
                if g['time'] <= t and g['images']:
                    cover = g['images'][0]
        out.append({'time': t, 'offers': [x['label'] for x in offers[t]], 'raw': offers[t], 'cover': cover,
                    'shot': info.get(t, {}).get('shot'), 'pv': info.get(t, {}).get('pv')})
    return out


def events_of(p, sku, runs):
    """每次采集比上一次的变化，按时间合成一条。变化在入库时已算好（collector/warehouse.py的change_rows），
    这里只挑复盘看的几类：代表规格显示价变了、另有几个规格显示价变了、页面优惠增减、换主图。"""
    shots = {r['time']: r['shot'] for r in runs}
    price = {o['time']: o for o in sku['obs']}
    ids = set(sku.get('sku_ids') or [sku['id']])  # 只差尺码合成一行的规格，价格历史一样，算一次
    out = {}
    for c in p.get('events') or []:
        e = out.setdefault(c['time'], {'product': p['id'], 'title': p['title'], 'from': c['from'], 'time': c['time'],
                                       'shot': shots.get(c['time']), 'price': None, 'others': 0, 'added': [],
                                       'removed': [], 'cover': None})
        if c['type'] == '改价' and c['display_changed']:
            a, b = price.get(c['from']), price.get(c['time'])
            if c['subject'] not in ids:
                e['others'] += 1
            elif a and b and not e['price']:
                e['price'] = {'label': b.get('displayed_label'), 'before_label': a.get('displayed_label'),
                              'before': a['displayed'], 'after': b['displayed'],
                              'diff': round(b['displayed'] - a['displayed'], 2)}
        elif c['type'] == '新优惠':
            e['added'].append(c['subject'])
        elif c['type'] == '优惠结束':
            e['removed'].append(c['subject'])
        elif c['type'] == '换主图':
            e['cover'] = {'before': c['before'], 'after': c['after']}
    return [e for _, e in sorted(out.items()) if e['price'] or e['others'] or e['added'] or e['removed'] or e['cover']]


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
        runs = runs_of(p)
        in_runs = [r for r in runs if inside(r['time'])]
        if not in_runs:
            continue  # 这个活动期内没采过它
        sku, auto = rep_sku(p, m.get('main_sku'), {r['time'] for r in in_runs})
        if not sku:
            sku = {'id': None, 'name': '未采到规格', 'obs': []}
            auto = False
        price = {o['time']: o for o in sku['obs'] if o['displayed'] is not None}
        evs = events_of(p, sku, runs)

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
        now = price.get(in_runs[-1]['time'])
        drop = round(base['displayed'] - low['displayed'], 2) if base and low else None
        pv = max(r['pv'] or 0 for r in in_runs)
        covers = unique(r['cover'] for r in in_runs if r['cover'])
        in_evs = [e for e in evs if inside(e['time'])]

        def point(o):
            return o and {'price': o['displayed'], 'label': o.get('displayed_label'), 'before': o.get('before'), 'time': o['time']}

        rows.append({
            'id': p['id'], 'watch_id': p.get('watch_id'), 'title': p['title'], 'shop': p.get('shop'),
            'group': m.get('group') or '', 'cover': in_runs[-1]['cover'],
            'priced_runs': len(seen), 'total_runs': len(in_runs), 'last_time': in_runs[-1]['time'],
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
