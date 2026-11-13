#!/usr/bin/env bash
# 家里电脑专用SSH密钥的固定入口，只能调用collector.receive。
umask 077
cd /opt/tmall-promo-monitor/feasibility || exit 1
exec .venv/bin/python -m collector.receive
