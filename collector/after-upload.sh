#!/usr/bin/env bash
# 家里电脑传完一轮后：识别新出现的主图，没采全就发飞书。
set -uo pipefail
umask 077
cd /opt/tmall-promo-monitor/feasibility
echo "== $(date -Is) received from home" >> results/collect-cron.log
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
timeout 60 .venv/bin/python -m collector.notify batch >> results/collect-cron.log 2>&1
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
timeout 1800 .venv/bin/python -m collector.recognize >> results/collect-cron.log 2>&1
echo "== $(date -Is) recognize exit $?" >> results/collect-cron.log
