# 项目地图（2026-11-20）

动手前先对照这份：要做的事跟「目的」和「当前生效的决定」对不上，先停下问用户。决定变了就改这里，细节和过程记WORKLOG。

## 目的

大促期间盯竞品：竞品在它卖得最好的商品上，什么时候给了什么价格和玩法。用来决定跟不跟价、加不加赠品，活动结束后给领导复盘，以后还要给品牌方。用户负责护肤和化妆品类。

## 当前生效的决定

| 日期 | 决定 |
|---|---|
| 11-13 | 价格以88VIP账号视角为准，不领券；不同账号的价格不放一起比 |
| 11-13 | 优惠前不叫原价，预计券后价不当成交价，享正装量不写成赠送正装；价格照抄页面标签 |
| 11-13 | 每次采集追加快照，图片按内容哈希存原图，导出用当时的图 |
| 11-13 | 首页是活动复盘 |
| 11-13 | 数据按ODS到ADS分层写进阿里云MySQL（数据模型草案D5、D7、D27）。12-02落地：库`tmall_promo_monitor`，表设计见数据模型草案第10节；服务器文件继续保留作原始备份。12-04起网页和Excel的采集结果、变化记录、复盘都从库里读 |
| 11-14 | 采集用Chrome扩展，在用户正常打开的Chrome里、用本人扫码的登录；遇到登录页或可见滑块就停，由本人处理；不做规避检测的事（隐藏自动化标记、指纹、代理、自动过验证） |
| 11-20 | 不在服务器上开淘宝（机房IP会被识别）；常驻采集机以后是家里的Windows电脑，现在是Mac |
| 11-20 | 数据只取页面自己发出的请求的返回和随页面下发的原始数据，不读页面上显示的文字（登录、滑块判断和首屏截图除外）；不脱离浏览器直接调淘宝接口 |
| 11-20 | 选品：锁定竞品店铺，店内可填搜索词，按店铺自带的销量排序取前5/10/20名，进榜就加，掉榜继续采到活动结束；可另外指定商品、可排除。删店或改搜索词，这家店带进来的商品不再采；只调小前几名的照采 |
| 11-20 | 采集由监测活动调度：活动前7天每天1轮，活动期每天3轮（0:30、12:00、20:30），没有活动不采 |
| 11-20 | 品牌只是活动上的标签，品牌分权限、成员分品牌查看先不做 |
| 11-20 | 分工：采集代码、服务器、网页由Claude直接做；只有用户点名的工单交给Codex。12-15 用户授权 Codex 本次全项目改造和上线 |
| 12-04 | MySQL分层精简（`docs/warehouse-redesign-20261204.md`）：去掉没人用的DWS和工具视图；和上一次采集比的规则只在`collector/warehouse.py`实现一份，结果存`dwd_change_event`，网页切MySQL后变化记录和复盘都读它；复盘继续由`recap.py`算，不在SQL里重写；`dim_watch_item`不并进`dim_product`。用户确认三处显示口径：规格连续两次没看到才报下架（D14），复盘的主图更换次数只算第一张，优惠增减按页面展示口径 |
| 12-01 | 详情页参数信息（功效、备案号等）取首屏数据里的`componentsVO.extensionInfoVO`中`BASE_PROPS`那组，不读图片；按参数名逐项比较变化 |
| 12-31 | 四大扩展性升级与无活动期试采：① 活动支持`smart`智能分层（指定链接、榜单前`core_top`名及列表页价变/新进/名次跃升商品每轮采，长尾每日1轮），店铺榜单自动对比上次生成异动清单；② 服务端`POST /api/ingest/item`改为后台异步归档原图并在`finish`汇合，新增服务端任务租约队列`collector/queue.py`（支持断点续跑、超时重派、同`account_id`多机协同）与扩展微批次休眠；③ 没有活动排期时，定时仍不采，但手动「试采1个商品」走`probe`模式从已登记清单兜底采1个；④ 百倍规模广度监测走外部合规数据适配器`collector/external_ingest.py`，与88VIP扩展按`account_id`严格隔离 |
| 11-20 | 代码写法：同一件事只查一次，不给自己人手动操作的功能做防护，注释只写看不出来的原因，测试花在有业务风险的地方 |

## 12-31 服务器已上线（含 12-15 审核改造与四大扩展性升级）

已通过 `bash tools/deploy-monitor.sh` 上线（备份 `20261231-164815`），包含 12-15 复盘/缺价/榜单截断修复（细节见 `docs/audit-20261215.md`）以及 12-31 异步原图归档、服务端任务租约队列、智能分层与列表预筛、无活动期试采与节点心跳。发布不批量重写历史数据。

## 现在怎么跑

1. 网页「监测活动」建活动：`demo/app_template.html`（服务器上是`/usr/share/nginx/html/monitor/index.html`），保存到`collector/web.py`的`save_campaigns`，存服务器`results/state/campaigns.json`。
2. 扩展定时醒来：`extension/background.js`的`runRound`。先`GET /api/ingest/shops`拿今天要读榜的店，打开销量页，`extension/hook.js`截列表请求，`extension/shop-top-items.js`解析，`POST /api/ingest/ranking`；服务器存`results/rankings/<日期>/`，进榜商品加进活动并登记到`data/feasibility/watchlist.csv`。
3. 再`GET /api/ingest/watchlist`拿这一轮要采的商品（排期规则`collector/schedule.py`），逐个打开商品页，`POST /api/ingest/item`；服务器`collector/ingest.py`校验入库到`results/full/<批次>/`，同时存首屏组件原文`components.json`；详情页参数信息由`collector/collect_once.py`的`base_props`拆进观察的`props`。
4. 一轮结束`POST /api/ingest/finish`，服务器跑`collector/after-upload.sh`：识别主图、没采全发飞书（`collector/notify.py`）。
5. 网页首页复盘按活动汇总：`collector/recap.py`，只算这个活动的商品。
6. 同一个`after-upload.sh`在识图之后跑`python -m collector.warehouse load --run-id <批次>`，把这一轮写进阿里云MySQL（`collector/warehouse.py`、`collector/warehouse.sql`）。对账`python -m collector.warehouse check`，粒度核对和查数SQL在`docs/warehouse-grain-check.sql`，各表粒度、每段核对什么和最近一次结果见`docs/warehouse-verify-20261204.md`。数据库密码加密存在服务器`mysql.enc`，用户运行`collector/set-db.sh`保存。
7. 网页后台`collector/web.py`的`load_db`从MySQL读成功的采集、规格价格（按页面顺序`seq`）、图片和`ads_change_alert`，复盘`collector/recap.py`的变化统计用这些变化事件。所以一轮传完要等识图和入库跑完，网页上才看得到；采集记录页的进度仍读`results/full/<批次>/batch.json`，是实时的。网页服务靠`EnvironmentFile`载入解密密钥（`collector/tmall-monitor-web.service`）。

签名密钥、飞书地址只在服务器和本机`extension/config.local.js`，不进仓库和聊天。

## 上线顺序

- 服务器和扩展接口有改动时，先部署服务器，再让用户在`chrome://extensions`刷新扩展。反过来新扩展会调到旧服务器没有的接口，整轮失败。
- 用户的Chrome从发布目录`~/tmall-monitor-extension`加载扩展，项目里`extension/`改了不会被用上。上线扩展：提交，跑`bash tools/release-extension.sh`，再请用户在`chrome://extensions`刷新。
- 部署前用`git show <上次部署的提交>:<文件>`和服务器上的文件对比，一致再覆盖，旧文件留`.bak-<日期>`。改了`collector/*.py`要重启`tmall-monitor-web`。

## 还没做完

- 规格价格整格为空：12-02入库时发现，同一规格在相邻两轮之间价格时有时无（547次），不只12-01那两轮。原因没查，变化提醒已不把它算改价。
- 优惠行改读`componentsVO`：等`components.json`攒够数据，和页面上读到的两行逐个对比11个商品，全对上再换（工单03第二轮复查）。
- 建双12活动：等用户给日期和要锁定的护肤品竞品店铺。
- 家里Windows电脑装扩展。
- 自家销量对照图：用户导出生意参谋日报，和竞品调价时间点画在一起。
- 给品牌方的复盘报告：首屏截图要打码（`collector/collect_once.py`里的`MASK_JS`）。

## 已经放弃的方向

- 服务器上无界面浏览器加复制Cookie：Cookie约6小时失效，第2个商品就弹滑块。
- 家里电脑跑Playwright程序（`collector/home.py`、`receive.sh`那一套）：程序控制的浏览器过不了淘宝重新确认登录。
- 服务器上正常Chrome加扩展：机房IP过不了验证。
- 每天固定一轮常驻采集：改成没有活动不采。
- 品牌→竞品店铺→商品三层和品牌演示页`brand-demo.html`：由监测活动取代。
