"""用样例库生成演示：demo/竞品监测演示.html（单文件，可直接发给别人）和同名带图Excel。

只读 data/monitor.sqlite3 和 data/images，不联网、不写库。
用法：python3 demo/build_demo.py
"""
import base64
import html
import io
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Font, PatternFill
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent
BEIJING = timezone(timedelta(hours=8))
# 样例库里三批观察的来源，按observation_id前缀区分
ROUNDS = [('pilot', '页面读取'), ('dom', '页面读取（只采了1个规格）'), ('api', '接口读取（只采了价格）')]
STATE = {'applied': '已享', 'available': '可享', 'unknown': '未知'}


def yuan(fen):
    return None if fen is None else fen / 100


def fmt(fen):
    return '—' if fen is None else f'{fen / 100:,.2f}'.rstrip('0').rstrip('.')


def load():
    db = sqlite3.connect(f'file:{ROOT / "data/monitor.sqlite3"}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    snaps = []
    for s in db.execute('''SELECT s.*, v.platform_sku_id AS sku_id, sh.name AS shop_name
            FROM snapshots s JOIN variants v ON v.id=s.variant_id
            JOIN products p ON p.id=s.product_id JOIN shops sh ON sh.id=p.shop_id
            ORDER BY s.observed_at, s.id'''):
        d = dict(s)
        d['round'] = next(i for i, (prefix, _) in enumerate(ROUNDS) if d['observation_id'].startswith(prefix))
        d['time'] = datetime.fromisoformat(d['observed_at'].replace('Z', '+00:00')).astimezone(BEIJING)
        d['offers'] = [dict(o) for o in db.execute('SELECT * FROM offers WHERE snapshot_id=? ORDER BY id', (d['id'],))]
        d['images'] = [dict(i) for i in db.execute(
            '''SELECT ai.role, ai.position, ai.sha256, ai.relative_path, si.observed_text
               FROM archived_images ai JOIN snapshot_images si ON si.snapshot_id=ai.snapshot_id
                AND si.role=ai.role AND si.position=ai.position
               WHERE ai.snapshot_id=? AND ai.archive_status='ok' ORDER BY ai.role, ai.position''', (d['id'],))]
        snaps.append(d)
    db.close()
    return snaps


def sku_image(snap):
    return next((i for i in snap['images'] if i['role'] == 'sku_display'), None)


def short_name(name):
    return name.replace('大红瓶', '').replace('抗老', '')


def offers_text(snap):
    if not snap['offers']:
        return ''
    return '；'.join(f"{o['evidence']}（{STATE[o['state']]}）" for o in snap['offers'])


def changes(snaps):
    """同一规格相邻两次观察之间的价格和优惠变化。"""
    out, last = [], {}
    for s in snaps:
        prev = last.get(s['sku_id'])
        if prev:
            if prev['displayed_price_fen'] != s['displayed_price_fen']:
                out.append({'sku': s, 'prev': prev, 'kind': '补贴后价',
                            'before': fmt(prev['displayed_price_fen']), 'after': fmt(s['displayed_price_fen']),
                            'diff': s['displayed_price_fen'] - prev['displayed_price_fen']})
            if prev['before_price_fen'] != s['before_price_fen']:
                out.append({'sku': s, 'prev': prev, 'kind': '优惠前价',
                            'before': fmt(prev['before_price_fen']), 'after': fmt(s['before_price_fen']),
                            'diff': s['before_price_fen'] - prev['before_price_fen']})
            if s['offers']:  # 本次没采优惠时不判断优惠增减
                old = {o['label']: o for o in prev['offers']}
                new = {o['label']: o for o in s['offers']}
                for label in new.keys() - old.keys():
                    out.append({'sku': s, 'prev': prev, 'kind': '新出现的优惠', 'before': '—',
                                'after': f"{new[label]['evidence']}（{STATE[new[label]['state']]}）", 'diff': None})
                for label in old.keys() - new.keys():
                    out.append({'sku': s, 'prev': prev, 'kind': '不再显示的优惠', 'after': '—',
                                'before': f"{old[label]['evidence']}（{STATE[old[label]['state']]}）", 'diff': None})
        if s['offers'] or not prev:
            last[s['sku_id']] = s
        else:  # 只有价格的观察：价格用新的，优惠沿用上一次看到的做比较基准
            last[s['sku_id']] = {**s, 'offers': prev['offers']}
    return out


def build_excel(snaps, chg, path):
    wb = Workbook()
    ws = wb.active
    ws.title = '价格明细'
    head = ['采集时间（北京）', '采集方式', '店铺', '商品', '规格', 'SKU ID', '优惠前价', '补贴后价',
            '预计券后价', '活动', '优惠', '图上文字', '规格图']
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='1F2937')
        c.alignment = Alignment(vertical='center', horizontal='center')
    for w, col in zip([18, 22, 16, 30, 26, 16, 10, 10, 11, 20, 36, 40, 15], 'ABCDEFGHIJKLM'):
        ws.column_dimensions[col].width = w
    for r, s in enumerate(snaps, start=2):
        img = sku_image(s)
        ws.append([s['time'].strftime('%Y-%m-%d %H:%M'), ROUNDS[s['round']][1], s['shop_name'], s['product_title'],
                   s['variant_name'], s['sku_id'], yuan(s['before_price_fen']), yuan(s['displayed_price_fen']),
                   yuan(s['estimated_coupon_price_fen']), s['activity_name'] or '', offers_text(s) or '本次未采',
                   (img or {}).get('observed_text') or '', '' if img else '本次未采图'])
        ws.row_dimensions[r].height = 80
        for c in ws[r]:
            c.alignment = Alignment(vertical='center', wrap_text=True)
        if img:  # 只插入这一次观察自己归档的图，不拿别的批次的图顶替
            pil = Image.open(ROOT / 'data' / img['relative_path']).convert('RGB')
            pil.thumbnail((100, 100))
            buf = io.BytesIO()
            pil.save(buf, 'PNG')
            buf.seek(0)
            ws.add_image(XLImage(buf), f'M{r}')
    ws.freeze_panes = 'A2'

    ws2 = wb.create_sheet('变化')
    ws2.append(['规格', '变化项', '上一次时间', '上一次', '这一次时间', '这一次', '差额（元）'])
    for c in ws2[1]:
        c.font = Font(bold=True)
    for w, col in zip([26, 16, 18, 30, 18, 30, 12], 'ABCDEFG'):
        ws2.column_dimensions[col].width = w
    for c in chg:
        ws2.append([c['sku']['variant_name'], c['kind'], c['prev']['time'].strftime('%m-%d %H:%M'), c['before'],
                    c['sku']['time'].strftime('%m-%d %H:%M'), c['after'], yuan(c['diff'])])
    wb.save(path)


def build_html(snaps, chg, xlsx_bytes):
    e = html.escape
    blobs = {}
    for s in snaps:
        for i in s['images']:
            if i['sha256'] not in blobs:
                data = (ROOT / 'data' / i['relative_path']).read_bytes()
                blobs[i['sha256']] = 'data:image/webp;base64,' + base64.b64encode(data).decode()
    skus = {}
    for s in snaps:
        skus.setdefault(s['sku_id'], []).append(s)
    first, last = snaps[0], snaps[-1]

    price_changes = [c for c in chg if c['diff'] is not None]
    alert_rows = ''.join(
        f"<tr><td>{e(short_name(c['sku']['variant_name']))}</td><td>{c['kind']}</td>"
        f"<td class='num'>{c['before']}</td><td class='num'>{c['after']}</td>"
        f"<td class='num {'down' if (c['diff'] or 0) < 0 else 'up'}'>"
        f"{'' if c['diff'] is None else ('%+.2f' % (c['diff'] / 100)).rstrip('0').rstrip('.')}</td>"
        f"<td class='muted'>{c['prev']['time']:%H:%M} → {c['sku']['time']:%H:%M}</td></tr>" for c in chg)

    cards = ''
    for sku_id, rows in skus.items():
        img = next((sku_image(r) for r in rows if sku_image(r)), None)
        trs = ''
        for r in rows:
            offers = ''.join(f"<span class='tag {o['state']}'>{e(o['evidence'])}·{STATE[o['state']]}</span>"
                             for o in r['offers']) or "<span class='muted'>本次未采</span>"
            trs += (f"<tr><td>{r['time']:%H:%M}<div class='muted small'>{ROUNDS[r['round']][1]}</div></td>"
                    f"<td class='num'>{fmt(r['before_price_fen'])}</td>"
                    f"<td class='num strong'>{fmt(r['displayed_price_fen'])}</td>"
                    f"<td class='num'>{fmt(r['estimated_coupon_price_fen'])}</td><td>{offers}</td></tr>")
        pic = (f"<img src='{blobs[img['sha256']]}' alt='规格图' loading='lazy'>" if img else '')
        text = e(img['observed_text']) if img and img['observed_text'] else ''
        cards += f"""<article class='card'>
  <div class='sku-head'>{pic}
    <div><h3>{e(short_name(rows[0]['variant_name']))}</h3>
      <div class='muted small'>SKU {sku_id}</div>
      {f"<p class='imgtext'><b>图上文字</b>{text}</p>" if text else ''}</div></div>
  <div class='scroll'><table><thead><tr><th>时间</th><th class='num'>优惠前</th><th class='num'>补贴后</th>
    <th class='num'>预计券后</th><th>优惠</th></tr></thead><tbody>{trs}</tbody></table></div>
</article>"""

    gallery_snaps = [s for s in snaps if any(i['role'] == 'gallery' for i in s['images'])]
    sets = [[i['sha256'] for i in s['images'] if i['role'] == 'gallery'] for s in gallery_snaps]
    same = all(x == sets[0] for x in sets)
    gallery = ''.join(f"<figure><img src='{blobs[h]}' alt='轮播图{n}' loading='lazy'><figcaption>第{n}张</figcaption></figure>"
                      for n, h in enumerate(sets[-1], 1))
    times = '、'.join(f"{s['time']:%H:%M}" for s in gallery_snaps)
    xlsx_uri = ('data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,'
                + base64.b64encode(xlsx_bytes).decode())

    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>竞品监测演示</title>
<style>
:root{{--bg:#f6f5f2;--card:#fff;--line:#e4e2dc;--text:#1c1b19;--muted:#6b6862;--accent:#b4232a;
--down:#17803d;--up:#b4232a;--applied:#e8f3ec;--available:#fdf3dc}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 -apple-system,"PingFang SC","HarmonyOS Sans SC","Microsoft YaHei",sans-serif}}
main{{max-width:1080px;margin:0 auto;padding:32px 16px 64px}}
header h1{{font-size:26px;margin:0 0 4px}} h2{{font-size:18px;margin:40px 0 12px}} h3{{font-size:16px;margin:0}}
.muted{{color:var(--muted)}} .small{{font-size:12px}} .strong{{font-weight:600}}
.meta{{display:flex;flex-wrap:wrap;gap:8px 24px;margin:12px 0 0;color:var(--muted);font-size:13px}}
.btn{{display:inline-block;margin-top:16px;padding:10px 18px;min-height:44px;background:var(--text);color:#fff;border-radius:8px;
text-decoration:none;font-weight:600;transition:background .15s}} .btn:hover{{background:#3a3833}}
.btn:focus-visible{{outline:3px solid var(--accent);outline-offset:2px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:16px}}
.scroll{{overflow-x:auto}} table{{width:100%;border-collapse:collapse;font-size:14px}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{font-size:12px;color:var(--muted);font-weight:600;white-space:nowrap}} tr:last-child td{{border-bottom:0}}
.num{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
.down{{color:var(--down);font-weight:600}} .up{{color:var(--up);font-weight:600}}
.tag{{display:inline-block;margin:0 6px 4px 0;padding:2px 8px;border-radius:999px;font-size:12px;background:#eee}}
.tag.applied{{background:var(--applied)}} .tag.available{{background:var(--available)}}
.sku-head{{display:flex;gap:16px;align-items:flex-start;margin-bottom:12px}}
.sku-head img{{width:104px;height:104px;object-fit:cover;border-radius:8px;border:1px solid var(--line);flex:none}}
.imgtext{{margin:8px 0 0;font-size:13px}} .imgtext b{{display:inline-block;margin-right:8px;font-size:12px;color:var(--muted)}}
.note{{background:#fff8e6;border:1px solid #f0dca8;border-radius:12px;padding:12px 16px;font-size:14px;margin-top:12px}}
.gallery{{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px}}
figure{{margin:0}} figure img{{width:100%;aspect-ratio:1;object-fit:cover;border-radius:8px;border:1px solid var(--line)}}
figcaption{{font-size:12px;color:var(--muted);margin-top:4px}}
ul{{padding-left:20px;margin:8px 0}}
</style></head><body><main>
<header>
  <h1>竞品监测演示</h1>
  <div class="muted">这是用真实采到的一件商品做的样例，用来说明正式版每天能看到什么。</div>
  <div class="meta"><span>店铺：{e(first['shop_name'])}</span><span>商品：{e(first['product_title'])}</span>
  <span>规格数：{len(skus)}</span><span>采集时间：{first['time']:%Y-%m-%d %H:%M} 到 {last['time']:%H:%M}（北京时间）</span></div>
  <a class="btn" href="{xlsx_uri}" download="竞品监测演示.xlsx">下载带图Excel</a>
</header>

<h2>一、发生了什么变化</h2>
<div class="card"><div class="scroll"><table><thead><tr><th>规格</th><th>变化项</th><th class="num">上一次</th>
<th class="num">这一次</th><th class="num">差额（元）</th><th>时间</th></tr></thead><tbody>{alert_rows}</tbody></table></div></div>
<div class="note">{len(price_changes)}处价格变化都是补贴后价少了60元，优惠前价没有变，差额正好等于页面上的满480减60。
也就是说，前一次页面显示的补贴后价还没有扣这笔满减，后一次扣了。这种变化系统会标出来，是商家调了价，还是页面的算法或账号的领券状态变了，需要人来判断。</div>

<h2>二、每个规格的价格和优惠</h2>
{cards}

<h2>三、商品轮播图</h2>
<div class="card"><p class="muted" style="margin-top:0">在{times}各保存了一次图片文件。{'两次的5张图内容完全一样，没有换图。' if same else '两次的图片内容不一样，商家换过图。'}
判断依据是图片文件本身，而不是图片链接，所以商家在同一个链接下换图也能发现。</p>
<div class="gallery">{gallery}</div></div>

<h2>四、这个演示和正式版的差别</h2>
<div class="card"><ul>
<li>演示里的数据是人工在浏览器里采的，只有1件商品、1天。正式版会按商品清单每天自动采3次。</li>
<li>演示里的图上文字是人工读的。正式版用图片识别自动读，读完由人确认。</li>
<li>有两次观察没有采全（一次只采了1个规格，一次只采了价格），页面上都如实标了出来，没有用旧数据补。</li>
</ul></div>
</main></body></html>"""


def main():
    snaps = load()
    chg = changes(snaps)
    xlsx = OUT / '竞品监测演示.xlsx'
    build_excel(snaps, chg, xlsx)
    page = OUT / '竞品监测演示.html'
    page.write_text(build_html(snaps, chg, xlsx.read_bytes()), encoding='utf-8')
    print(json.dumps({'snapshots': len(snaps), 'changes': len(chg),
                      'html_kb': page.stat().st_size // 1024, 'xlsx_kb': xlsx.stat().st_size // 1024}, ensure_ascii=False))


if __name__ == '__main__':
    main()
