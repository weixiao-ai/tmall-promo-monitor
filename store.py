"""Observation storage with versioned image archives. Python standard library only."""
import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    db.executescript(Path(__file__).with_name('schema.sql').read_text())
    return db


def validate(record):
    dt = datetime.fromisoformat(record['observed_at'].replace('Z', '+00:00'))
    if dt.utcoffset() is None:
        raise ValueError('observed_at must include a timezone')
    if not record['observation_id'] or not record['entry_context'] or not record['browser_context']:
        raise ValueError('observation_id and observation contexts are required')
    url = urlsplit(record['source_url'])
    if url.scheme != 'https' or url.hostname not in ('detail.tmall.com', 'item.taobao.com'):
        raise ValueError('source_url must be a Taobao/Tmall HTTPS product URL')
    query = parse_qs(url.query)
    if query.get('id') != [record['product']['id']]:
        raise ValueError('source URL product ID does not match observation')
    variant = record.get('variant')
    if variant and query.get('skuId') != [variant['id']]:
        raise ValueError('source URL SKU ID does not match selected variant')
    prices = record.get('prices', {})
    amounts = [prices.get(k) for k in ('before_fen', 'displayed_fen', 'estimated_coupon_fen')]
    for offer in record.get('offers', []):
        amounts.extend([offer.get('amount_fen'), offer.get('threshold_fen')])
    if any(v is not None and (type(v) is not int or v < 0) for v in amounts):
        raise ValueError('money must be nonnegative integer fen or null')
    positions = set()
    for img in record.get('images', []):
        image_url = urlsplit(img['url'])
        if image_url.scheme != 'https' or not image_url.hostname:
            raise ValueError('image URL must be HTTPS')
        key = (img['role'], img['position'])
        if key in positions:
            raise ValueError('duplicate image position')
        positions.add(key)
    return dt.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def import_records(db, records):
    """Atomic batch. Same observation retry is idempotent; history is append-only."""
    prepared = [(r, validate(r), json.dumps(r, ensure_ascii=False, sort_keys=True)) for r in records]
    inserted = 0
    with db:
        for r, observed_at, raw in prepared:
            old = db.execute('SELECT raw_json FROM snapshots WHERE observation_id=?',
                             (r['observation_id'],)).fetchone()
            if old:
                if old['raw_json'] != raw:
                    raise ValueError('observation_id already exists with different content')
                continue
            shop, product = r['shop'], r['product']
            db.execute('INSERT OR IGNORE INTO shops(platform,platform_shop_id,name) VALUES(?,?,?)',
                       (r['platform'], shop['id'], shop['name']))
            shop_id = db.execute('SELECT id FROM shops WHERE platform=? AND platform_shop_id=?',
                                 (r['platform'], shop['id'])).fetchone()[0]
            db.execute('INSERT OR IGNORE INTO products(shop_id,platform_product_id) VALUES(?,?)',
                       (shop_id, product['id']))
            product_id = db.execute('SELECT id FROM products WHERE shop_id=? AND platform_product_id=?',
                                    (shop_id, product['id'])).fetchone()[0]
            variant = r.get('variant')
            variant_id = None
            if variant:
                db.execute('INSERT OR IGNORE INTO variants(product_id,platform_sku_id) VALUES(?,?)',
                           (product_id, variant['id']))
                variant_id = db.execute('SELECT id FROM variants WHERE product_id=? AND platform_sku_id=?',
                                        (product_id, variant['id'])).fetchone()[0]
            price, activity = r.get('prices', {}), r.get('activity', {})
            snapshot_id = db.execute('''INSERT INTO snapshots(
                observation_id,product_id,variant_id,observed_at,source_url,entry_context,
                browser_context,product_title,variant_name,currency,before_price_fen,
                displayed_price_fen,displayed_price_label,estimated_coupon_price_fen,
                activity_name,activity_evidence,status,error,raw_json)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (
                    r['observation_id'], product_id, variant_id, observed_at, r['source_url'],
                    r['entry_context'], r['browser_context'], product['title'],
                    variant['name'] if variant else None, price.get('currency', 'CNY'),
                    price.get('before_fen'), price.get('displayed_fen'), price.get('displayed_label'),
                    price.get('estimated_coupon_fen'), activity.get('name'), activity.get('evidence'),
                    r['status'], r.get('error'), raw)).lastrowid
            for img in r.get('images', []):
                db.execute('INSERT OR IGNORE INTO image_assets(url) VALUES(?)', (img['url'],))
                image_id = db.execute('SELECT id FROM image_assets WHERE url=?', (img['url'],)).fetchone()[0]
                db.execute('INSERT INTO snapshot_images VALUES(?,?,?,?,?,?)',
                           (snapshot_id, image_id, img['role'], img['position'],
                            img.get('observed_text'), img.get('text_method')))
            for offer in r.get('offers', []):
                db.execute('''INSERT INTO offers(snapshot_id,label,state,amount_fen,threshold_fen,
                           evidence,conditions_verified) VALUES(?,?,?,?,?,?,?)''',
                           (snapshot_id, offer['label'], offer['state'], offer.get('amount_fen'),
                            offer.get('threshold_fen'), offer['evidence'],
                            int(offer.get('conditions_verified', False))))
            inserted += 1
    return inserted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=Path(__file__).parent / 'data/monitor.sqlite3')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init')
    imp = commands.add_parser('import')
    imp.add_argument('input', type=Path)
    imp.add_argument('--metadata-only', action='store_true', help='import metadata without downloading images')
    commands.add_parser('list')
    commands.add_parser('archive', help='backfill or retry missing image archives')
    commands.add_parser('verify-archive', help='verify archived file hashes')
    args = parser.parse_args()
    db = connect(args.db)
    try:
        if args.command == 'import':
            payload = json.loads(args.input.read_text())
            result = {'inserted': import_records(db, payload['observations'])}
            if not args.metadata_only:
                from archive import archive_pending
                result.update(archive_pending(db, args.db.parent,
                    observation_ids=[r['observation_id'] for r in payload['observations']]))
            print(json.dumps(result))
            if result.get('failed'):
                raise SystemExit(1)
        elif args.command == 'list':
            rows = db.execute('SELECT * FROM snapshot_export ORDER BY observed_at,snapshot_id').fetchall()
            print(json.dumps([dict(r) for r in rows], ensure_ascii=False, indent=2))
        elif args.command == 'archive':
            from archive import archive_pending
            result = archive_pending(db, args.db.parent)
            print(json.dumps(result))
            if result['failed']:
                raise SystemExit(1)
        elif args.command == 'verify-archive':
            from archive import verify_archive
            result = verify_archive(db, args.db.parent)
            print(json.dumps(result))
            if result['errors']:
                raise SystemExit(1)
    finally:
        db.close()


if __name__ == '__main__':
    main()
