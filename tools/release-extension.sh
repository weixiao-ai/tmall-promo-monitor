#!/bin/bash
# 把已提交的扩展代码发布到Chrome加载的目录（2026-11-20起Chrome只从这里加载）。
# 项目里extension/改了没提交的代码不会被用户的Chrome用上；要上线就提交后再跑这个脚本。
# 用法：bash tools/release-extension.sh [发布目录]，默认 ~/tmall-monitor-extension
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:-$HOME/tmall-monitor-extension}"

if ! git diff --quiet HEAD -- extension; then
  echo "extension/里有没提交的改动，先提交再发布"; exit 1
fi
for f in extension/*.js; do node --check "$f"; done
node --test tests/test_shop_top_items.cjs tests/test_extension_core.cjs > /dev/null || { echo "扩展测试没通过，不发布"; exit 1; }

tmp=$(mktemp -d)
git archive HEAD extension | tar -x -C "$tmp"
cp extension/config.local.js "$tmp/extension/"  # 本机签名密钥，不进git
rm "$tmp/extension/config.example.js"
git rev-parse --short HEAD > "$tmp/extension/RELEASE"  # 记下发布的是哪个提交，排查时对照
mkdir -p "$DEST"
rsync -a --delete "$tmp/extension/" "$DEST/"
rm -rf "$tmp"

echo "已发布 $(grep -o '"version": "[^"]*"' "$DEST/manifest.json")（提交 $(cat "$DEST/RELEASE")）到 $DEST"
echo "到 chrome://extensions 点「天猫竞品采集」卡片上的刷新按钮"
