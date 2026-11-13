#!/usr/bin/env bash
set -euo pipefail
umask 077
cd /opt/tmall-promo-monitor/feasibility
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
exec /usr/bin/flock -n /tmp/tmall-browser.lock timeout 120 .venv/bin/python -m collector.cookie_watch --until 2026-11-16T11:51:21+00:00
