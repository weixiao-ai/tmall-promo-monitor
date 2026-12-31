"""外部合规数据源统一适配器（百倍规模广度监测轨道）。

把魔镜、蝉妈妈、炼丹炉、情报通或淘宝客官方接口导出的 JSON/CSV 商品价格快照，
归一化写成和 Chrome 扩展同结构的 results/full/<run_id>/<watch_id>/observation.json + batch.json，
供 collector/warehouse.py 统一写入阿里云 MySQL 分层表。

强约束（遵守 2026-11-13 决策）：
- 严格标注 collector='external_api'、source_provider、account_id='external:<provider>'、vip_status='not_applicable'；
- 不与 88VIP 扩展账号视角的价格混在一起比较，由下游按 account_id/collector 区分。
"""
import argparse
import csv
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from collector.run import read_watchlist, utc, write_json

PROVIDER_RE = re.compile(r'[a-z0-9_-]{1,30}')


def _to_fen(val):
    if val is None or val == '':
        return None
    if isinstance(val, int) and val >= 0:
        return val
    s = str(val).strip().lstrip('¥￥')
    if not s:
        return None
    try:
        return int(round(float(s) * 100))
    except ValueError:
        return None


def _price_obj(label, fen):
    if fen is None:
        return None
    text = f'{fen / 100:.2f}'.rstrip('0').rstrip('.')
    return {'label': label, 'fen': fen, 'text': text, 'qualifier': None}


def normalize_records(records, provider, watchlist_rows, run_id=None, observed_at=None):
    """把外部记录转为 observation 字典列表，跳过未登记的商品。"""
    if not PROVIDER_RE.fullmatch(provider or ''):
        raise ValueError('bad_provider')
    by_pid = {r['product_id']: r for r in watchlist_rows}
    run_id = run_id or datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    now_iso = observed_at or utc()
    grouped = {}
    for raw in records:
        pid = str(raw.get('product_id') or raw.get('item_id') or '').strip()
        row = by_pid.get(pid)
        if not row:
            continue
        grouped.setdefault(row['watch_id'], []).append((row, raw))

    out = []
    for wid, items in grouped.items():
        row = items[0][0]
        first = items[0][1]
        skus = []
        for idx, (_, r) in enumerate(items, 1):
            sid = str(r.get('sku_id') or f'ext_{idx}')
            price_fen = _to_fen(r.get('list_price_yuan') if r.get('list_price_yuan') not in (None, '') else r.get('price_yuan'))
            sub_fen = _to_fen(r.get('promo_price_yuan') if r.get('promo_price_yuan') not in (None, '') else r.get('displayed_price_yuan'))
            skus.append({
                'sku_id': sid,
                'name': str(r.get('sku_name') or '默认规格').strip(),
                'prop_path': None,
                'price': _price_obj(str(r.get('price_label') or '外部标价'), price_fen),
                'sub_price': _price_obj(str(r.get('promo_label') or '外部活动价'), sub_fen),
                'stock_text': str(r.get('stock_text') or '') or None,
                'limit': None,
            })
        obs = {
            'parser_version': 3,
            'detail_source': 'external_api',
            'item': {
                'item_id': row['product_id'],
                'title': str(first.get('title') or '').strip() or None,
                'sales_text': str(first.get('sales_text') or '').strip() or None,
            },
            'shop': {
                'shopId': str(first.get('shop_id') or '').strip() or None,
                'sellerId': str(first.get('seller_id') or '').strip() or None,
                'shopName': str(first.get('shop_name') or '').strip() or None,
                'sellerType': None,
            },
            'skus': skus,
            'page_price': {'price': skus[0]['price'] if skus else None, 'extra_price': skus[0]['sub_price'] if skus else None},
            'campaign_belt': {'start': None, 'end': None, 'countdown': None},
            'promos': [{'source_type': 'EXTERNAL_API', 'group_title': provider, 'text': str(p).strip(),
                        'sku_scope': 'product', 'state': 'unknown', 'included_in_displayed_price': 'unknown',
                        'account_specific': False}
                       for p in (first.get('promos') if isinstance(first.get('promos'), list)
                                 else [x for x in str(first.get('promos') or '').split(';') if x.strip()])],
            'page_coupon_rows': [],
            'images': [],
        }
        rec = {
            'run_id': run_id,
            'watch_id': wid,
            'product_id': row['product_id'],
            'source_url_sha256': hashlib.sha256(row['source_url'].encode()).hexdigest(),
            'started_at': now_iso,
            'observed_at': str(first.get('observed_at') or now_iso),
            'ended_at': utc(),
            'status': 'complete',
            'vip_status': 'not_applicable',
            'login_state': 'not_applicable',
            'collector': 'external_api',
            'source_provider': provider,
            'account_id': f'external:{provider}',
            'images_failed': 0,
            'observation': obs,
        }
        out.append(rec)
    return run_id, out


def import_external(records, provider, results_root, watchlist_path, run_id=None, after=None):
    rows = read_watchlist(Path(watchlist_path))
    run_id, obs_list = normalize_records(records, provider, rows, run_id=run_id)
    if not obs_list:
        return {'run_id': None, 'imported': 0}
    batch_dir = Path(results_root) / 'full' / run_id
    products = []
    for rec in obs_list:
        dest = batch_dir / rec['watch_id']
        dest.mkdir(parents=True, exist_ok=True)
        write_json(dest / 'observation.json', rec)
        products.append({
            'watch_id': rec['watch_id'],
            'product_id': rec['product_id'],
            'status': rec['status'],
            'login_state': rec['login_state'],
            'page_seconds': None,
            'image_seconds': 0,
            'images_failed': 0,
        })
    write_json(batch_dir / 'batch.json', {
        'run_id': run_id,
        'started_at': obs_list[0]['started_at'],
        'ended_at': utc(),
        'source': f'external:{provider}',
        'agent': provider,
        'account_id': f'external:{provider}',
        'products': products,
        'stopped': None,
        'stopped_at': None,
    })
    if after:
        after(run_id)
    return {'run_id': run_id, 'imported': len(obs_list)}


def load_input_file(path):
    p = Path(path)
    if p.suffix.lower() == '.json':
        data = json.loads(p.read_text(encoding='utf-8'))
        return data if isinstance(data, list) else data.get('records', [])
    with p.open('r', encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--provider', required=True, help='数据来源标识，如 mojing / chanmama / taoke')
    ap.add_argument('--input', required=True, help='JSON 或 CSV 文件路径')
    ap.add_argument('--results', default='results')
    ap.add_argument('--watchlist', default='data/feasibility/watchlist.csv')
    args = ap.parse_args()
    res = import_external(load_input_file(args.input), args.provider, args.results, args.watchlist)
    print(json.dumps(res, ensure_ascii=False))
