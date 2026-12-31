#!/usr/bin/env bash
# 打一个不含本机密钥的干净ZIP包，方便直接复制到家里常开Windows电脑安装。
# 用法：bash tools/pack-extension.sh [输出目录]，默认 dist
set -euo pipefail
cd "$(dirname "$0")/.."
OUT_DIR="${1:-dist}"
mkdir -p "$OUT_DIR"

for f in extension/*.js; do node --check "$f"; done
node --test tests/test_shop_top_items.cjs tests/test_extension_core.cjs > /dev/null

VER=$(grep -o '"version": "[^"]*"' extension/manifest.json | cut -d'"' -f4)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
PKG="$TMP/tmall-monitor-extension"
mkdir -p "$PKG"
for f in manifest.json background.js hook.js page-helpers.js shop-top-items.js coupon-rows.js popup.html popup.js config.example.js; do
  cp "extension/$f" "$PKG/"
done
cat > "$PKG/WINDOWS-INSTALL.txt" <<'TXT'
Windows 常驻采集电脑安装步骤：
1. 把本文件夹解压到固定目录，如 C:\tmall-monitor-extension。
2. 复制 config.example.js 为 config.local.js，填入服务器签名 key，将 agent 改为 'windows'。
3. Windows 电源设置中把“接通电源时睡眠”设为“从不”，保持 Chrome 打开。
4. Chrome 打开 chrome://extensions -> 打开右上角“开发者模式” -> 点“加载已解压的扩展程序”，选本目录。
5. 在该 Chrome 登录指定 88VIP 淘宝账号，点插件面板「检测状态」与「试采1个商品」确认正常。
TXT
OUT_ABS=$(cd "$OUT_DIR" && pwd)
ZIP="$OUT_ABS/tmall-monitor-extension-$VER.zip"
rm -f "$ZIP"
(cd "$TMP" && zip -qr "$ZIP" tmall-monitor-extension)
echo "已生成 Windows 安装包（不含密钥）：$ZIP"
