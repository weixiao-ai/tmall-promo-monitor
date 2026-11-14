"""接收家里电脑传来的采集结果。只能通过受限SSH密钥调用（authorized_keys里用command=指定collector/receive.sh）。

家里电脑发来的命令在 SSH_ORIGINAL_COMMAND 里，只认三种：
- watchlist：返回在监测（没暂停）的商品清单
- missing：标准输入是一行一个图片SHA-256，返回服务器上还没有的
- upload <批次号>：标准输入是tar包，里面只能有batch.json、w编号/observation.json、w编号/first-screen.jpg、
  images/<前2位>/<哈希>.<格式>。逐项检查后整批放进results/full，图片按内容核对哈希后放进results/images。
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(os.environ.get('RECEIVE_ROOT', 'results'))  # 测试时改到临时目录；受限密钥调用时不会带这个变量
WATCHLIST = Path('data/feasibility/watchlist.csv')
RUN_RE = re.compile(r'\d{8}T\d{6}Z')
SHA_RE = re.compile(r'[0-9a-f]{64}')
FILE_RE = re.compile(r'(batch\.json|w\d{1,4}/(observation\.json|first-screen\.jpg)|images/[0-9a-f]{2}/[0-9a-f]{64}\.(jpg|png|gif|webp))')
MAX_TOTAL = 300 * 1024 * 1024


def image_exists(sha):
    return any((ROOT / 'images' / sha[:2]).glob(sha + '.*'))


def watchlist():
    from collector.run import read_watchlist
    try:
        paused = set(json.loads((ROOT / 'state/paused.json').read_text()))
    except (OSError, ValueError):
        paused = set()
    rows = [{k: r[k] for k in ('watch_id', 'product_id', 'source_url')} for r in read_watchlist(WATCHLIST)
            if r['watch_id'] not in paused]
    print(json.dumps(rows, ensure_ascii=False))


def missing():
    shas = [x for x in sys.stdin.read().split() if SHA_RE.fullmatch(x)][:5000]
    print('\n'.join(s for s in shas if not image_exists(s)))


def after_upload(run_id):
    if 'RECEIVE_ROOT' not in os.environ:
        subprocess.Popen(['bash', 'collector/after-upload.sh', run_id], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def upload(run_id):
    if not RUN_RE.fullmatch(run_id):
        raise SystemExit('bad_run_id')
    dest = ROOT / 'full' / run_id
    data = sys.stdin.buffer.read(MAX_TOTAL + 1)
    if len(data) > MAX_TOTAL:
        raise SystemExit('too_large')
    tmp = ROOT / 'incoming' / run_id  # 放在full外面：网页和提醒程序只扫full，读不到半截的批次
    shutil.rmtree(tmp, ignore_errors=True)
    images = []
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for m in tar.getmembers():
                if m.isdir():
                    continue
                if not m.isfile() or not FILE_RE.fullmatch(m.name):
                    raise SystemExit('unexpected_file')
                body = tar.extractfile(m).read()
                if m.name.startswith('images/'):
                    if hashlib.sha256(body).hexdigest() != Path(m.name).stem:
                        raise SystemExit('image_hash_mismatch')
                    images.append((m.name, body))
                    continue
                if m.name.endswith('.json'):
                    rec = json.loads(body)
                    if m.name != 'batch.json' and (rec.get('watch_id') != m.name.split('/')[0] or rec.get('run_id') != run_id):
                        raise SystemExit('record_mismatch')
                    if m.name == 'batch.json' and rec.get('run_id') != run_id:
                        raise SystemExit('record_mismatch')
                out = tmp / m.name
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(body)
        if not (tmp / 'batch.json').exists():
            raise SystemExit('batch_json_missing')
        if dest.exists():
            # 上传成功但SSH回复丢失时允许重传；任何记录差异都拒绝，绝不覆盖历史。
            incoming = {p.relative_to(tmp).as_posix(): p.read_bytes() for p in tmp.rglob('*') if p.is_file()}
            existing = {p.relative_to(dest).as_posix(): p.read_bytes() for p in dest.rglob('*') if p.is_file()}
            if incoming != existing:
                raise SystemExit('run_conflict')
            shutil.rmtree(tmp)
            print(json.dumps({'received': run_id, 'already_received': True}))
            after_upload(run_id)
            return
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)  # 被拒绝的包不留半截文件
        raise
    for name, body in images:
        p = ROOT / name
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(body)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp.rename(dest)  # 整批一次放进去，网页不会读到一半的结果
    print(json.dumps({'received': run_id, 'files': sum(1 for _ in dest.rglob('*') if _.is_file()), 'images': len(images)}))
    after_upload(run_id)


def main():
    os.umask(0o077)
    cmd = os.environ.get('SSH_ORIGINAL_COMMAND', '').split()
    if cmd == ['watchlist']:
        watchlist()
    elif cmd == ['missing']:
        missing()
    elif len(cmd) == 2 and cmd[0] == 'upload':
        upload(cmd[1])
    else:
        raise SystemExit('unsupported_command')


if __name__ == '__main__':
    main()
