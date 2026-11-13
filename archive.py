"""Append image evidence to snapshots; reuse files by bytes, never by URL."""
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_BYTES = 20 * 1024 * 1024


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def image_type(data):
    """Check supported file signatures and closing markers, not pixel decoding."""
    if len(data) > MAX_BYTES:
        raise ValueError('image exceeds 20 MiB')
    if len(data) >= 20 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        if int.from_bytes(data[4:8], 'little') + 8 != len(data):
            raise ValueError('truncated WebP file')
        if data[12:16] not in (b'VP8 ', b'VP8L', b'VP8X'):
            raise ValueError('invalid WebP chunk')
        return 'image/webp', '.webp'
    if data.startswith(b'\x89PNG\r\n\x1a\n') and data.endswith(b'IEND\xaeB`\x82'):
        return 'image/png', '.png'
    if data.startswith(b'\xff\xd8\xff') and data.endswith(b'\xff\xd9'):
        return 'image/jpeg', '.jpg'
    if data[:6] in (b'GIF87a', b'GIF89a') and data.endswith(b';'):
        return 'image/gif', '.gif'
    raise ValueError('unsupported or incomplete image; HTML/login pages are not archived')


def check_cdn(url):
    parsed = urlsplit(url)
    host = (parsed.hostname or '').lower()
    if (parsed.scheme != 'https' or not host.endswith('.alicdn.com')
            or parsed.username or parsed.password or parsed.port not in (None, 443)):
        raise ValueError('only HTTPS alicdn.com image hosts are supported')


class CDNRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_cdn(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url):
    check_cdn(url)
    request = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Cache-Control': 'no-cache'})
    with build_opener(CDNRedirects()).open(request, timeout=30) as response:
        final_url = response.geturl()
        check_cdn(final_url)
        data = response.read(MAX_BYTES + 1)
    image_type(data)
    return data, final_url


def save_blob(db, root, data):
    mime, extension = image_type(data)
    digest = hashlib.sha256(data).hexdigest()
    relative = Path('images') / digest[:2] / (digest + extension)
    destination = Path(root) / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
            raise ValueError('existing archive file is corrupt; refusing to overwrite it')
    else:
        # Write completely before linking the immutable final filename into place.
        import tempfile
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as tmp:
            temporary = Path(tmp.name)
            try:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        try:
            try:
                os.link(temporary, destination)
            except FileExistsError:
                if hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
                    raise ValueError('concurrent archive file is corrupt')
        finally:
            temporary.unlink(missing_ok=True)
    db.execute('''INSERT OR IGNORE INTO image_blobs
               (sha256,relative_path,byte_size,mime_type,created_at) VALUES(?,?,?,?,?)''',
               (digest, relative.as_posix(), len(data), mime, now()))
    return digest


def archive_pending(db, root, observation_ids=None, fetcher=download,
                    local_sources=None, timing='backfill'):
    """Retry unarchived associations, preserving the first successful version.

    local_sources maps observed CDN URLs to files downloaded by the browser.
    New snapshots always fetch again even if their URLs were archived before.
    """
    if timing not in ('collection', 'backfill'):
        raise ValueError('invalid archive timing')
    query = '''SELECT ai.*, s.observation_id FROM archived_images ai
               JOIN snapshots s ON s.id=ai.snapshot_id WHERE ai.archive_status <> 'ok' '''
    params = []
    if observation_ids is not None:
        ids = list(observation_ids)
        if not ids:
            return {'archived': 0, 'failed': 0}
        query += ' AND s.observation_id IN (' + ','.join('?' for _ in ids) + ')'
        params = ids
    rows = db.execute(query + ' ORDER BY ai.snapshot_id,ai.role,ai.position', params).fetchall()
    result = {'archived': 0, 'failed': 0}
    for row in rows:
        local = (local_sources or {}).get(row['source_url'])
        acquisition = 'browser_download' if local else 'http'
        resolved_url = None
        try:
            if local:
                with Path(local).open('rb') as source:
                    data = source.read(MAX_BYTES + 1)
            else:
                data, resolved_url = fetcher(row['source_url'])
            with db:
                digest = save_blob(db, root, data)
                db.execute('''INSERT INTO image_archive_attempts
                    (snapshot_id,role,position,sha256,status,archived_at,acquisition,timing,resolved_url)
                    VALUES(?,?,?,?, 'ok',?,?,?,?)''',
                    (row['snapshot_id'], row['role'], row['position'], digest,
                     now(), acquisition, timing, resolved_url))
            result['archived'] += 1
        except Exception as exc:
            with db:
                db.execute('''INSERT INTO image_archive_attempts
                    (snapshot_id,role,position,status,archived_at,acquisition,timing,error)
                    VALUES(?,?,?,'failed',?,?,?,?)''',
                    (row['snapshot_id'], row['role'], row['position'], now(), acquisition, timing,
                     f'{type(exc).__name__}: {exc}'))
            result['failed'] += 1
    return result


def verify_archive(db, root):
    errors = []
    blobs = db.execute('SELECT * FROM image_blobs').fetchall()
    for row in blobs:
        path = Path(root) / row['relative_path']
        try:
            data = path.read_bytes()
            if len(data) != row['byte_size'] or hashlib.sha256(data).hexdigest() != row['sha256']:
                errors.append({'sha256': row['sha256'], 'error': 'content or size mismatch'})
            image_type(data)
        except (OSError, ValueError) as exc:
            errors.append({'sha256': row['sha256'], 'error': str(exc)})
    return {'checked': len(blobs), 'errors': errors}
