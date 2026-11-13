#!/usr/bin/env bash
# 网页上新加商品后立即采一次。参数：逗号分隔的watch_id。
set -uo pipefail
umask 077
cd /opt/tmall-promo-monitor/feasibility
[[ "${1:-}" =~ ^w[0-9]+(,w[0-9]+)*$ ]] || exit 2
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
echo "== $(date -Is) add $1" >> results/collect-cron.log
/usr/bin/flock -w 900 /tmp/tmall-browser.lock timeout 900 .venv/bin/python -m collector.collect_once --watch-id "$1" >> results/collect-cron.log 2>&1
echo "== $(date -Is) add exit $?" >> results/collect-cron.log
# 没采全就发飞书（单独进程，重新读密钥）
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
timeout 60 .venv/bin/python -m collector.notify batch >> results/collect-cron.log 2>&1
# 采完识别新出现的轮播图（单独进程，重新读密钥）
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
timeout 1800 .venv/bin/python -m collector.recognize >> results/collect-cron.log 2>&1
echo "== $(date -Is) recognize exit $?" >> results/collect-cron.log
