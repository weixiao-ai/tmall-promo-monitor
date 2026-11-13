# 竞品活动监测

- 使用用户授权的淘宝账号采集可见页面。淘宝Cookie只能加密后存库，密钥放服务器环境变量，不进代码、提交、日志、接口返回和报告，网页上不回显；不保存淘宝密码和收货地址（2026-11-13用户定：私人使用，Cookie登录为主，保留扫码登录备用）。
- 表结构以`docs/data-model-draft-20261113.md`为准，旧的SQLite加复制到MySQL的结构已作废。
- 保存完整来源链接。活动入口参数可能影响价格，不擅自删除。
- 以商品、SKU、观察环境和采集时间定位记录；每次观察追加快照，不覆盖历史。
- 每次采集同时保存图片URL与实际图片文件。按文件SHA-256去重，保留每次快照关联的具体图片版本；不能仅按URL跳过下载。
- 导出带图表格时优先读取对应快照的本地归档，不以源站最新图片替换历史版本。
- 补归档记录实际归档时间和来源，不把后续下载的图片冒充采集当时的图片。下载失败保留失败记录并可重试。
- 区分商品轮播图和SKU展示图；同一URL再次出现也记录本次关联及顺序。
- 不将“优惠前”改称原价；不把预计券后价当成交价；不将“享正装量”改写成赠送正装。
- 页面变化异步发生，切换SKU后核对所选SKU、价格、优惠和图片全部更新再入库。
- 仅采图链接不能证明图片内容未变；未下载校验时不生成内容哈希或声称已检测图片变化。
- 非平凡改动更新WORKLOG.md，运行与风险匹配的验证。
- 分工（2026-11-13晚用户改定）：采集代码、服务器操作也由Claude直接做，不再派给Codex。工单在`docs/tickets/`，当前阶段和已定决策见`docs/data-model-draft-20261113.md`第0节和第7节。服务器为`root@8.159.157.142`，本机SSH密钥可直连，代码在`/opt/tmall-promo-monitor/feasibility`。
- 天猫商品页首屏数据在`window.__ICE_APP_CONTEXT__.loaderData.home.data.res`，结构同`pcdetail.data.adjust`的data，带全部规格价格；详情图来自`mtop.taobao.detail.getdesc`。其中`deliveryVO`、`getaddresslist`含收货地址，`plusViewVO.headAtmosphereBeltVO`是账号专属提示，都不保存。
- 比较图片前后版本时，两边必须用同一种取图规则（都取原图）。下午旧样例存的是`_q50.jpg_.webp`压缩图，和现在的原图哈希不同，不能据此判定换图。
- 采集时遇到滑块或其他验证页面，停止这一轮并记录，不绕过、不自动完成验证。不下单、不领券、不改账号设置。
- 服务器定时任务（2026-11-13挂上，2026-11-14已全部停用，改由家里电脑采集，见下方）：`collector/collect-run.sh`每天0:30、12:00、20:30按清单采一轮，结果在服务器`results/full/<批次>/`，运行日志`results/collect-cron.log`；`collector/cookie-watch.sh`每2小时观察一次登录状态，72小时后自删。两者共用`/tmp/tmall-browser.lock`，同一时间只开一个浏览器。改清单就改服务器上的`data/feasibility/watchlist.csv`并同步回本地。
- 网页（2026-11-13部署，用户要求不加密码）：`http://8.159.157.142/monitor/`。页面文件是服务器`/usr/share/nginx/html/monitor/index.html`，直接放`demo/app_template.html`原文件（没有内嵌数据时从`/monitor/api/`读实时数据）；后台是systemd服务`tmall-monitor-web`（`python -m collector.web --port 8601`），nginx配置`/etc/nginx/default.d/tmall-monitor.conf`把`/monitor/api/`转给它。改了`collector/*.py`要重启这个服务。`/opt/tmall-promo-monitor`保持700权限，不为网页放宽。
- 首页是活动复盘（2026-11-13用户定：监测主要用于活动结束后复盘）。汇总逻辑在`collector/recap.py`，首页和复盘Excel共用，测试在`tests/test_recap.py`。活动存服务器`results/state/campaigns.json`，竞品组和代表规格存`results/state/meta.json`，都在网页「设置/活动与分组」里改。价格列照抄页面上的价格标签（如平台加补后），不改称到手价，没算进「可再享」的优惠。旧识别规则的轮次不参与玩法增减比较。
- 首屏截图（2026-11-13用户定）：不打码，原样保存。截图里有淘宝昵称、收货城市和区、账号消费券提示，网站又没有密码，这一点用户已知情。打码代码`MASK_JS`保留在`collector/collect_once.py`，恢复时在`first_screen`里重新调用。
- 飞书通知（2026-11-14挂上）：机器人地址加密存在服务器`/root/.config/tmall-feasibility/feishu-webhook.enc`，不进代码、提交、日志和回复。`collector/notify.py`负责发消息：每轮采集后没采全就发（同一轮只发一次，记在`results/state/notify.json`）；`collector/preflight.sh`在每轮采集前20分钟（北京时间0:10、11:40、20:10）检查登录，没通过就发。
- 更新淘宝Cookie：用户在自己电脑上运行`ssh root@8.159.157.142 /opt/tmall-promo-monitor/feasibility/collector/set-cookie.sh`，粘贴后按Ctrl+D。脚本会校验登录字段、加密替换、旧的留在`taobao-cookies.enc.prev`，再检查登录并发飞书。Cookie不要让用户贴进聊天。
- 2026-11-14 0:30那轮在第6个商品遇到登录失效，整轮中断。Cookie是11-13 18:32从浏览器复制的，约6小时后失效；`cookie-watch.sh`发现未登录后已把自己从cron删掉，现在由采集前检查代替。
- 采集位置（2026-11-14用户定）：改在用户家里一台常开的Windows电脑上采，服务器不再自己开淘宝。服务器上对照试验（整轮共用一个浏览器）第2个商品就弹滑块，说明机房IP加程序浏览器会被淘宝识别成机器人；不做隐藏自动化标记之类的规避。
- 家里电脑：程序`collector/home.py`，安装包由`bash home/build_kit.sh`打成`home/dist/tmall-monitor.zip`，放在服务器`/usr/share/nginx/html/monitor/tmall-monitor.zip`供下载，安装步骤`docs/home-pc-setup.md`。用有界面的Chrome和安装目录里的专用资料夹，登录在`home.py login`打开的同一种Chrome里扫码完成（Mac上普通方式打开的Chrome用钥匙串加密Cookie，采集时读不出来）。不复制Cookie。
- 上传通道：家里电脑的SSH密钥在服务器`authorized_keys`里用`restrict,command="collector/receive.sh"`限制，只能做watchlist、missing、upload三件事；`collector/receive.py`逐项校验tar包后整批放进`results/full`，再后台跑`collector/after-upload.sh`（发飞书、识别主图）。`collector/watchdog.sh`在每轮后40分钟检查有没有收到数据，家里电脑装好后再挂cron（1:10、12:40、21:10）。
- 判断登录：先看是否跳到login.或passport.域名，再看验证页文字；登录页上有「获取验证码」，顺序反了会误判成滑块。页面能打开但显示未登录也按login_required停下，不入库。

