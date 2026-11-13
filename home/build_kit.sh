#!/usr/bin/env bash
# 打包家里电脑用的安装包（不含任何密钥）：bash home/build_kit.sh，生成 home/dist/tmall-monitor.zip
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf home/dist && mkdir -p home/dist/tmall-monitor/collector
cp home/*.bat home/requirements-home.txt home/dist/tmall-monitor/
for f in __init__ home collect_once run extract single_probe; do cp "collector/$f.py" home/dist/tmall-monitor/collector/; done
(cd home/dist && zip -qr tmall-monitor.zip tmall-monitor && rm -rf tmall-monitor)
ls -l home/dist/tmall-monitor.zip
