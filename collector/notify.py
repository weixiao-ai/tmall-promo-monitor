"""飞书机器人通知：采集中断、采集前登录检查失败时发消息。

用法（都要先载入cookie-key.env）：
- set-webhook：从标准输入读机器人地址，加密存到feishu-webhook.enc，地址不进命令行参数和日志
- test：发一条测试消息
- batch：看最新一轮采集，没采全就通知；同一轮只发一次
- check：采集前的登录检查，未登录或遇到验证页面就通知（服务器自己采集时用，现在已停用）
- watchdog：每轮采集时间过去40分钟还没收到家里电脑的数据就通知（collector/watchdog.sh调用）
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

WEBHOOK = Path('/root/.config/tmall-feasibility/feishu-webhook.enc')
STATE = Path('results/state/notify.json')
FULL = Path('results/full')
SITE = 'http://8.159.157.142/monitor/'
BJ = timezone(timedelta(hours=8))
REASON = {'login_required': '需要本人重新登录淘宝', 'verification_required': '淘宝弹出了滑块或验证页面',
          'login_unconfirmed': '无法确认账号仍在登录状态', 'browser_error': '浏览器异常，已保守停止后续开页',
          'interrupted': '采集用的电脑中途睡眠，这一轮没跑完'}


def bj(iso=None):
    t = datetime.fromisoformat(iso) if iso else datetime.now(timezone.utc)
    return t.astimezone(BJ).strftime('%m-%d %H:%M')


_fernet = []


def fernet():
    """登录检查解密Cookie时会把密钥从环境变量里拿走，所以第一次用时就留一份。"""
    if not _fernet:
        from cryptography.fernet import Fernet
        key = os.environ.get('TMALL_COOKIE_KEY')
        if not key:
            raise SystemExit('encrypted key configuration missing')
        _fernet.append(Fernet(key.encode()))
    return _fernet[0]


def send(title, lines):
    """发飞书富文本消息。返回飞书的code，0为成功。"""
    conf = json.loads(fernet().decrypt(WEBHOOK.read_bytes()))
    body = {'msg_type': 'post', 'content': {'post': {'zh_cn': {'title': title, 'content':
            [[{'tag': 'text', 'text': x}] for x in lines] + [[{'tag': 'a', 'text': '打开监测网页', 'href': SITE}]]}}}}
    if conf.get('secret'):  # 机器人开了签名校验时才需要
        ts = str(int(time.time()))
        sign = hmac.new(f"{ts}\n{conf['secret']}".encode(), b'', hashlib.sha256).digest()
        body.update(timestamp=ts, sign=base64.b64encode(sign).decode())
    req = urllib.request.Request(conf['url'], data=json.dumps(body, ensure_ascii=False).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=15) as r:
        code = json.load(r).get('code')
    print(json.dumps({'notify': title, 'code': code}, ensure_ascii=False), flush=True)
    return code


def load_state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def save_state(data):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(data))


def titles():
    """watch_id -> 商品名（取最近一次采到的标题），消息里不只写编号。"""
    out = {}
    for f in sorted(FULL.glob('*/w*/observation.json')):
        try:
            r = json.loads(f.read_text())
            out[r['watch_id']] = r['observation']['item']['title'][:20]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return out


def batch_message(b, names):
    """一轮采集没采全时的消息；采全了返回None。"""
    ps = b['products']
    ok = [p for p in ps if p['status'] in ('complete', 'partial')]
    if len(ok) == len(ps) and not b.get('stopped'):
        return None
    name = lambda w: f"{w} {names.get(w, '')}".strip()
    skipped = [p['watch_id'] for p in ps if p['status'] == 'skipped_batch_stopped']
    failed = [p for p in ps if p['status'] not in ('complete', 'partial', 'skipped_batch_stopped')]
    lines = [f"开始时间：{bj(b['started_at'])}（北京时间）", f"采到 {len(ok)} 个，共 {len(ps)} 个"]
    if b.get('agent'):
        lines.insert(1, f"采集电脑：{b['agent']}")
    if b.get('stopped'):
        stop = next((p for p in failed if p['status'] == b['stopped']), None)
        lines.append(f"中断原因：{REASON.get(b['stopped'], b['stopped'])}" + (f"，停在 {name(stop['watch_id'])}" if stop
                     else '' if b['stopped'] == 'interrupted'
                     else '，停在读店铺销量榜，商品还没开始采' if b.get('stopped_at') == 'shops'
                     else '，采集用的浏览器里没有登录信息，一个商品都没开'))
        if skipped:
            lines.append(f"没采的 {len(skipped)} 个：" + '、'.join(name(w) for w in skipped))
        home = b.get('source') == 'home'
        if b.get('source') == 'chrome_extension' and b['stopped'] == 'interrupted':
            lines.append('需要处理：不是登录问题。采集时间点电脑要开着、接上电源，不能合盖或睡眠；'
                         '电脑醒着时点扩展面板里的「现在采一轮」补采。')
        elif b.get('source') == 'chrome_extension':
            lines.append('需要处理：在装了采集扩展的Chrome里打开淘宝，确认还是88VIP账号登录（需要就扫码）；'
                         + ('弹出的验证由本人完成，程序不会处理；' if b['stopped'] == 'verification_required' else '')
                         + '处理好后点扩展面板里的「现在采一轮」补采。')
        elif b['stopped'] in ('login_required', 'login_unconfirmed'):
            lines.append('需要处理：在家里电脑上双击2-login.bat，用88VIP账号扫码，之后保持专用Chrome打开。'
                         '确认成功后等待下一计划时段；本轮不自动重试。' if home
                         else '需要处理：用88VIP账号重新登录淘宝，更新服务器上的Cookie，然后补采这一轮。')
        else:
            lines.append('采集已暂停，后续定时任务不会继续开淘宝页面。请到家里电脑由本人检查专用Chrome；'
                         '处理后通过2-login.bat确认登录，等待下一计划时段。程序不会自动过验证。' if home
                         else '需要处理：先在自己电脑上打开淘宝看是否要验证，程序不会自动过验证，处理好后补采。')
    for p in failed:
        if p['status'] != b.get('stopped'):
            lines.append(f"{name(p['watch_id'])}：{p['status']}{'（' + p['error_type'] + '）' if p.get('error_type') else ''}")
    return lines


def notify_batch(run_id=None):
    if run_id is not None and not re.fullmatch(r'\d{8}T\d{6}Z', run_id):
        raise ValueError('invalid_run_id')
    done = ([FULL / run_id] if run_id else sorted(d for d in FULL.iterdir() if (d / 'batch.json').exists()))
    if not done:
        return
    d = done[-1]
    st = load_state()
    if d.name in st.get('batches', []):
        return
    b = json.loads((d / 'batch.json').read_text())
    lines = batch_message(b, titles())
    if lines:
        title = '天猫竞品监测：采集中断' if b.get('stopped') else '天猫竞品监测：有商品没采到'
        if send(title, lines) != 0:
            return  # 没发出去，下次再试
    st['batches'] = (st.get('batches', []) + [d.name])[-50:]
    save_state(st)


def notify_check(args):
    from collector.cookie_watch import check
    from collector.run import read_watchlist
    row = next(r for r in read_watchlist(args.watchlist) if r['watch_id'] == 'w008')
    try:
        state, verification, seconds = check(args, row)
    except Exception as exc:
        state, verification, seconds = 'error:' + type(exc).__name__, False, None
    print(json.dumps({'preflight': state, 'verification': verification, 'seconds': seconds}), flush=True)
    if state == 'page_shows_logged_in' and not verification:
        return
    if verification:
        reason = '淘宝弹出了滑块或验证页面'
    elif state == 'not_logged_in':
        reason = '淘宝账号已经不是登录状态（Cookie失效）'
    else:
        reason = f'没判断出登录状态（{state}），可能是页面没打开'
    send('天猫竞品监测：采集前检查没通过', [
        f'检查时间：{bj()}（北京时间）', f'问题：{reason}',
        '下一轮定时采集大约20分钟后开始，不处理的话这一轮会在第一个商品就停下。',
        '需要处理：用88VIP账号重新登录淘宝，更新服务器上的Cookie。'])


def notify_watchdog():
    """这一轮的采集时间过去40分钟，看有没有在那之后开始的批次；没有活动要采的日子不报。"""
    from collector import web
    if not web.due_rows() and not web.shops_due():
        print(json.dumps({'watchdog': 'no_active_campaign'}), flush=True)
        return
    now = datetime.now(timezone.utc)
    recent = [d for d in FULL.iterdir() if d.is_dir() and re.fullmatch(r'\d{8}T\d{6}Z', d.name)
              and (now - datetime.strptime(d.name, '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)).total_seconds() < 50 * 60]
    # 仅登录事件没有商品采集，不能用来压掉漏采通知。
    recent = [d for d in recent if (d / 'batch.json').is_file()
              and json.loads((d / 'batch.json').read_text()).get('purpose') != 'login']
    print(json.dumps({'watchdog': [d.name for d in recent]}), flush=True)
    if recent:
        return
    send('天猫竞品监测：采集电脑没有传数据上来', [
        f'检查时间：{bj()}（北京时间）', '这一轮定时采集过去40分钟了，服务器还没收到采集扩展上传的结果。',
        '可能是电脑关机、睡眠、断网，或者 Chrome 没有开着。',
        '需要处理：确认采集电脑开着且 Chrome 正在运行，在扩展面板里看最近日志，需要时点「现在采一轮」补采。'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['set-webhook', 'test', 'batch', 'check', 'watchdog'])
    p.add_argument('--run-id', help='通知指定的已上传批次，支持断网后的乱序补传')
    p.add_argument('--watchlist', default='data/feasibility/watchlist.csv')
    p.add_argument('--cookie-file', default='/root/.config/tmall-feasibility/taobao-cookies.enc')
    p.add_argument('--executable', default='/opt/tmall-promo-monitor/feasibility/browsers/chromium-1254/chrome-linux64/chrome')
    a = p.parse_args()
    os.umask(0o077)
    fernet()
    if a.mode == 'set-webhook':
        url, *rest = sys.stdin.read().split()
        if not url.startswith('https://open.feishu.cn/open-apis/bot/v2/hook/'):
            raise SystemExit('不是飞书机器人地址')
        WEBHOOK.write_bytes(fernet().encrypt(json.dumps({'url': url, 'secret': rest[0] if rest else ''}).encode()))
        WEBHOOK.chmod(0o600)
        print('saved')
    elif a.mode == 'test':
        send('天猫竞品监测：通知测试', [f'发送时间：{bj()}（北京时间）', '以后采集中断、采集前登录检查没通过，都会发到这个群。'])
    elif a.mode == 'batch':
        notify_batch(a.run_id)
    elif a.mode == 'watchdog':
        notify_watchdog()
    else:
        notify_check(a)


if __name__ == '__main__':
    main()
