#!/usr/bin/env bash
# 更新淘宝Cookie：粘贴整串Cookie，加密保存后检查登录，结果发飞书。旧Cookie留在taobao-cookies.enc.prev。
set -uo pipefail
umask 077
cd /opt/tmall-promo-monitor/feasibility
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
/usr/bin/flock -w 300 /tmp/tmall-browser.lock timeout 300 .venv/bin/python -m collector.set_cookie
