"""生成管理后台演示：demo/竞品监测后台演示.html（单文件，可直接发给别人用浏览器打开）。

数据全部来自真实文件，不补虚构数据：
- 价格、优惠、图片：data/monitor.sqlite3 和 data/images（那件OLAY商品）
- 监测清单：data/feasibility/watchlist.csv（其余商品还没采集，显示待首次采集）
- 图片识别：data/feasibility/historical-vision（Codex用百炼两个模型实际跑出的结果）
用法：python3 demo/build_app.py
"""
import base64
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_demo import ROUNDS, ROOT, build_excel, changes, load, short_name  # noqa: E402

sys.path.insert(0, str(ROOT))
from collector.recap import recap  # noqa: E402

OUT = Path(__file__).resolve().parent
VISION = ROOT / 'data/feasibility/historical-vision'
ROLE = {'sku_display': '规格图', 'gallery': '轮播图', 'detail': '详情图'}


def money(fen):
    return None if fen is None else fen / 100


def main():
    snaps = load()
    chg = changes(snaps)
    first = snaps[0]

    images, img_meta = {}, {}
    for s in snaps:
        for i in s['images']:
            if i['sha256'] not in images:
                data = (ROOT / 'data' / i['relative_path']).read_bytes()
                images[i['sha256']] = 'data:image/webp;base64,' + base64.b64encode(data).decode()
                img_meta[i['sha256']] = {'role': ROLE[i['role']], 'position': i['position'],
                                         'sku': short_name(s['variant_name']) if i['role'] == 'sku_display' else None}

    skus = {}
    for s in snaps:
        sku = skus.setdefault(s['sku_id'], {'id': s['sku_id'], 'name': short_name(s['variant_name']),
                                             'image': None, 'image_text': None, 'obs': []})
        img = next((i for i in s['images'] if i['role'] == 'sku_display'), None)
        if img and not sku['image']:
            sku['image'], sku['image_text'] = img['sha256'], img['observed_text']
        sku['obs'].append({'time': s['time'].isoformat(), 'method': ROUNDS[s['round']][1],
                           'before': money(s['before_price_fen']), 'displayed': money(s['displayed_price_fen']),
                           'coupon': money(s['estimated_coupon_price_fen']), 'activity': s['activity_name'],
                           'offers': None if not s['offers'] else [
                               {'label': o['label'], 'state': o['state'], 'evidence': o['evidence'],
                                'amount': money(o['amount_fen']), 'threshold': money(o['threshold_fen'])}
                               for o in s['offers']]})

    galleries = [{'time': s['time'].isoformat(),
                  'images': [i['sha256'] for i in s['images'] if i['role'] == 'gallery']}
                 for s in snaps if any(i['role'] == 'gallery' for i in s['images'])]

    batches = []
    for idx, (prefix, label) in enumerate(ROUNDS):
        rows = [s for s in snaps if s['round'] == idx]
        full = idx == 0
        batches.append({'id': f'B{idx + 1:03d}', 'time': rows[0]['time'].isoformat(), 'method': label,
                        'products': 1, 'skus': len(rows), 'images': sum(len(s['images']) for s in rows),
                        'status': 'done' if full else 'partial',
                        'note': {0: '4个规格的价格、优惠、规格图都采到了；轮播图只在最后一个规格时保存',
                                 1: '只读了当前选中的1个规格',
                                 2: '一次接口响应拿到4个规格的价格；没有采优惠和图片'}[idx]})

    olay_id = '13106528311'
    products = []
    with open(ROOT / 'data/feasibility/watchlist.csv', newline='') as f:
        for row in csv.DictReader(f):
            pid = row['product_id']
            if pid == olay_id:
                products.append({'id': pid, 'title': first['product_title'], 'shop': first['shop_name'],
                                 'status': 'active', 'collected': True, 'skus': list(skus.values()),
                                 'galleries': galleries, 'last': snaps[-1]['time'].isoformat()})
            else:
                products.append({'id': pid, 'title': None, 'shop': None, 'status': 'active',
                                 'collected': False, 'skus': [], 'galleries': [], 'last': None})

    reviews = []
    for sha, meta in img_meta.items():
        mx = json.loads((VISION / f'{sha}-qwen3.8-max.json').read_text())
        fl = json.loads((VISION / f'{sha}-qwen3.8-flash.json').read_text())
        reviews.append({'sha': sha, **meta, 'product': first['product_title'],
                        'max': {'output': mx['output'], 'cost': mx['standard_cost_cny'], 'seconds': mx['elapsed_seconds']},
                        'flash': {'output': fl['output'], 'status': fl['status'], 'cost': fl['standard_cost_cny'],
                                  'seconds': fl['elapsed_seconds']}})
    reviews.sort(key=lambda r: (r['role'] != '规格图', r['position']))

    change_rows = [{'sku': short_name(c['sku']['variant_name']), 'kind': c['kind'], 'before': c['before'],
                    'after': c['after'], 'diff': money(c['diff']), 'from': c['prev']['time'].isoformat(),
                    'to': c['sku']['time'].isoformat(), 'product': olay_id} for c in chg]

    xlsx = OUT / '竞品监测演示.xlsx'
    build_excel(snaps, chg, xlsx)
    data = {'products': products, 'changes': change_rows, 'batches': batches, 'reviews': reviews,
            'campaigns': [], 'recaps': {'all': recap(products)},
            'images': images, 'xlsx': base64.b64encode(xlsx.read_bytes()).decode()}
    page = (OUT / 'app_template.html').read_text(encoding='utf-8')
    page = page.replace('/*__DATA__*/null', json.dumps(data, ensure_ascii=False))
    out = OUT / '竞品监测后台演示.html'
    out.write_text(page, encoding='utf-8')
    print(json.dumps({'products': len(products), 'changes': len(change_rows), 'reviews': len(reviews),
                      'kb': out.stat().st_size // 1024}, ensure_ascii=False))


if __name__ == '__main__':
    main()
