#!/usr/bin/env bash
# 采集前20分钟检查淘宝登录状态，没通过就发飞书。北京时间0:10、11:40、20:10由cron调用。
set -uo pipefail
umask 077
cd /opt/tmall-promo-monitor/feasibility
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
echo "== $(date -Is) preflight" >> results/collect-cron.log
/usr/bin/flock -w 300 /tmp/tmall-browser.lock timeout 180 .venv/bin/python -m collector.notify check >> results/collect-cron.log 2>&1
echo "== $(date -Is) preflight exit $?" >> results/collect-cron.log
