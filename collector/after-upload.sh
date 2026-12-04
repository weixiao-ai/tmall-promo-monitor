#!/usr/bin/env bash
# 家里电脑传完一轮后：发飞书、识别新出现的主图、入库阿里云MySQL。
set -uo pipefail
umask 077
exec 9>/tmp/tmall-after-upload.lock
flock 9
cd /opt/tmall-promo-monitor/feasibility
echo "== $(date -Is) received from home" >> results/collect-cron.log
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
if [[ "${1:-}" =~ ^[0-9]{8}T[0-9]{6}Z$ ]]; then
    timeout 60 .venv/bin/python -m collector.notify batch --run-id "$1" >> results/collect-cron.log 2>&1
else
    timeout 60 .venv/bin/python -m collector.notify batch >> results/collect-cron.log 2>&1
fi
timeout 1800 .venv/bin/python -m collector.recognize >> results/collect-cron.log 2>&1
echo "== $(date -Is) recognize exit $?" >> results/collect-cron.log
# 识图之后再入库，这一轮新识别的主图机制一起进MySQL
if [[ "${1:-}" =~ ^[0-9]{8}T[0-9]{6}Z$ ]]; then
    timeout 600 .venv/bin/python -m collector.warehouse load --run-id "$1" >> results/collect-cron.log 2>&1
    echo "== $(date -Is) warehouse exit $?" >> results/collect-cron.log
fi
