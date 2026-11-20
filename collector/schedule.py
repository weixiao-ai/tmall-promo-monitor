"""监测活动排期：只做计算不读文件，日期都是北京时间的YYYY-MM-DD。

一个活动锁定若干店铺（店铺链接＋店内搜索词＋取前几名）和若干指定商品链接。
采集窗口从活动开始前PRE_DAYS天到活动结束：活动前每天采一次，活动期内每轮都采，窗口外不采。
每天读一次店铺销量榜，进榜的商品加入活动，掉榜的继续采到活动结束（2026-11-20用户定）。
"""
from datetime import date, timedelta
from urllib.parse import urlsplit

PRE_DAYS = 7


def stage(c, today):
    pre_start = (date.fromisoformat(c['start']) - timedelta(days=PRE_DAYS)).isoformat()
    if today < pre_start:
        return 'waiting'
    if today < c['start']:
        return 'pre'
    return 'live' if today <= c['end'] else 'ended'


def shop_key(url, keyword):
    return urlsplit(url).hostname + '|' + keyword.strip()


def products(c):
    """活动要采的商品编号：指定链接在前，榜单进来的按首次进榜先后，去掉排除的。"""
    ids = [x['product_id'] for x in c['links']]
    ids += [pid for pid, m in sorted(c['members'].items(), key=lambda kv: (kv[1]['first'], kv[1]['best']))]
    out = []
    for pid in ids:
        if pid not in out and pid not in c['excluded']:
            out.append(pid)
    return out


def due_products(campaigns, today, collected_today):
    live, pre = [], []
    for c in campaigns:
        st = stage(c, today)
        if st == 'live':
            live += products(c)
        elif st == 'pre':
            pre += [pid for pid in products(c) if pid not in collected_today]
    return list(dict.fromkeys(live + pre))


def shops_due(campaigns, today, read_today):
    out = {}
    for c in campaigns:
        if stage(c, today) not in ('pre', 'live'):
            continue
        for s in c['shops']:
            key = shop_key(s['url'], s['keyword'])
            if key not in read_today and key not in out:
                out[key] = {'key': key, 'url': s['url'], 'keyword': s['keyword']}
    return list(out.values())


def apply_ranking(campaigns, key, items, today):
    """读到一家店的榜后，更新在采集窗口里、锁定了这家店的活动。返回这次新进来的商品编号。"""
    new = []
    for c in campaigns:
        if stage(c, today) not in ('pre', 'live'):
            continue
        for s in c['shops']:
            if shop_key(s['url'], s['keyword']) != key:
                continue
            for it in items[:s['top']]:
                m = c['members'].get(it['itemId'])
                if m:
                    m['best'] = min(m['best'], it['rank'])
                else:
                    c['members'][it['itemId']] = {'shop': key, 'first': today, 'best': it['rank']}
                    new.append(it['itemId'])
    return list(dict.fromkeys(new))
