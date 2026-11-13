# 工单00可行性采集器

2026-11-13续测：Chromium已通过显式`executable_path`启动，第8个商品已验证页面登录显示及“平台加补后579元起”，见[报告第11节](../docs/feasibility-report.md)。下文批量入口尚未验收；本轮只使用文末的单商品探针。

此目录是文件型试验，不引用旧SQLite/MySQL代码，不建表、不做网站。当前实现用于初次环境和接口试跑；全SKU优惠与图片映射、逐规格补采尚未完成。`vision.py`已对9张历史商品图完成两个模型的实际调用；这不等于工单要求的50张正式图片样本。

`extract.py`只提取允许的字段；`run.py`串行加载商品页面，监听页面正常发出的详情接口响应。没有手工签名、HTTP重放、验证码处理或下单／领券操作。

本地校验：

```sh
python3 -m unittest collector.test_extract -v
```

服务器目录为`/opt/tmall-promo-monitor/feasibility`。使用已有Python 3.11创建独立`.venv`，不替换系统Python。依赖版本见`requirements.txt`，浏览器通过官方Playwright下载：

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install --index-url https://pypi.org/simple -r collector/requirements.txt
PLAYWRIGHT_BROWSERS_PATH="$PWD/browsers" .venv/bin/python -m playwright install chromium
```

服务器Alibaba Cloud Linux 3不在Playwright官方支持范围内，必须实际验证启动；不能把安装包下载完成视为运行可行。不自动升级系统、关闭安全校验或安装系统依赖来掩盖失败。

Cookie位于仓库外`/root/.config/tmall-feasibility/taobao-cookies.enc`，使用Fernet加密；密钥位于独立0600环境配置`cookie-key.env`，由包装脚本载入，解密后从进程环境移除，避免传给浏览器子进程。不要打印配置，不将其复制进仓库。用户提供的是Cookie请求头，没有原始域名／到期属性；本次仅按`.tmall.com`、路径`/`导入，不扩展到淘宝或其他域名。登录及88VIP资格必须由实际页面验证，当前只标记请求使用88VIP，不能预先保证。

持久浏览器资料位于服务器内存文件系统`/dev/shm/tmall-feasibility-profile`（0700），避免将解密会话写入项目或磁盘。可跨同一次服务器启动内的多轮采集使用；服务器重启后资料消失，下一次从加密配置重建，报告需记录这个边界。仅首次或加密Cookie文件更新时导入Cookie，不每轮重置会话。

准备好代码、清单和加密配置后运行：

```sh
bash collector/server-run.sh
```

`--limit 1`只用于一个商品的启动诊断。默认使用清单全部商品，商品间隔随机8至15秒，同一时间只开一个页面。运行退出码2表示部分完成或失败，需要读取记录，不应当作一次无记录的程序崩溃。

输出：`results/runs/<UTC批次ID>/batch.json`以及各商品目录中的白名单响应、结构骨架、图片清单和运行记录。实际原图位于`results/images/<哈希前2位>/<哈希>.<格式>`。复制证据回本机时只取runs目录，图片原文件留在服务器。验证页面截图仅截取验证提示所在区域，避免同时保存买家信息；找不到可安全截取的区域会记录未保存原因。

采集到验证页面或登录失效立即停止整个批次，剩余商品记为`skipped_batch_stopped`，不自动重试。未完成SKU图片映射时`complete=false`，不把HTTP 200或有部分价格当全部成功。截图、结构骨架和错误记录均不保存完整接口返回、请求头、账号或地址。

白名单范围：`data.item`指定商品字段；`data.skuCore.sku2info.<sku>.price/subPrice`的金额与价格标签；`data.skuBase`的SKU ID、属性路径及属性图片；`data.componentsVO.titleVO`商品标题／销量文本；`headImageVO.images`图片候选；`extensionInfoVO.infos`中DAILY_COUPON的优惠文本。确切保留路径写在每个响应的`field_paths`里。汇总键0排除；当前所选SKU无法确定时，优惠归属留为unresolved。

图片下载去掉已识别原始扩展名之后的格式／尺寸后缀，保存源URL与实际请求URL；原图请求失败记录失败，不把缩略图冒充原图。使用Pillow校验格式及结构，按SHA-256存储；每次出现的角色、顺序、SKU单独保留。

尚未启用cron/systemd定时或开始7天计时。Chromium下载在用户要求阶段交接时停止，尚未完成安装或启动验证。Playwright驱动已经启动验证成功，不能据此声称浏览器可用。

百炼Key已加密保存在服务器仓库外`/root/.config/tmall-feasibility/bailian-key.enc`，复用受限环境配置中的Fernet密钥。北京地域接口已实测成功；历史9张图的18份结果在`data/feasibility/historical-vision/`，Flash有1份缺少固定JSON字段。按2026年11月13日官方标准单价估算总计0.272496元，不等于账单扣费。准确率待人工审核。

重新生成交互核对文件（输出文件包含历史图片，仅作为本地交付，不放采集证据仓库）：

```sh
python3 -m collector.review \
  --manifest data/feasibility/historical-image-manifest.json \
  --image-root data \
  --results data/feasibility/historical-vision \
  --output /tmp/tmall-model-review.html
```

核对页支持切图、放大、两模型对照、审核状态、备注和JSON导出。审核暂存在浏览器本地，不自动上传或写数据库。已检查生成的JavaScript语法，交互尚未做浏览器端实测。

参考官方文档：[安装](https://playwright.dev/python/docs/intro)、[浏览器及系统支持](https://playwright.dev/python/docs/browsers)、[网络响应事件](https://playwright.dev/python/docs/network)。

## 单商品探针（2026-11-13续测）

`single_probe.py`固定只读清单第8行，并核对商品13106528311，不会运行另外8件。遇验证停止；先使用`.tmall.com`，页面明确显示未登录才在内存增加`.taobao.com`Cookie补试一次。用户已为本轮授权该域范围。页面价格同时支持“补贴后”和本轮实际观察到的“平台加补后”，保留“起”字，SKU和88VIP资格未核实。

服务器运行入口（不要用`server-run.sh --limit 1`替代，它会选第1件商品）：

```sh
cd /opt/tmall-promo-monitor/feasibility
umask 077
set -a
source /root/.config/tmall-feasibility/cookie-key.env
set +a
.venv/bin/python -m collector.single_probe \
  --executable /opt/tmall-promo-monitor/feasibility/browsers/chromium-1254/chrome-linux64/chrome
```

`--taobao-fallback-only`仅用于已有登录提示记录后的人工续测，直接导入双域，不自动循环重试。每次探针新建0700内存资料目录，并从已有密文重新导入会话Cookie；日志不含Cookie值。输出在`results/single-product/<run_id>/`，成功退出0，否则2。

安装通过官方ZIP解压完成，尚未安装独立headless shell和FFmpeg，原批量运行器默认启动方式不受此次验证覆盖。原运行器的Cookie导入标记也不能保证无expires的会话Cookie跨浏览器重启保留。不要据此启用批量或定时采集。
