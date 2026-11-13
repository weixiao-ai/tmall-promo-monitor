#!/usr/bin/env bash
# 定时采集：按清单把全部商品采一轮。北京时间0:30、12:00、20:30由cron调用。
set -uo pipefail
umask 077
cd /opt/tmall-promo-monitor/feasibility
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
echo "== $(date -Is) start" >> results/collect-cron.log
# 和Cookie观察共用一把锁：最多等10分钟，整轮最长1小时
/usr/bin/flock -w 600 /tmp/tmall-browser.lock timeout 3600 .venv/bin/python -m collector.collect_once --watch-id all >> results/collect-cron.log 2>&1
echo "== $(date -Is) exit $?" >> results/collect-cron.log
# 没采全就发飞书（单独进程，重新读密钥）
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
timeout 60 .venv/bin/python -m collector.notify batch >> results/collect-cron.log 2>&1
# 采完识别新出现的轮播图（单独进程，重新读密钥）
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
timeout 1800 .venv/bin/python -m collector.recognize >> results/collect-cron.log 2>&1
echo "== $(date -Is) recognize exit $?" >> results/collect-cron.log
