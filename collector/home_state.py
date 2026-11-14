"""家用采集的频率、暂停与实验记录。只保存状态，不保存账号或凭据。"""
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

BJ = timezone(timedelta(hours=8))
SLOTS = ('00:30', '12:00', '20:30')
STOP_STATES = frozenset(('login_required', 'verification_required', 'login_unconfirmed', 'browser_error'))
COLUMNS = ('时间', '环境', '做法', '开页次数', '结果', '登录Cookie变化（只记名字）', '备注')


def current_slot(now):
    local = now.astimezone(BJ)
    for slot in reversed(SLOTS):
        if local.strftime('%H:%M') >= slot:
            return local.strftime('%Y-%m-%d') + ' ' + slot
    return (local - timedelta(days=1)).strftime('%Y-%m-%d') + ' ' + SLOTS[-1]


def scheduled_slot(now):
    """只在计划时间后的10分钟内启动；错过的轮次不集中补开页面。"""
    slot = current_slot(now)
    start = datetime.strptime(slot, '%Y-%m-%d %H:%M').replace(tzinfo=BJ)
    return slot if timedelta(0) <= now - start < timedelta(minutes=10) else None


class HomeState:
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        if not self.path.exists():
            return {'slots': [], 'paused': None}
        state = json.loads(self.path.read_text(encoding='utf-8'))
        if not isinstance(state.get('slots'), list) or state.get('paused') not in STOP_STATES | {None}:
            raise ValueError('invalid_home_state')
        return state

    def save(self, state):
        from collector.run import write_json
        write_json(self.path, state)

    def reserve(self, now, pages):
        if not 1 <= pages <= 11:
            return 'page_limit'
        state = self.read()
        if state['paused']:
            return state['paused']
        slot = current_slot(now)
        if not slot.startswith(now.astimezone(BJ).strftime('%Y-%m-%d')):
            return 'before_first_slot'
        if slot in state['slots']:
            return 'slot_already_attempted'
        # 在开页之前落盘，崩溃重启也不能重试同一轮。
        state['slots'] = (state['slots'] + [slot])[-30:]
        self.save(state)
        return None

    def pause(self, reason):
        if reason not in STOP_STATES:
            raise ValueError('invalid_pause_reason')
        state = self.read()
        state['paused'] = reason
        self.save(state)

    def resume_after_login(self):
        state = self.read()
        state['paused'] = None
        self.save(state)


class ExperimentLog:
    """先写计划，再在同一行补结果；未完成的计划在崩溃后仍可见。"""
    def __init__(self, path):
        self.path = Path(path)

    def _read(self):
        if not self.path.exists():
            return []
        with self.path.open(encoding='utf-8', newline='') as f:
            reader = csv.DictReader(f)
            if tuple(reader.fieldnames or ()) != COLUMNS:
                raise ValueError('invalid_experiment_header')
            return list(reader)

    def _write(self, rows):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        with tmp.open('w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator='\n')
            writer.writeheader()
            writer.writerows(rows)
        tmp.replace(self.path)

    def plan(self, run_id, pages, action='常驻Chrome采集'):
        rows = self._read()
        rows.append(dict(zip(COLUMNS, (
            datetime.now(timezone.utc).isoformat(timespec='seconds'), '家用电脑／专用有界面Chrome',
            action, f'计划最多{pages}；实际待记录', 'planned', '',
            f'{run_id}；首次登录拦截、验证码或状态不明即停；不自动重试',
        ))))
        self._write(rows)
        return len(rows) - 1

    def finish(self, index, opened, result, changed=()):
        rows = self._read()
        row = rows[index]
        row['开页次数'] = row['开页次数'].split('；')[0] + f'；实际{opened}'
        row['结果'] = result
        # 只接收Cookie名，不接收Cookie值、哈希、URL或异常文本。
        import re
        row['登录Cookie变化（只记名字）'] = ';'.join(sorted(
            n for n in set(changed) if re.fullmatch(r'[A-Za-z0-9_\-]{1,80}', n)))
        self._write(rows)
