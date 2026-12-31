"""监测活动排期：只做计算不读文件，日期都是北京时间的YYYY-MM-DD。

一个活动锁定若干店铺（店铺链接＋店内搜索词＋取前几名）和若干指定商品链接。
采集窗口从活动开始前PRE_DAYS天到活动结束：活动前每天采一次，活动期内按活动策略（full全量每轮，smart智能分层），窗口外不采。
每天读一次店铺销量榜，进榜的商品加入活动，掉榜的继续采到活动结束（2026-11-20用户定）。
smart策略（2026-12-31）：指定核心链接、榜单前core_top名（默认5）以及今日列表页标面价/名次异动的商品每轮都采；
其余长尾榜单商品每天只采1轮，在保证核心与异动不漏的前提下减少详情页访问量。
"""
from datetime import date, timedelta
from urllib.parse import urlsplit

PRE_DAYS = 7
DEFAULT_CORE_TOP = 5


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


def core_products(c):
    """智能分层下的核心商品：指定链接 + 历史最好名次进过前core_top名的榜单商品。"""
    top = int(c.get('core_top') or DEFAULT_CORE_TOP)
    link_ids = {x['product_id'] for x in c['links']}
    excluded = set(c.get('excluded') or [])
    out = set(link_ids)
    for pid, m in (c.get('members') or {}).items():
        if int(m.get('best') or 999) <= top:
            out.add(pid)
    return out - excluded


def item_tiers(campaigns, today, list_changed=None):
    """返回当日各商品优先级标签（core > changed > longtail），供任务队列优先派发。"""
    changed = set(list_changed or [])
    rank = {'core': 0, 'changed': 1, 'longtail': 2}
    tiers = {}

    def put(pid, tier):
        if pid not in tiers or rank[tier] < rank[tiers[pid]]:
            tiers[pid] = tier

    for c in campaigns:
        st = stage(c, today)
        if st not in ('pre', 'live'):
            continue
        cores = core_products(c) if c.get('cadence') == 'smart' else set(products(c))
        for pid in products(c):
            if pid in cores:
                put(pid, 'core')
            elif pid in changed:
                put(pid, 'changed')
            else:
                put(pid, 'longtail')
    return tiers


def due_products(campaigns, today, collected_today, list_changed=None):
    changed = set(list_changed or [])
    live, pre = [], []
    for c in campaigns:
        st = stage(c, today)
        if st == 'live':
            if c.get('cadence') == 'smart':
                cores = core_products(c)
                for pid in products(c):
                    if pid in cores or pid in changed or pid not in collected_today:
                        live.append(pid)
            else:
                live += products(c)
        elif st == 'pre':
            pre += [pid for pid in products(c) if pid not in collected_today]
    return list(dict.fromkeys(live + pre))


def diff_ranking(prev_items, curr_items, rank_jump=3):
    """对比同一店铺上次与本次销量榜，筛出新进榜、标面价变化或名次大幅跃升的商品。"""
    prev = {str(x['itemId']): x for x in (prev_items or []) if x.get('itemId')}
    changed_ids, details = [], {}
    for x in curr_items or []:
        pid = str(x.get('itemId') or '')
        if not pid:
            continue
        old = prev.get(pid)
        curr_price = str(x.get('priceText') or '').strip()
        curr_rank = int(x.get('rank') or 0)
        if not old:
            changed_ids.append(pid)
            details[pid] = {'reason': 'new', 'price': curr_price, 'rank': curr_rank}
            continue
        prev_price = str(old.get('priceText') or '').strip()
        prev_rank = int(old.get('rank') or 0)
        if curr_price and prev_price and curr_price != prev_price:
            changed_ids.append(pid)
            details[pid] = {'reason': 'price', 'prev_price': prev_price, 'price': curr_price, 'rank': curr_rank}
        elif prev_rank and curr_rank and abs(prev_rank - curr_rank) >= rank_jump:
            changed_ids.append(pid)
            details[pid] = {'reason': 'rank', 'prev_rank': prev_rank, 'rank': curr_rank, 'price': curr_price}
    return {'changed_ids': list(dict.fromkeys(changed_ids)), 'details': details}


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
            for it in items:
                if it['rank'] > s['top']:
                    continue
                m = c['members'].get(it['itemId'])
                if m:
                    m['best'] = min(m['best'], it['rank'])
                else:
                    c['members'][it['itemId']] = {'shop': key, 'first': today, 'best': it['rank']}
                    new.append(it['itemId'])
    return list(dict.fromkeys(new))
