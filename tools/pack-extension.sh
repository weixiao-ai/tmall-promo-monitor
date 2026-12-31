#!/usr/bin/env bash
# 打一个不含本机密钥的干净ZIP包，方便发给朋友或复制到家里常开Windows/Mac电脑安装。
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
cat > "$PKG/README-INSTALL.txt" <<'TXT'
天猫竞品采集 Chrome 插件（v0.4.0）安装和使用说明
================================================

一、配置本机参数（只需做一次）
1. 将本压缩包解压到一个固定、不会误删的文件夹（例如 Windows 放 C:\tmall-monitor-extension，Mac 放 ~/tmall-monitor-extension）。
2. 在解压后的文件夹里，把 config.example.js 复制一份，重命名为：config.local.js
3. 用记事本 / 文本编辑器打开 config.local.js，按下面说明修改后保存：
   - server：保持 http://8.159.157.142/monitor（或填你自己的监控服务器地址）
   - key：向管理员单独获取 64 位签名密钥后填入（切勿公开外传）
   - agent：这台电脑的英文代号（小写字母/数字/连字符），例如 'friend-win'、'windows'
   - account_id：当前 Chrome 登录的淘宝账号标识（例如 'friend_88vip'；多人用不同账号时必须填不同值，同账号多台电脑填相同值）
   - batchSize / batchBreakSec：大批量采集时每采满 20 个自动休眠 180 秒，默认即可
   - slots（可选）：默认北京时间 00:30、12:00、20:30；如两台电脑共用同一账号，请错开时间或依赖服务端任务队列协同

二、在 Chrome 里加载插件
1. 打开 Chrome 浏览器，地址栏输入并回车：chrome://extensions
2. 打开页面右上角的「开发者模式」开关。
3. 点击左上角「加载已解压的扩展程序」，选择刚才解压出来的 tmall-monitor-extension 文件夹。
4. 点 Chrome 右上角拼图图标，把「天猫竞品采集」固定到工具栏。

三、登录与首次验证
1. 在同一个 Chrome 里打开 https://www.taobao.com 并用指定淘宝账号（建议 88VIP）正常扫码登录。
2. 点工具栏「天猫竞品采集」图标：
   - 点右上角「检测状态」，确认显示「服务器正常」和「淘宝Cookie:已登录」。
   - 打开任意天猫/淘宝商品详情页，点「检测当前商品页（不限活动期）」可立即核对提取结果。
   - 点「试采1个商品」（无活动排期时也会自动兜底试采 1 个已登记商品）。

四、日常注意事项
- 采集时间段保持电脑接通电源、不休眠、Chrome 处于打开状态。
- 采集弹出窗口时不要关闭或最小化（否则首屏截图会失败）。
- 遇到登录失效或滑块验证时插件会自动停下并保留窗口，由本人手动完成验证后，点面板「继续上次未完成」即可从断点继续，无需从头重采。
- 请勿在短时间内连续频繁点击试采，避免触发淘宝验证。
TXT
OUT_ABS=$(cd "$OUT_DIR" && pwd)
ZIP="$OUT_ABS/tmall-monitor-extension-$VER.zip"
rm -f "$ZIP"
(cd "$TMP" && zip -qr "$ZIP" tmall-monitor-extension)
echo "已生成安装包（不含密钥）：$ZIP"
