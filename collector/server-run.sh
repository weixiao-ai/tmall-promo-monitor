#!/usr/bin/env bash
set -euo pipefail
umask 077
cd /opt/tmall-promo-monitor/feasibility
# Contains only a Fernet key, not the plaintext login Cookie.
set -a
source /root/.config/tmall-feasibility/cookie-key.env
set +a
export PLAYWRIGHT_BROWSERS_PATH=/opt/tmall-promo-monitor/feasibility/browsers
exec .venv/bin/python -m collector.run \
  --watchlist data/feasibility/watchlist.csv \
  --output results \
  --cookie-file /root/.config/tmall-feasibility/taobao-cookies.enc \
  --profile /dev/shm/tmall-feasibility-profile "$@"
