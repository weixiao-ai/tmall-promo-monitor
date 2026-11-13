"""Create an isolated MySQL test database and import the local observed sample.

Password is read from the terminal with echo disabled, never from arguments/files.
This is an idempotent test-data importer, not a general synchronization service.
"""
import argparse
import getpass
import hashlib
import json
import re
import sqlite3
from pathlib import Path

import pymysql

TABLES = ('shops', 'products', 'variants', 'snapshots', 'image_assets',
          'snapshot_images', 'offers', 'image_blobs', 'image_archive_attempts')
PRIMARY = {'snapshot_images': ('snapshot_id', 'role', 'position'), 'image_blobs': ('sha256',)}
MARKER = 'tmall-promo-monitor-test-v1'


def create_schema(db, name):
    with db.cursor() as cur:
        cur.execute('SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s', (name,))
        exists = cur.fetchone() is not None
        if exists:
            cur.execute('SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s', (name,))
            tables = {r['TABLE_NAME'] for r in cur.fetchall()}
            if 'project_meta' not in tables:
                raise ValueError('target database already exists without this project marker; refusing to modify')
            cur.execute(f'SELECT `value` FROM `{name}`.project_meta WHERE `key`=%s', ('project',))
            marker = cur.fetchone()
            if not marker or marker['value'] != MARKER:
                raise ValueError('target database belongs to another project')
        else:
            cur.execute(f'CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci')
        db.select_db(name)
        for statement in Path(__file__).with_name('mysql_schema.sql').read_text().split(';'):
            if statement.strip():
                cur.execute(statement)
        for key, value in [('project', MARKER), ('archive_storage', 'local_workspace'),
                           ('archive_root', str(Path(__file__).parent / 'data'))]:
            cur.execute('SELECT `value` FROM project_meta WHERE `key`=%s', (key,))
            existing = cur.fetchone()
            if existing is None:
                cur.execute('INSERT INTO project_meta(`key`,`value`) VALUES(%s,%s)', (key, value))
            elif existing['value'] != value:
                raise ValueError('project metadata mismatch; explicit storage migration is required')
    db.commit()
    return not exists


def import_sample(db, source_path):
    local = sqlite3.connect(f'file:{source_path.resolve()}?mode=ro', uri=True)
    local.row_factory = sqlite3.Row
    inserted = {}
    try:
        with db.cursor() as cur:
            for table in TABLES:
                inserted[table] = 0
                for source in local.execute(f'SELECT * FROM {table}'):
                    row = dict(source)
                    if table == 'image_assets':
                        row['url_sha256'] = hashlib.sha256(row['url'].encode()).hexdigest()
                    keys = PRIMARY.get(table, ('id',))
                    condition = ' AND '.join(f'`{k}`=%s' for k in keys)
                    cur.execute(f'SELECT * FROM `{table}` WHERE {condition}', tuple(row[k] for k in keys))
                    existing = cur.fetchone()
                    if existing:
                        for column, value in row.items():
                            actual = existing[column]
                            if column == 'raw_json':
                                actual, value = json.loads(actual), json.loads(value)
                            if actual != value:
                                raise ValueError(f'existing test record differs in {table}.{column}; no overwrite')
                        continue
                    columns = ','.join(f'`{k}`' for k in row)
                    placeholders = ','.join(['%s'] * len(row))
                    cur.execute(f'INSERT INTO `{table}`({columns}) VALUES({placeholders})', tuple(row.values()))
                    inserted[table] += 1
        db.commit()
        return inserted
    except BaseException:
        db.rollback()
        raise
    finally:
        local.close()


def verify(db):
    with db.cursor() as cur:
        counts = {}
        for table in TABLES:
            cur.execute(f'SELECT COUNT(*) AS n FROM `{table}`')
            counts[table] = cur.fetchone()['n']
        cur.execute('''SELECT s.observation_id, v.platform_sku_id AS sku_id, s.variant_name,
                    s.before_price_fen, s.displayed_price_fen,s.estimated_coupon_price_fen,
                    s.observed_at FROM snapshots s LEFT JOIN variants v ON v.id=s.variant_id
                    ORDER BY s.id''')
        observations = cur.fetchall()
        cur.execute('''SELECT COUNT(*) AS n FROM snapshot_images si
                    WHERE NOT EXISTS(SELECT 1 FROM image_archive_attempts a WHERE
                    a.snapshot_id=si.snapshot_id AND a.role=si.role AND a.position=si.position AND a.status='ok')''')
        pending = cur.fetchone()['n']
    return {'counts': counts, 'observations': observations, 'unarchived_images': pending}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True)
    parser.add_argument('--user', required=True)
    parser.add_argument('--port', type=int, default=3306)
    parser.add_argument('--database', default='tmall_promo_monitor_test')
    parser.add_argument('--source', type=Path, default=Path(__file__).parent / 'data/monitor.sqlite3')
    parser.add_argument('--report', type=Path, default=Path(__file__).parent / 'data/mysql-verification.json')
    args = parser.parse_args()
    if not re.fullmatch(r'tmall_promo_monitor_test(?:_[a-z0-9_]+)?', args.database):
        parser.error('only isolated tmall_promo_monitor_test database names are accepted')
    if not args.source.is_file():
        parser.error('source SQLite file does not exist')
    password = getpass.getpass('MySQL password (not saved): ')
    db = None
    try:
        db = pymysql.connect(host=args.host, port=args.port, user=args.user, password=password,
            charset='utf8mb4', connect_timeout=10, read_timeout=30, write_timeout=30,
            cursorclass=pymysql.cursors.DictCursor, local_infile=False)
        with db.cursor() as cur:
            cur.execute('SELECT VERSION() AS version')
            version = cur.fetchone()['version']
            print(json.dumps({'connected': True, 'server_version': version}), flush=True)
        created = create_schema(db, args.database)
        inserted = import_sample(db, args.source)
        # A second import proves retry idempotence against the real database.
        retry = import_sample(db, args.source)
        if any(retry.values()):
            raise ValueError('idempotent retry unexpectedly inserted records')
        result = {'database': args.database, 'created': created, 'inserted': inserted,
                  'retry_inserted': sum(retry.values()), **verify(db)}
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as exc:
        # Never emit connection arguments or a credential-bearing traceback.
        message = str(exc).replace(password, '[redacted]') if password else str(exc)
        print(json.dumps({'error_type': type(exc).__name__, 'error': message}, ensure_ascii=False))
        raise SystemExit(1)
    finally:
        password = None
        if db is not None:
            db.close()


if __name__ == '__main__':
    main()
