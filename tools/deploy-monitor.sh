#!/usr/bin/env bash
# 服务器发布脚本：校验线上已有文件与基线提交一致后备份、覆盖、重启服务并核对接口。
set -euo pipefail
cd "$(dirname "$0")/.."
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
base_files=(collector/{collect_once,ingest,recap,schedule,warehouse,web}.py demo/app_template.html)
new_files=(collector/{collect_once,ingest,recap,schedule,warehouse,web,queue,external_ingest}.py demo/app_template.html)
for file in "${base_files[@]}"; do
    mkdir -p "$stage/base/${file%/*}"
    git show "5d074d8:$file" > "$stage/base/$file"
done
for file in "${new_files[@]}"; do
    mkdir -p "$stage/new/${file%/*}"
    cp "$file" "$stage/new/$file"
done
cat > "$stage/install.sh" <<'REMOTE'
set -euo pipefail
stage=$PWD
cd /opt/tmall-promo-monitor/feasibility
exec 9>/tmp/tmall-after-upload.lock
flock -n 9 || { echo '入库进行中，停止发布'; exit 1; }
page=/usr/share/nginx/html/monitor/index.html
base_py=(collector/{collect_once,ingest,recap,schedule,warehouse,web}.py)
all_py=(collector/{collect_once,ingest,recap,schedule,warehouse,web,queue,external_ingest}.py)
for f in "${base_py[@]}"; do cmp "$stage/base/$f" "$f"; done
cmp "$stage/base/demo/app_template.html" "$page"
.venv/bin/python -m py_compile "$stage"/new/collector/*.py
stamp=$(date +%Y%m%d-%H%M%S)
for f in "${base_py[@]}"; do cp -p "$f" "$f.bak-$stamp"; done
cp -p "$page" "index.html.bak-$stamp"
rollback() {
    echo "检查失败，恢复 $stamp"
    for f in "${base_py[@]}"; do cp -p "$f.bak-$stamp" "$f"; done
    cp -p "index.html.bak-$stamp" "$page"
    systemctl restart tmall-monitor-web
}
trap rollback ERR
for f in "${all_py[@]}"; do cp "$stage/new/$f" "$f"; done
systemctl restart tmall-monitor-web
curl -fsS --retry 5 --retry-connrefused --max-time 30 http://127.0.0.1/monitor/api/state |
    .venv/bin/python -c 'import json,sys; d=json.load(sys.stdin); assert d["live"] and all("priced_runs" in r for r in d["recaps"]["all"]["rows"])'
cp "$stage/new/demo/app_template.html" "$page"
curl -fsS --max-time 10 http://127.0.0.1/monitor/ | cmp - "$page"
trap - ERR
echo "已发布，备份 $stamp"
REMOTE
if [[ ${1:-} == --prepare ]]; then
    cp -R "$stage/." "$2/"
    exit
fi
COPYFILE_DISABLE=1 tar -czf - -C "$stage" base new install.sh |
    ssh -o BatchMode=yes -o ConnectTimeout=8 root@8.159.157.142 'set -eu; dir=$(mktemp -d); trap '\''rm -rf "$dir"'\'' EXIT; cd "$dir"; tar xzf -; bash install.sh'
