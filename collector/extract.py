"""Pure, allowlist-based extraction. Never persist the complete API response."""
import hashlib
import json
import re
from urllib.parse import urlsplit, urlunsplit

VERSION = 'feasibility-1'
PRICE_KEYS = ('priceMoney', 'priceText', 'priceTitle')
PRODUCT_KEYS = ('itemId', 'title', 'categoryId', 'rootCategoryId')
BLOCK_CODES = ('RGV587', 'USER_VALIDATE', 'USER_IDENTIFY', 'ANTI_CREEP', 'CAPTCHA')
LOGIN_CODES = ('SESSION_EXPIRED', 'SESSION_EXPIRED', 'NEED_LOGIN', 'LOGIN_REQUIRED')


def parse_response(text):
    text = text.strip()
    if not text.startswith(('{', '[')):
        m = re.fullmatch(r'[A-Za-z_$][\w.$]*\s*\((.*)\)\s*;?', text, re.S)
        if not m:
            raise ValueError('not_json_or_jsonp')
        text = m.group(1)
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise ValueError('response_not_object')
    return obj


def skeleton(value, depth=0):
    """No scalar values. Dynamic keys become placeholders, including SKU IDs."""
    if depth > 32:
        return 'depth_limit'
    if isinstance(value, dict):
        result = {}
        for k, v in value.items():
            k = k if re.fullmatch(r'[A-Za-z_$][A-Za-z0-9_$-]{0,63}', k) else '<dynamic-key>'
            shape = skeleton(v, depth + 1)
            if k in result and result[k] != shape:
                prev = result[k]
                result[k] = {'<variants>': [prev, shape]}
            else:
                result[k] = shape
        return result
    if isinstance(value, list):
        shapes = {}
        for v in value:
            shape = skeleton(v, depth + 1)
            shapes[json.dumps(shape, sort_keys=True)] = shape
        return {'<array>': list(shapes.values())}
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'boolean'
    if isinstance(value, (int, float)):
        return 'number'
    return 'string'


def result_code(obj):
    # Never persist server messages: they may include URLs, IDs or credentials.
    ret = obj.get('ret', [])
    if not isinstance(ret, list):
        return 'UNKNOWN'
    joined = '|'.join(str(x).split('::', 1)[0] for x in ret)
    if any(x in joined for x in BLOCK_CODES):
        return 'VERIFICATION_REQUIRED'
    if any(x in joined for x in LOGIN_CODES):
        return 'LOGIN_REQUIRED'
    if any(str(x).startswith('SUCCESS::') for x in ret):
        return 'SUCCESS'
    if 'TOKEN' in joined:
        return 'TOKEN_ERROR'
    return 'API_ERROR'


def image_url(value):
    if not isinstance(value, str):
        return None
    value = 'https:' + value if value.startswith('//') else value
    u = urlsplit(value)
    if u.scheme != 'https' or not (u.hostname or '').endswith('.alicdn.com'):
        return None
    if u.username or u.password or u.port not in (None, 443):
        return None
    return value


def original_image_url(value):
    value = image_url(value)
    if not value:
        raise ValueError('image_host_not_allowed')
    u = urlsplit(value)
    # Only strip transformations following a recognizable original extension.
    path = re.sub(r'(\.(?:jpg|jpeg|png|gif|webp))_[^/]*$', r'\1', u.path, flags=re.I)
    return urlunsplit((u.scheme, u.netloc, path, u.query, ''))


def select_scalars(obj, names):
    if not isinstance(obj, dict):
        return {}
    return {k: obj[k] for k in names if k in obj and isinstance(obj[k], (str, int, float, bool))}


def clean_text(value, forbidden=()):
    if not isinstance(value, str) or len(value) > 2000:
        return None
    # Extra defense after location allowlisting. Raw personal fields are never selected.
    if re.search(r'https?://|(?:\+?86[- ]?)?1[3-9]\d{9}|tb\d{6,}|[\w.-]+@[\w.-]+\.[A-Za-z]+', value):
        return None
    if any(s and len(s) >= 4 and s in value for s in forbidden):
        return None
    return value


def extract(obj, selected_sku=None, forbidden=()):
    data = obj.get('data')
    if not isinstance(data, dict):
        data = {}
    result = {'parser_version': VERSION, 'result_code': result_code(obj),
              'item': {}, 'sku_prices': {}, 'sku_definitions': [],
              'promo_text': [], 'images': [], 'field_paths': [],
              'selected_sku_id': selected_sku}
    paths = result['field_paths']
    item = select_scalars(data.get('item'), PRODUCT_KEYS)
    if 'title' in item:
        item['title'] = clean_text(item['title'], forbidden)
    result['item'] = item
    paths.extend('data.item.' + k for k in item)
    sku_core = data.get('skuCore', {})
    info = sku_core.get('sku2info', {}) if isinstance(sku_core, dict) else {}
    if isinstance(info, dict):
        for sid, row in info.items():
            if not re.fullmatch(r'\d+', sid) or sid == '0' or not isinstance(row, dict):
                continue
            result['sku_prices'][sid] = {}
            for kind in ('price', 'subPrice'):
                selected = select_scalars(row.get(kind), PRICE_KEYS)
                # Numeric values remain strings until validated against units.
                for key, val in list(selected.items()):
                    if key == 'priceMoney' and not re.fullmatch(r'\d+', str(val)):
                        del selected[key]
                    elif key != 'priceMoney' and clean_text(str(val), forbidden) is None:
                        del selected[key]
                if selected:
                    result['sku_prices'][sid][kind] = selected
                    paths.extend('data.skuCore.sku2info.<sku>.' + kind + '.' + k for k in selected)
    def add_images(value, role, path, sku=None, scope='product'):
        if not isinstance(value, list):
            return
        for pos, raw in enumerate(value, 1):
            url = image_url(raw)
            if url:
                result['images'].append({'source_url': url, 'role': role,
                    'position': pos, 'sku_id': sku, 'scope': scope, 'field_path': path})
                paths.append(path)
    add_images(data.get('item', {}).get('images') if isinstance(data.get('item'),dict) else None,
               'gallery', 'data.item.images')
    base = data.get('skuBase', {})
    if isinstance(base, dict):
        for raw in base.get('skus', []) if isinstance(base.get('skus'), list) else []:
            if isinstance(raw, dict):
                row = select_scalars(raw, ('skuId', 'propPath'))
                if str(row.get('skuId', '')).isdigit():
                    result['sku_definitions'].append(row)
                    paths.extend('data.skuBase.skus[].'+k for k in row)
        # Property images are not automatically one-to-one with complete SKUs.
        result['sku_properties'] = []
        for prop in base.get('props', []) if isinstance(base.get('props'), list) else []:
            if not isinstance(prop, dict):
                continue
            entry = select_scalars(prop, ('pid','name'))
            entry['values'] = []
            for val in prop.get('values', []) if isinstance(prop.get('values'),list) else []:
                if not isinstance(val,dict):
                    continue
                v = select_scalars(val, ('vid','name'))
                if 'name' in v:
                    v['name'] = clean_text(v['name'], forbidden)
                url = image_url(val.get('image'))
                if url:
                    v['image'] = url
                    add_images([url], 'sku_property', 'data.skuBase.props[].values[].image', scope='property')
                entry['values'].append(v)
            result['sku_properties'].append(entry)
    components = data.get('componentsVO', {})
    if isinstance(components, dict):
        head = components.get('headImageVO', {})
        if isinstance(head, dict):
            add_images(head.get('images'), 'head_images_unmapped',
                       'data.componentsVO.headImageVO.images', selected_sku, 'selected_view_unverified')
        title = components.get('titleVO', {})
        if isinstance(title,dict):
            for key in ('title','salesDesc'):
                txt = clean_text(title.get(key), forbidden)
                if txt:
                    result['item'][key] = txt
                    paths.append('data.componentsVO.titleVO.'+key)
        ext = components.get('extensionInfoVO', {})
        for group in ext.get('infos', []) if isinstance(ext,dict) and isinstance(ext.get('infos'),list) else []:
            if not isinstance(group,dict) or group.get('type') != 'DAILY_COUPON':
                continue
            for item in group.get('items', []) if isinstance(group.get('items'),list) else []:
                if not isinstance(item,dict):
                    continue
                for txt in item.get('text', []) if isinstance(item.get('text'),list) else []:
                    txt = clean_text(txt, forbidden)
                    if txt:
                        result['promo_text'].append({'text':txt,'sku_id':selected_sku,
                            'scope':'selected_view' if selected_sku else 'unresolved',
                            'state':'unknown','included_in_displayed_price':'unknown'})
                        paths.append('data.componentsVO.extensionInfoVO.infos[type=DAILY_COUPON].items[].text[]')
    result['field_paths'] = sorted(set(paths))
    return result


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
