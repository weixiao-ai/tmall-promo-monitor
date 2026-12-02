#!/usr/bin/env bash
# 保存阿里云MySQL密码：粘贴密码后按Ctrl+D，试连通过才加密保存。
set -uo pipefail
umask 077
cd /opt/tmall-promo-monitor/feasibility
set -a; source /root/.config/tmall-feasibility/cookie-key.env; set +a
echo "粘贴MySQL密码，回车后按Ctrl+D："
.venv/bin/python -m collector.dbconf
