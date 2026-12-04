"""接收Chrome扩展上传的商品页数据（2026-11-14起的采集方式）。

扩展装在正常打开的Chrome里，按时打开商品页，读首屏数据、页面优惠行、详情图链接、首屏截图，
每采完一个商品POST一次，一轮结束再POST一次。服务器在这里解析、下载原图、写成和以前一样的
results/full/<批次>/<watch_id>/observation.json，网页、复盘、识图、飞书都不用改。

鉴权：扩展和服务器共用一把密钥（服务器 /root/.config/tmall-feasibility/ingest-key），
每个请求带时间戳和HMAC签名，签名覆盖方法、路径和请求体哈希，5分钟内有效，同一签名只能用一次。
页面文字只用来核对价格，不保存。
"""
import base64
import binascii
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import re
import time
from pathlib import Path

from collector.collect_once import build_observation
from collector.extract import original_image_url
from collector.run import utc, write_json

RUN_RE = re.compile(r'\d{8}T\d{6}Z')
WID_RE = re.compile(r'w\d{1,4}')
AGENT_RE = re.compile(r'[a-z0-9-]{1,20}')  # 哪台电脑采的，如mac、server
STATUSES = {'ok', 'login_required', 'verification_required', 'login_unconfirmed', 'data_not_found', 'error',
            'interrupted'}  # interrupted：采集用的电脑中途睡眠，这一轮没跑完
MAX_SHOT = 3 * 1024 * 1024
WINDOW = 300


def sign(key, ts, method, path, body):
    msg = f"{ts}\n{method}\n{path}\n{hashlib.sha256(body).hexdigest()}".encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def verify(key, headers, method, path, body, now=None, seen=None):
    """不通过就抛PermissionError。seen记录用过的签名，防止原样重放。"""
    ts, sig = headers.get('X-Ts'), headers.get('X-Sig')
    if not ts or not sig or not ts.isdigit():
        raise PermissionError('missing_signature')
    now = time.time() if now is None else now
    if abs(now - int(ts)) > WINDOW:
        raise PermissionError('stale_request')
    if not hmac.compare_digest(sign(key, ts, method, path, body), sig):
        raise PermissionError('bad_signature')
    if seen is not None:
        if sig in seen:
            raise PermissionError('replayed_request')
        seen.add(sig)


class Ingest:
    def __init__(self, results, rows, archive, after=None, due=None):
        """results：results目录；rows：返回登记过、没暂停的商品的函数，用来核对上传；archive：下载原图的函数；
        after：一轮结束后调用，参数是批次号；due：返回这一轮要采的商品的函数，不给就是rows。"""
        self.root = Path(results)
        self.rows = rows
        self.due = due or rows
        self.archive = archive
        self.after = after

    def watchlist(self):
        return [{k: r[k] for k in ('watch_id', 'product_id', 'source_url')} for r in self.due()]

    def _dest(self, run_id, watch_id=None):
        if not isinstance(run_id, str) or not RUN_RE.fullmatch(run_id):
            raise ValueError('bad_run_id')
        d = self.root / 'full' / run_id
        if watch_id is not None:
            if not isinstance(watch_id, str) or not WID_RE.fullmatch(watch_id):
                raise ValueError('bad_watch_id')
            d = d / watch_id
        return d

    def _archive_images(self, images):
        """同一次采集内多尺码共用同一张色卡图时按原图链接去重并并发下载，保留每条规格关联。"""
        if not images:
            return []
        unique, keys = {}, []
        for o in images:
            try:
                k = original_image_url(o['source_url'])
            except ValueError:
                k = o['source_url']
            keys.append(k)
            unique.setdefault(k, dict(o))
        if len(unique) == 1:
            k, sample = next(iter(unique.items()))
            done = {k: self.archive(sample, str(self.root))}
        else:
            with ThreadPoolExecutor(max_workers=min(6, len(unique))) as pool:
                futs = {k: pool.submit(self.archive, sample, str(self.root)) for k, sample in unique.items()}
                done = {k: f.result() for k, f in futs.items()}
        out = []
        for o, k in zip(images, keys):
            a = dict(done[k])
            for field in ('role', 'position', 'sku_id', 'source_url', 'note'):
                if field in o:
                    a[field] = o[field]
                else:
                    a.pop(field, None)
            a.pop('requested_original_url', None)
            out.append(a)
        return out

    def item(self, p):
        rows = {r['watch_id']: r for r in self.rows()}
        dest = self._dest(p.get('run_id'), p.get('watch_id'))
        row = rows.get(p['watch_id'])
        if not row:
            raise ValueError('unknown_product')
        status = p.get('status')
        if status not in STATUSES:
            raise ValueError('bad_status')
        shot = None
        if status in ('ok', 'verification_required') and p.get('screenshot'):
            try:
                shot = base64.b64decode(p['screenshot'], validate=True)
            except (binascii.Error, ValueError):
                raise ValueError('bad_screenshot')
            if not shot.startswith(b'\xff\xd8') or len(shot) > MAX_SHOT:
                raise ValueError('bad_screenshot')
        if dest.exists():
            raise ValueError('already_received')
        login = p.get('login_state') if p.get('login_state') in ('page_shows_logged_in', 'not_logged_in', 'unknown') else 'unknown'
        rec = {'run_id': p['run_id'], 'watch_id': p['watch_id'], 'product_id': row['product_id'],
               'source_url_sha256': hashlib.sha256(row['source_url'].encode()).hexdigest(),
               'started_at': p.get('started_at') or utc(), 'status': status, 'vip_status': 'unverified',
               'login_state': login, 'collector': 'chrome_extension',
               'page_seconds': p.get('page_seconds') if isinstance(p.get('page_seconds'), (int, float)) else None}
        if status == 'ok' and login != 'page_shows_logged_in':
            rec['status'] = 'login_unconfirmed'  # 没确认登录的价格不当作88VIP观察入库
        elif status == 'ok':
            if not isinstance(p.get('res'), dict):
                raise ValueError('missing_page_data')
            if str((p['res'].get('item') or {}).get('itemId')) != row['product_id']:
                raise ValueError('product_mismatch')  # 页面数据不是这个商品的（切换页面时读到了上一个）
            coupon_rows = [r for r in p.get('coupon_rows') or []
                           if isinstance(r, dict) and isinstance(r.get('label'), str) and isinstance(r.get('items'), list)]
            obs = build_observation(p['res'], str(p.get('desc_text') or ''), str(p.get('body_head') or '')[:6000],
                                    coupon_rows, 3)
            obs['detail_source'] = p.get('desc_source') if p.get('desc_source') in ('getdesc', 'dom') else 'not_seen'
            rec['observed_at'] = p.get('observed_at') or utc()
            t1 = time.monotonic()
            archived = self._archive_images(obs['images'])
            obs['images'] = archived
            rec['image_seconds'] = round(time.monotonic() - t1, 2)
            failed = sum(a.get('status') != 'ok' for a in archived)
            rec['images_failed'] = failed
            rec['observation'] = obs
            rec['status'] = 'complete' if not failed else 'partial'
        dest.mkdir(parents=True)
        if shot and 'observation' in rec:
            (dest / 'first-screen.jpg').write_bytes(shot)
            rec['screenshot'] = {'path': 'first-screen.jpg', 'masked_elements': 0}
        if status == 'verification_required':
            # 判成需要验证时的窗口截图和判定依据，用来核对是真滑块还是误判
            if shot:
                (dest / 'verify-screen.jpg').write_bytes(shot)
                rec['verify_screenshot'] = 'verify-screen.jpg'
            if isinstance(p.get('verify_note'), str):
                rec['verify_note'] = p['verify_note'][:800]
        if 'observation' in rec and isinstance(p['res'].get('componentsVO'), dict):
            # 首屏组件原样留一份，用来离线核对优惠行改读网络数据（工单03）
            write_json(dest / 'components.json', p['res']['componentsVO'])
        rec['ended_at'] = utc()
        write_json(dest / 'observation.json', rec)
        return {'watch_id': rec['watch_id'], 'status': rec['status'], 'images_failed': rec.get('images_failed')}

    def finish(self, p):
        d = self._dest(p.get('run_id'))
        if (d / 'batch.json').exists():
            raise ValueError('already_finished')
        known = {r['watch_id'] for r in self.rows()}
        products = []
        for x in p.get('products') or []:
            wid = x.get('watch_id') if isinstance(x, dict) else None
            if not isinstance(wid, str) or wid not in known:
                continue
            f = d / wid / 'observation.json'
            if f.exists():  # 上传过的以服务器记录为准，不信扩展报的状态
                r = json.loads(f.read_text())
                products.append({k: r.get(k) for k in ('watch_id', 'product_id', 'status', 'login_state',
                                                       'page_seconds', 'image_seconds', 'images_failed')})
            else:
                products.append({'watch_id': wid, 'status': 'skipped_batch_stopped'})
        stopped = p.get('stopped') if p.get('stopped') in STATUSES - {'ok'} else None
        d.mkdir(parents=True, exist_ok=True)
        started = min((x.get('started_at') for x in [json.loads((d / w['watch_id'] / 'observation.json').read_text())
                       for w in products if (d / w['watch_id'] / 'observation.json').exists()] if x.get('started_at')),
                      default=utc())
        agent = p.get('agent') if isinstance(p.get('agent'), str) and AGENT_RE.fullmatch(p['agent']) else None
        write_json(d / 'batch.json', {'run_id': p['run_id'], 'started_at': started, 'source': 'chrome_extension', 'agent': agent,
                                      'products': products, 'ended_at': utc(), 'stopped': stopped,
                                      'stopped_at': 'shops' if p.get('stopped_at') == 'shops' else None})
        if self.after:
            self.after(p['run_id'])
        return {'run_id': p['run_id'], 'products': len(products), 'stopped': stopped}
