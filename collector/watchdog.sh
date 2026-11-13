#!/usr/bin/env bash
# 每轮采集时间40分钟后检查家里电脑有没有传数据上来，没有就发飞书。北京时间1:10、12:40、21:10由cron调用。
set -uo pipefail
umask 077
cd /opt/tmall-promo-monitor/feasibility
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
timeout 60 .venv/bin/python -m collector.notify watchdog >> results/collect-cron.log 2>&1
