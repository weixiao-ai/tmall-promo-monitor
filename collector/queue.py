"""服务端任务租约队列（Claim-Lease）：把整轮采集拆成单品任务，支持断点续跑、超时自动重派与多机协同。

状态原子落盘到 results/state/queue.json。不同账号（account_id）的队列互不混领。
"""
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

LOCK = threading.Lock()
DEFAULT_LEASE = 300
DEFAULT_MAX_ATTEMPTS = 2
JOIN_WINDOW = 1800  # 30分钟内同账号的未关闭定时队列允许续领或多机协领


def utc_run_id():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


class TaskQueue:
    def __init__(self, path, lease_seconds=DEFAULT_LEASE, max_attempts=DEFAULT_MAX_ATTEMPTS):
        self.path = Path(path)
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts

    def _load(self):
        try:
            data = json.loads(self.path.read_text())
            if isinstance(data, dict) and isinstance(data.get('runs'), dict):
                return data
        except (OSError, ValueError):
            pass
        return {'runs': {}}

    def _save(self, data):
        # 只保留最近30个队列记录，避免文件无限增长
        runs = data['runs']
        if len(runs) > 30:
            for k in sorted(runs.keys())[:-30]:
                runs.pop(k, None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        tmp.replace(self.path)

    def _reclaim_expired(self, run, now):
        changed = False
        for t in run['tasks']:
            if t['status'] == 'leased' and t.get('lease_until', 0) <= now:
                if t.get('attempts', 0) < self.max_attempts:
                    t['status'] = 'pending'
                    t['leased_by'] = None
                    t['lease_until'] = 0
                else:
                    t['status'] = 'done'
                    t['final_status'] = 'timeout_reclaimed'
                    t['leased_by'] = None
                    t['lease_until'] = 0
                changed = True
        return changed

    def _counts(self, run):
        pending = sum(1 for t in run['tasks'] if t['status'] == 'pending')
        leased = sum(1 for t in run['tasks'] if t['status'] == 'leased')
        done = sum(1 for t in run['tasks'] if t['status'] == 'done')
        return {'total': len(run['tasks']), 'pending': pending, 'leased': leased, 'done': done}

    def start(self, rows, mode='scheduled', agent=None, account_id='default_88vip',
              source_reason=None, resume_run_id=None, tiers=None, now=None):
        """创建或复用同账号未完成的采集队列。rows为空时直接返回empty。"""
        now = time.time() if now is None else now
        tiers = tiers or {}
        with LOCK:
            data = self._load()
            if resume_run_id and resume_run_id in data['runs']:
                run = data['runs'][resume_run_id]
                self._reclaim_expired(run, now)
                if not run.get('closed') and (self._counts(run)['pending'] > 0 or self._counts(run)['leased'] > 0):
                    self._save(data)
                    return {'run_id': run['run_id'], 'joined': True, 'mode': run['mode'],
                            'source_reason': run.get('source_reason'), **self._counts(run)}

            # 同账号近期未关闭的定时队列可直接协同消费，不重复开新批次
            if mode == 'scheduled':
                for rid in sorted(data['runs'].keys(), reverse=True):
                    run = data['runs'][rid]
                    if run.get('closed') or run.get('mode') != 'scheduled':
                        continue
                    if run.get('account_id') != account_id:
                        continue
                    if now - run.get('created_at', 0) > JOIN_WINDOW:
                        continue
                    self._reclaim_expired(run, now)
                    if self._counts(run)['pending'] > 0:
                        self._save(data)
                        return {'run_id': run['run_id'], 'joined': True, 'mode': run['mode'],
                                'source_reason': run.get('source_reason'), **self._counts(run)}

            if not rows:
                return {'run_id': None, 'joined': False, 'mode': mode, 'source_reason': source_reason,
                        'total': 0, 'pending': 0, 'leased': 0, 'done': 0}

            run_id = utc_run_id()
            while run_id in data['runs']:
                time.sleep(1.01)
                run_id = utc_run_id()
            priority = {'core': 0, 'changed': 1, 'longtail': 2}
            ordered = sorted(rows, key=lambda r: priority.get(tiers.get(r['product_id'], 'core'), 0))
            tasks = [{
                'watch_id': r['watch_id'],
                'product_id': r['product_id'],
                'source_url': r['source_url'],
                'tier': tiers.get(r['product_id'], 'core'),
                'status': 'pending',
                'attempts': 0,
                'lease_until': 0,
                'leased_by': None,
                'final_status': None,
            } for r in ordered]
            run = {
                'run_id': run_id,
                'mode': mode,
                'source_reason': source_reason,
                'account_id': account_id,
                'created_by': agent,
                'created_at': now,
                'closed': False,
                'stopped': None,
                'tasks': tasks,
            }
            data['runs'][run_id] = run
            self._save(data)
            return {'run_id': run_id, 'joined': False, 'mode': mode, 'source_reason': source_reason, **self._counts(run)}

    def claim(self, run_id, agent, count=1, now=None):
        now = time.time() if now is None else now
        count = max(1, min(int(count or 1), 10))
        with LOCK:
            data = self._load()
            run = data['runs'].get(run_id)
            if not run:
                raise ValueError('unknown_run_id')
            self._reclaim_expired(run, now)
            if run.get('closed'):
                return {'run_id': run_id, 'tasks': [], 'closed': True, **self._counts(run)}
            picked = []
            for t in run['tasks']:
                if len(picked) >= count:
                    break
                if t['status'] == 'pending':
                    t['status'] = 'leased'
                    t['attempts'] = t.get('attempts', 0) + 1
                    t['leased_by'] = agent
                    t['lease_until'] = now + self.lease_seconds
                    picked.append({k: t[k] for k in ('watch_id', 'product_id', 'source_url', 'tier', 'attempts')})
            self._save(data)
            return {'run_id': run_id, 'tasks': picked, 'closed': False, **self._counts(run)}

    def complete(self, run_id, watch_id, final_status):
        with LOCK:
            data = self._load()
            run = data['runs'].get(run_id)
            if not run:
                return False
            for t in run['tasks']:
                if t['watch_id'] == watch_id:
                    t['status'] = 'done'
                    t['final_status'] = final_status
                    t['lease_until'] = 0
                    self._save(data)
                    return True
            return False

    def close(self, run_id, stopped=None):
        with LOCK:
            data = self._load()
            run = data['runs'].get(run_id)
            if not run:
                return None
            run['closed'] = True
            run['stopped'] = stopped
            products, remaining = [], []
            for t in run['tasks']:
                st = t.get('final_status') if t['status'] == 'done' else 'skipped_batch_stopped'
                products.append({'watch_id': t['watch_id'], 'status': st})
                if st not in ('complete', 'partial', 'archiving'):
                    remaining.append({k: t[k] for k in ('watch_id', 'product_id', 'source_url')})
            self._save(data)
            return {'run_id': run_id, 'products': products, 'remaining_rows': remaining,
                    'stopped': stopped, 'account_id': run.get('account_id')}

    def summary(self, now=None):
        now = time.time() if now is None else now
        with LOCK:
            data = self._load()
            out = []
            for rid in sorted(data['runs'].keys(), reverse=True)[:5]:
                run = data['runs'][rid]
                self._reclaim_expired(run, now)
                out.append({
                    'run_id': rid,
                    'mode': run.get('mode'),
                    'account_id': run.get('account_id'),
                    'closed': bool(run.get('closed')),
                    'stopped': run.get('stopped'),
                    **self._counts(run),
                })
            return out
