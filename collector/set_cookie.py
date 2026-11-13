"""更新服务器上的淘宝Cookie：从标准输入读浏览器里复制的整串Cookie，加密后替换taobao-cookies.enc，再检查一次登录。

用法：在自己电脑上运行 ssh root@8.159.157.142 /opt/tmall-promo-monitor/feasibility/collector/set-cookie.sh ，
粘贴Cookie后按回车，再按Ctrl+D。Cookie不进命令行参数、日志和聊天记录。
"""
import json
import os
import sys
from pathlib import Path

from collector.notify import bj, fernet, send

TARGET = Path('/root/.config/tmall-feasibility/taobao-cookies.enc')
NICK = ('dnk', 'tracknick', 'lid', '_nk_', 'lgc')


def parse(text):
    text = text.strip()
    if text.lower().startswith('cookie:'):
        text = text[7:]
    out = {}
    for part in text.replace('\n', ';').split(';'):
        name, eq, value = part.strip().partition('=')
        if eq and name and all(c not in name for c in ' ,'):
            out[name] = value.strip()
    return [{'name': k, 'value': v, 'domain': '.tmall.com', 'path': '/'} for k, v in out.items()]


def main():
    os.umask(0o077)
    f = fernet()
    print('请粘贴从浏览器复制的Cookie，粘贴完按回车，再按Ctrl+D：', file=sys.stderr, flush=True)
    cookies = parse(sys.stdin.read())
    names = {c['name'] for c in cookies}
    missing = [n for n in ('cookie2', '_tb_token_', 'unb') if n not in names]
    if missing or not names & set(NICK):
        raise SystemExit('这串Cookie里缺少登录信息（' + '、'.join(missing or ['昵称']) + '），可能是没登录时复制的，服务器上的Cookie没有改动')
    backup = TARGET.with_suffix('.enc.prev')
    if TARGET.exists():
        backup.write_bytes(TARGET.read_bytes())
        backup.chmod(0o600)
    tmp = TARGET.with_suffix('.tmp')
    tmp.write_bytes(f.encrypt(json.dumps(cookies).encode()))
    tmp.chmod(0o600)
    tmp.replace(TARGET)
    print(f'已加密保存，共{len(cookies)}项。正在检查登录状态……', file=sys.stderr, flush=True)
    from argparse import Namespace
    from collector.cookie_watch import check
    from collector.run import read_watchlist
    row = next(r for r in read_watchlist('data/feasibility/watchlist.csv') if r['watch_id'] == 'w008')
    args = Namespace(cookie_file=str(TARGET),
                     executable='/opt/tmall-promo-monitor/feasibility/browsers/chromium-1254/chrome-linux64/chrome')
    state, verification, _ = check(args, row)
    ok = state == 'page_shows_logged_in' and not verification
    print('登录正常，下一轮会按时采集。' if ok else f'登录检查没通过（{state}），请换一次Cookie再试。', file=sys.stderr)
    send('天猫竞品监测：Cookie已更新' if ok else '天猫竞品监测：新Cookie检查没通过',
         [f'更新时间：{bj()}（北京时间）', '登录检查通过，下一轮定时采集会正常进行。' if ok else f'登录检查结果：{state}，需要重新复制一次Cookie。'])


if __name__ == '__main__':
    main()
