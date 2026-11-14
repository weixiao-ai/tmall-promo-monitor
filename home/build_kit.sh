#!/usr/bin/env bash
# 打包家里电脑用的安装包（不含任何密钥）：bash home/build_kit.sh，生成 home/dist/tmall-monitor.zip
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf home/dist && mkdir -p home/dist/tmall-monitor/collector
cp home/*.bat home/requirements-home.txt home/dist/tmall-monitor/
for f in __init__ home home_service home_state collect_once run extract single_probe; do cp "collector/$f.py" home/dist/tmall-monitor/collector/; done
mkdir -p home/dist/tmall-monitor/docs/tickets
cp docs/home-pc-setup.md home/dist/tmall-monitor/docs/
# 安装包使用空白日志，更新时不覆盖用户已经留下的实验记录。
(cd home/dist && zip -qr tmall-monitor.zip tmall-monitor && rm -rf tmall-monitor)
ls -l home/dist/tmall-monitor.zip
