"""Single-page file-only experiment. Stop a batch on login or verification gates."""
import argparse
import csv
import hashlib
import io
import json
import os
import random
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from collector.extract import extract, fingerprint, image_url, original_image_url, parse_response, skeleton


def utc():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


class CDNRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not image_url(newurl):
            raise ValueError('cdn_redirect_rejected')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def archive_image(occurrence, root):
    from PIL import Image
    out = dict(occurrence, downloaded_at=utc(), status='failed')
    try:
        original = original_image_url(occurrence['source_url'])
        out['requested_original_url'] = original
        request = Request(original, headers={'User-Agent':'Mozilla/5.0','Cache-Control':'no-cache'})
        with build_opener(CDNRedirects()).open(request, timeout=30) as response:
            body = response.read(20 * 1024 * 1024 + 1)
            if not image_url(response.geturl()):
                raise ValueError('cdn_redirect_rejected')
        if len(body) > 20 * 1024 * 1024:
            raise ValueError('image_too_large')
        with Image.open(io.BytesIO(body)) as im:
            fmt, size = im.format, im.size
            im.verify()
        extensions = {'JPEG':'jpg','PNG':'png','GIF':'gif','WEBP':'webp'}
        if fmt not in extensions:
            raise ValueError('image_format_unsupported')
        sha = hashlib.sha256(body).hexdigest()
        relative = Path('images') / sha[:2] / (sha + '.' + extensions[fmt])
        path = Path(root) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
                raise ValueError('archive_hash_mismatch')
        else:
            tmp = path.with_name(f'.{sha}.{threading.get_ident()}.tmp')
            tmp.write_bytes(body)
            tmp.replace(path)
        out.update(status='ok', sha256=sha, byte_size=len(body), width=size[0], height=size[1],
                   format=fmt, server_relative_path=str(relative))
    except Exception as e:
        # HTTP exceptions can contain signed URLs. Only emit a fixed class name.
        out['error_type'] = type(e).__name__
    return out


def read_watchlist(path):
    with open(path, newline='') as f:
        rows = list(csv.DictReader(f))
    seen = set()
    for row in rows:
        u = urlsplit(row['source_url'])
        if u.scheme != 'https' or u.hostname not in ('detail.tmall.com','item.taobao.com'):
            raise ValueError('unsupported_product_url')
        if parse_qs(u.query).get('id') != [row['product_id']]:
            raise ValueError('product_id_mismatch')
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', row['watch_id']) or row['watch_id'] in seen:
            raise ValueError('invalid_or_duplicate_watch_id')
        seen.add(row['watch_id'])
    return rows


def decrypt_cookies(path):
    from cryptography.fernet import Fernet
    p = Path(path)
    if p.stat().st_mode & 0o077:
        raise ValueError('cookie_file_permissions')
    # Do not pass the decrypting key into browser subprocesses.
    key = os.environ.pop('TMALL_COOKIE_KEY', None)
    if not key:
        raise ValueError('cookie_key_not_configured')
    cookies = json.loads(Fernet(key.encode()).decrypt(p.read_bytes()))
    if not isinstance(cookies, list):
        raise ValueError('cookie_format')
    for c in cookies:
        if c.get('domain') not in ('.tmall.com', 'detail.tmall.com'):
            raise ValueError('cookie_scope_not_authorized')
    return cookies


def visible_gate(page):
    host = urlsplit(page.url).hostname or ''
    if host.startswith(('login.', 'passport.')):
        return 'login_required'
    try:
        for frame in page.frames:
            check = frame.get_by_text(re.compile(r'请拖动.*滑块|拖动滑块|滑动验证|请完成.*验证|访问验证|验证失败|验证码'))
            for i in range(min(check.count(), 5)):
                if check.nth(i).is_visible():
                    return 'verification_required'
        if page.get_by_text('亲，请登录', exact=True).is_visible():
            return 'login_required'
    except Exception:
        pass
    return None


def gate_screenshot(page, directory, gate):
    # Crop to the gate text: never persist a full screenshot with buyer details.
    for frame in page.frames:
        for pattern in (r'请拖动.*滑块|拖动滑块|滑动验证|请完成.*验证|访问验证|验证失败|验证码',
                        r'密码登录|扫码登录|亲，请登录'):
            candidates = frame.get_by_text(re.compile(pattern))
            for i in range(min(candidates.count(), 5)):
                loc = candidates.nth(i)
                if loc.is_visible():
                    name = gate + '.png'
                    loc.screenshot(path=str(directory / name))
                    return {'path': name, 'scope': 'verification_or_login_text_only'}
    return {'path': None, 'scope':'not_saved_no_safe_visible_region'}


def dom_images(page, selected):
    # Candidate classification is explicit and conservative. Unmapped images remain so.
    rows = page.locator('img').evaluate_all('''imgs => imgs.map(img => {
      const r=img.getBoundingClientRect();
      if(r.width<100 || r.height<100) return null;
      const context=[img,...Array.from((function*(n){for(let i=0;i<4 && n;i++,n=n.parentElement)yield n;})(img.parentElement))]
        .map(x=>typeof x.className==='string'?x.className:'').join(' ');
      return {url:img.currentSrc||img.src,context};
    }).filter(Boolean)''')
    out, count = [], {}
    for row in rows:
        url = image_url(row['url'])
        if not url:
            continue
        cl = row['context'].lower()
        role = ('detail' if re.search(r'desccontent|detailcontent|description|detail-content',cl)
                else 'sku_display' if 'sku' in cl
                else 'gallery' if re.search(r'gallery|mainpic|picgallery|thumbnail',cl)
                else 'unclassified')
        count[role] = count.get(role,0) + 1
        if role == 'detail' and count[role] > 3:
            continue
        if role == 'unclassified':
            continue  # Do not silently collect recommendations/avatars as product pictures.
        out.append({'source_url':url,'role':role,'position':count[role],
                    'sku_id':selected if role=='sku_display' else None,
                    'scope':'dom_class_candidate','field_path':'DOM img; class-based candidate'})
    return out


def run(args):
    from playwright.sync_api import sync_playwright
    os.umask(0o077)
    rows = read_watchlist(args.watchlist)
    if args.limit:
        rows = rows[:args.limit]
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    dest = Path(args.output) / 'runs' / run_id
    dest.mkdir(parents=True)
    batch = {'run_id':run_id, 'started_at':utc(),'scheduled_at':args.scheduled_at,
             'trigger':'scheduled' if args.scheduled_at else 'manual',
             'sample_size':len(rows),'status':'running','interval_seconds':[args.min_interval,args.max_interval],
             'records':[], 'account_context':'88vip_requested_unverified'}
    write_json(dest/'batch.json', batch)
    stop_reason = None
    cookies = []
    try:
        cookies = decrypt_cookies(args.cookie_file)
        forbidden = [c['value'] for c in cookies if c.get('value') and len(c['value']) >= 4]
        profile = Path(args.profile)
        profile.mkdir(parents=True,exist_ok=True,mode=0o700)
        profile.chmod(0o700)
        import_mark = profile / '.cookie-imported'
        cookie_digest = hashlib.sha256(Path(args.cookie_file).read_bytes()).hexdigest()
        with sync_playwright() as pw:
            context = pw.chromium.launch_persistent_context(str(profile),headless=True,
                viewport={'width':1440,'height':1000},locale='zh-CN',timezone_id='Asia/Shanghai')
            try:
                if not import_mark.exists() or import_mark.read_text() != cookie_digest:
                    context.add_cookies(cookies)
                    import_mark.write_text(cookie_digest)
                    batch['cookie_imported_this_run'] = True
                else:
                    batch['cookie_imported_this_run'] = False
                page = context.pages[0] if context.pages else context.new_page()
                for extra in context.pages[1:]:
                    extra.close()
                for index, row in enumerate(rows):
                    task = {'watch_id':row['watch_id'],'product_id':row['product_id'],
                            'started_at':utc(),'status':'running','verification_seen':False,
                            'login_expired':None,'login_required_observed':False,'response_count':0,'all_sku_count':0,
                            'images_ok':0,'sku_switch_count':0,'sku_switch_requests':0,
                            'sku_switch_seconds':0,'complete':False}
                    if stop_reason:
                        task.update(status='skipped_batch_stopped',failure_reason=stop_reason,finished_at=utc())
                        batch['records'].append(task)
                        continue
                    directory = dest/row['watch_id']
                    directory.mkdir()
                    response_data, images, events = [], [], []
                    started = time.monotonic()
                    def receive(response):
                        try:
                            parsed = urlsplit(response.url)
                            if parsed.hostname not in ('h5api.m.tmall.com','h5api.m.taobao.com'):
                                return
                            match = re.search(r'/h5/(mtop\.[a-z0-9.]+)/([0-9.]+)/',parsed.path)
                            if not match or not ('detail' in match.group(1)):
                                return
                            if int(response.headers.get('content-length','0')) > 10*1024*1024:
                                events.append('response_too_large')
                                return
                            body = response.body()
                            if len(body)>10*1024*1024:
                                events.append('response_too_large')
                                return
                            obj = parse_response(body.decode('utf-8'))
                            current = parse_qs(urlsplit(page.url).query).get('skuId',[None])[0]
                            safe = extract(obj,current,forbidden)
                            event = {'api':match.group(1),'version':match.group(2),
                                     'received_at':utc(),'http_status':response.status,'data':safe}
                            seq = len(response_data)+1
                            write_json(directory/f'response-{seq:03}.json',event)
                            write_json(directory/f'structure-{seq:03}.json',skeleton(obj))
                            response_data.append(event)
                            images.extend(safe['images'])
                            if safe['result_code'] in ('VERIFICATION_REQUIRED','LOGIN_REQUIRED'):
                                events.append(safe['result_code'].lower())
                        except Exception as exc:
                            events.append('response_capture_'+type(exc).__name__)
                    page.on('response',receive)
                    try:
                        page.goto(row['source_url'],wait_until='domcontentloaded',timeout=60000)
                        # Bounded polling also pumps network callbacks; no blanket retry on gates.
                        deadline = time.monotonic()+25
                        while time.monotonic()<deadline:
                            gate = visible_gate(page)
                            if not gate:
                                gate = next((x for x in events if x in ('verification_required','login_required')),None)
                            if gate:
                                stop_reason = gate
                                break
                            if response_data and any(x['data']['sku_prices'] for x in response_data):
                                page.wait_for_timeout(1500)
                                break
                            page.wait_for_timeout(500)
                        stop_reason = stop_reason or visible_gate(page)
                        if stop_reason:
                            task.update(status=stop_reason,failure_reason=stop_reason,
                                verification_seen=stop_reason=='verification_required',
                                login_required_observed=stop_reason=='login_required',
                                screenshot=gate_screenshot(page,directory,stop_reason))
                        else:
                            selected = parse_qs(urlsplit(page.url).query).get('skuId',[None])[0]
                            images.extend(dom_images(page,selected))
                            # Do not click guessed SKU selectors. Explicit missing mappings remain partial.
                            task['sku_enrichment_status'] = 'not_implemented_pending_observed_controls'
                            prices = {}
                            for event in response_data:
                                if event['data']['result_code']=='SUCCESS':
                                    prices.update(event['data']['sku_prices'])
                            task['all_sku_count'] = len(prices)
                            task['status'] = 'partial' if prices else 'failed'
                            task['failure_reason'] = 'sku_images_promos_unverified' if prices else 'no_verified_sku_price_response'
                            task['coverage'] = {'sku_prices':bool(prices),'all_sku_prices_verified':False,
                                'all_sku_promos':False,'gallery_verified':False,'sku_images_verified':False,
                                'banner_verified':False,'detail_first3_verified':False}
                            unique = {}
                            for im in images:
                                unique[(im['role'],im.get('sku_id'),im['source_url'])]=im
                            manifest = [archive_image(im,args.output) for im in unique.values()]
                            write_json(directory/'images.json',manifest)
                            task['images_ok']=sum(x['status']=='ok' for x in manifest)
                    except Exception as exc:
                        gate = visible_gate(page)
                        if gate:
                            stop_reason=gate
                            task.update(status=gate,failure_reason=gate,verification_seen=gate=='verification_required',
                                        login_required_observed=gate=='login_required',screenshot=gate_screenshot(page,directory,gate))
                        else:
                            task.update(status='failed',failure_reason=type(exc).__name__)
                    finally:
                        page.remove_listener('response',receive)
                        task.update(finished_at=utc(),elapsed_seconds=round(time.monotonic()-started,3),
                                    response_count=len(response_data),event_codes=sorted(set(events)))
                        write_json(directory/'run.json',task)
                        batch['records'].append(task)
                        write_json(dest/'batch.json',batch)
                    if not stop_reason and index+1<len(rows):
                        page.wait_for_timeout(random.uniform(args.min_interval,args.max_interval)*1000)
            finally:
                context.close()
    except Exception as exc:
        batch['setup_error_type'] = type(exc).__name__
        # No exception message: browser errors may contain profile contents or URLs.
        for row in rows[len(batch['records']):]:
            batch['records'].append({'watch_id':row['watch_id'],'product_id':row['product_id'],
                'status':'setup_failed','failure_reason':type(exc).__name__,'started_at':utc(),'finished_at':utc()})
    batch.update(finished_at=utc(),status=stop_reason or 'finished_with_results')
    if 'setup_error_type' in batch:
        batch['status']='setup_failed'
    write_json(dest/'batch.json',batch)
    print(json.dumps({'run_id':run_id,'status':batch['status'],
                      'records':[{'watch_id':r['watch_id'],'status':r['status']} for r in batch['records']]}))
    return 0 if batch['records'] and all(r['status']=='ok' for r in batch['records']) else 2


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watchlist',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--cookie-file',required=True)
    parser.add_argument('--profile',required=True)
    parser.add_argument('--limit',type=int)
    parser.add_argument('--scheduled-at')
    parser.add_argument('--min-interval',type=float,default=8)
    parser.add_argument('--max-interval',type=float,default=15)
    args=parser.parse_args()
    if not 0<=args.min_interval<=args.max_interval:
        parser.error('invalid interval')
    raise SystemExit(run(args))
