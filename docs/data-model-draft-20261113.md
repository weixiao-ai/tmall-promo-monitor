# 数据模型草案：数据域、ER图、ODS到ADS分层

状态：草案，2026-11-13，待和用户逐张确认。确认前不建表、不迁移。旧的SQLite和MySQL测试库结构作废，测试库9条样例数据不迁移。

## 0．已定决策（2026-11-13拷问结论）

| 编号 | 决定 |
|---|---|
| D1 | 用途是大促期间给品牌方或代运营跟踪竞品，核心决定是跟不跟价、调不调赠品机制 |
| D2 | 一天采3次：北京时间0:30、12:00、20:30 |
| D3 | 价格以88VIP账号视角为准，用专门的监测账号，不领券；不同账号采到的价格不放在一起比 |
| D4 | 规模先按5家店、每家10到20个商品设计，具体数量待用户和朋友确认 |
| D5 | 服务器采集，写进阿里云MySQL，图片放阿里云OSS，服务器网页看结果、下载Excel |
| D6 | 先让Codex在服务器上做一周可行性测试（扫码登录，一天3次、每次20个商品）；跑不通就退回Mac采集、服务器展示 |
| D7 | 表结构按MySQL重新设计；保留图片按内容哈希去重的思路和价格口径规则 |
| D8 | 价格类优惠取接口JSON；买赠、加量等只在图片上的机制，用低价视觉模型识别新图片，同一张图只识别一次 |
| D9 | 图片识别出的机制先进待审核，人工确认后才进入报表；JSON取到的优惠直接入库 |
| D10 | V1报表做A每日价格明细（即Excel）、B变化提醒、C单品大促时间线；D店铺横向对比放下一版 |
| D11 | 只采竞品，表上留本品和竞品的标记 |
| D12 | 接口数据获取由Codex实现；本草案定的是它要交回来的数据要落进哪几张表 |
| D13 | DWS和ADS先做视图，ODS和DWD做实体表；变慢了再改成每轮采集后刷新的表 |
| D14 | SKU连续两次完整采集都没出现才算下架 |
| D15 | 优惠按采集时间落在哪个大促阶段自动挂上，拿不准的留空 |
| D16 | 图片识别范围：轮播图、SKU图、活动横幅，加详情页前3张 |
| D17 | 图片识别结果由使用者审核，用户给谁开了审核权限谁就能审 |
| D18 | 最终产品是部署在服务器上的ToB在线软件，管理员在网页里配置采集内容；配置域按这个重新设计（见第7节待拷问） |

## 1．业务流程

```text
配置监测商品 → 每天3个时间点生成采集批次 → 每个商品一个采集任务
→ 浏览器打开商品页，拦截接口JSON、读DOM、下载图片
→ ODS原样落库（脱敏、只留白名单字段）
→ 解析成DWD明细：SKU价格、优惠、图片出现
→ 新图片送视觉模型 → 识别结果待审核 → 人工确认
→ DWS汇总：每个时间点的价格、优惠持续区间、图组版本
→ ADS报表：价格明细Excel、变化提醒、大促时间线
```

## 2．数据域

| 数据域 | 管什么 | 主要表 |
|---|---|---|
| 配置域 | 谁在用、监测哪些商品、用哪个账号、什么时候采、改动记录 | app_user、audit_log、watch_item、collector_account、collect_setting、alert_rule |
| 采集执行域 | 每次采集的批次、任务、状态、失败原因 | crawl_batch、crawl_task |
| 商品域 | 店铺、商品、SKU，以及名称随时间的变化 | dim_shop、dim_product、dim_sku |
| 价格域 | 每次采集每个SKU的各类价格 | dwd_sku_price |
| 促销域 | 大促活动、各种优惠机制、适用哪些SKU | dim_campaign、dim_promo_type、dwd_promo |
| 图片域 | 图片文件、每次出现的位置、识别结果、审核 | dim_image、dwd_image_occurrence、dwd_image_extraction |

配置域和采集执行域是业务系统用的表，不进数仓分层，但所有数仓表都靠crawl_task_id追溯来源。

## 3．比较口径（贯穿所有层）

两条价格能放在一起比，必须同时满足：同一个SKU、同一个监测入口（watch_item，链接参数不同算不同入口）、同一个采集账号。这三个合起来叫**比较键**。变化提醒和时间线都只在同一个比较键内部计算。

## 4．ER图

```mermaid
erDiagram
    app_user ||--o{ watch_item : creates
    app_user ||--o{ audit_log : writes
    dim_product ||--o{ watch_item : "entered via"
    collector_account ||--o{ crawl_batch : runs
    crawl_batch ||--o{ crawl_task : contains
    watch_item ||--o{ crawl_task : "collected by"

    dim_shop ||--o{ dim_product : sells
    dim_product ||--o{ dim_sku : has

    crawl_task ||--o{ ods_api_response : receives
    crawl_task ||--o{ ods_dom_capture : reads
    crawl_task ||--o{ ods_image_fetch : downloads

    crawl_task ||--o{ dwd_sku_price : produces
    dim_sku ||--o{ dwd_sku_price : priced
    crawl_task ||--o{ dwd_promo : produces
    dim_promo_type ||--o{ dwd_promo : classifies
    dim_campaign |o--o{ dwd_promo : "belongs to"
    dwd_promo ||--o{ dwd_promo_sku : "applies to"
    dim_sku ||--o{ dwd_promo_sku : covered

    crawl_task ||--o{ dwd_image_occurrence : shows
    dim_image ||--o{ dwd_image_occurrence : "is file of"
    dim_sku |o--o{ dwd_image_occurrence : "sku image"
    dim_image ||--o{ dwd_image_extraction : "read by model"
    dwd_image_extraction ||--o{ dwd_promo : "image-derived"
```

## 5．分层表清单

### 配置和执行（业务表）

| 表 | 一行是什么 | 关键字段 |
|---|---|---|
| app_user | 一个网页用户 | id、名称、登录名、密码哈希、角色（所有者/成员）、状态（正常/停用） |
| audit_log | 一次配置改动 | id、user_id、操作、改的表和记录ID、改前JSON、改后JSON、时间、被谁撤销 |
| watch_item | 一个监测入口 | id、product_id、完整链接、链接参数哈希、本品或竞品、启用状态、创建人 |
| collector_account | 一个淘宝采集账号 | id、别名、会员身份（88VIP）、登录方式（Cookie/扫码）、加密后的Cookie、Cookie更新时间、登录状态、最后验证时间。不存淘宝密码和收货地址 |
| collect_setting | 全局采集设置（只有一行） | 采集时间点、是否采详情页图片、是否开图片识别 |
| alert_rule | 一条提醒规则 | id、类型（改价/新优惠/换图/SKU变化）、阈值（如价格变化超过多少）、启用状态 |
| crawl_batch | 某个时间点的一轮采集 | id、计划时间（0:30/12:00/20:30）、账号、开始结束时间、状态 |
| crawl_task | 一个商品在一轮里的采集 | id、batch_id、watch_item_id、状态（排队/采集中/完成/部分完成/失败/待登录）、各阶段完成标记（价格、优惠、图片）、错误信息、租约到期时间 |

### ODS：原样落库，只追加不修改

| 表 | 一行是什么 | 关键字段 |
|---|---|---|
| ods_api_response | 一次接口响应 | task_id、接口名和版本、请求时间、响应时间、ret、白名单字段JSON、解析器版本 |
| ods_dom_capture | 一次DOM读取 | task_id、选中的sku_id、读取时间、页面文字JSON |
| ods_image_fetch | 一次图片下载尝试 | task_id、源链接、角色、顺序、sku_id、sha256、状态、下载时间、错误 |

接口完整响应里有买家收货地址，所以ODS只存白名单字段，不存整份响应。

### DIM：维度

| 表 | 一行是什么 | 关键字段 |
|---|---|---|
| dim_shop | 一家店 | 平台、平台店铺ID、店名、店铺类型（旗舰店等） |
| dim_product | 一个商品 | 平台商品ID、shop_id、当前标题、首次出现时间 |
| dim_sku | 一个SKU | 平台SKU ID、product_id、当前规格名、首次出现、最后出现 |
| dim_campaign | 一次大促 | 名称（双11）、预售、开门红、正式、返场等阶段及起止时间 |
| dim_promo_type | 优惠机制枚举 | 平台补贴、官方立减、满减、店铺券、消费券、会员价、买赠、加量、限时直降、预售定金 |
| dim_image | 一份图片文件 | sha256、OSS路径、字节数、格式、宽高、首次入库时间 |

商品标题、规格名会变，历史值从DWD里查，维度表只放当前值。

### DWD：清洗后的明细

| 表 | 粒度 | 关键字段 |
|---|---|---|
| dwd_sku_price | 任务×SKU | 优惠前价、补贴后价、预计券后价（都按分存）、页面原始价格标签、来源（接口/DOM）、两边冲突标记、是否可比 |
| dwd_promo | 任务×一条优惠 | 原文、机制类型、所属大促、金额、门槛、已享/可享/未知、**是否已算进补贴后价（是/否/未知）**、来源（接口/图片识别）、审核状态 |
| dwd_promo_sku | 优惠×SKU | 这条优惠适用哪些SKU；查不清就挂商品级 |
| dwd_image_occurrence | 任务×角色×顺序 | 图片sha256、源链接、角色（轮播/SKU图/详情/活动横幅）、sku_id、顺序 |
| dwd_image_extraction | 图片×模型版本×规则版本 | 图上原文、识别出的机制JSON、模型名、审核状态、审核人、审核时间 |

### DWS：汇总

| 表 | 粒度 | 用途 |
|---|---|---|
| dws_sku_price_slot | 比较键×日期×时间点 | 每个时间点一条有效价格，没采到就留空，不往前补 |
| dws_promo_period | 比较键×优惠 | 这条优惠第一次看到、最后一次看到的时间，给时间线用 |
| dws_image_set_version | 商品×角色×图组版本 | 整组图片按顺序拼出的指纹，指纹变了就是换图 |

### ADS：报表

| 表 | 对应报表 | 一行是什么 |
|---|---|---|
| ads_price_detail | A每日价格明细（Excel） | 一个SKU一次采集：店、商品、规格、三种价格、优惠列表、SKU图 |
| ads_change_alert | B变化提醒 | 一次变化：比较键、变化类型（改价/新优惠/优惠结束/换图/SKU新增或下架）、前后值、两次采集时间 |
| ads_product_timeline | C单品大促时间线 | 商品×日期×时间点：各SKU价格和当时生效的优惠 |

## 6．第一版待讨论项

已全部定下，见第0节D13到D17。

## 7．ToB配置域

| 编号 | 决定 |
|---|---|
| D19 | 不做多租户。只有用户本人和一个朋友使用，用户要能管控朋友的操作 |
| D20 | 淘宝采集账号由用户提供，客户不碰；登录方式待定（扫码还是粘贴Cookie） |
| D21 | 同一个监测入口只采一次；图片识别结果按图片哈希共用 |
| D22 | 管理员可配置：监测商品（粘贴、批量导入、启停）、采集时间点（平台给定时段内，每天最多3次）、采集范围（详情页图片、图片识别开关）、提醒规则 |
| D23 | V1不做收费；开始收费前先做合规咨询 |

| D24 | 淘宝登录以粘贴Cookie为主，保留扫码登录作为备用。Cookie加密后存库，密钥只放服务器环境变量，不进代码、日志和接口返回，网页上贴进去后不再回显 |
| D25 | 两种角色：所有者（用户本人）和成员（朋友）。成员能用全部功能；所有者额外能停用成员账号、查看并撤销成员的每次改动（audit_log） |

第5节配置和执行的表已按D19到D25改过。

### 2026-11-13第一性原理复查后的调整

| 编号 | 决定 |
|---|---|
| D26 | 先验证再设计：第0步可行性测试通过前，暂停确认ODS及以下各层字段。测试结果可能改动表结构 |
| D27 | 分三步交付：第0步可行性测试（服务器Cookie采集加图片识别准确率）；第1步采集脚本定时跑、数据进MySQL、每天生成带图Excel，商品清单用表格维护；第2步网站（配置、审核、变化和时间线、权限） |
| D28 | 第一版不做：可配置提醒规则（固定为有变化就列出）、撤销改动（只记日志）、任务租约（单进程）、扫码登录。对应的alert_rule表、audit_log的撤销字段、crawl_task的租约字段、login_method的qr取值先保留在草案里，建表时不建 |
| D29 | 今年双11已基本结束，目标改为赶上双12或年货节 |

## 8．字段明细（逐层确认）

通用约定：主键`id BIGINT`自增；时间一律`DATETIME(3)`存UTC，网页按展示时区换算；金额`BIGINT`按分存，未知为NULL，不用0代替；枚举用`VARCHAR`加CHECK约束，方便以后加值；字符集utf8mb4。

### 8.1 配置和执行层（2026-11-13已确认）

确认时定下：判断同一入口时忽略skuId；网页时间按北京时间显示；提醒第一版只在网页显示，不推送；任务失败自动重试2次，之后可手动重试；审核操作也记进audit_log。

**app_user 用户**

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT | 主键 |
| username | VARCHAR(64) | 登录名，唯一 |
| display_name | VARCHAR(64) | 显示名 |
| password_hash | VARCHAR(255) | 网页登录密码的哈希，不存明文 |
| role | VARCHAR(16) | owner所有者／member成员 |
| status | VARCHAR(16) | active正常／disabled停用 |
| disabled_at、disabled_by | DATETIME(3)、BIGINT | 停用时间和操作人 |
| last_login_at | DATETIME(3) | 最后登录时间 |
| created_at | DATETIME(3) | 创建时间 |

**audit_log 操作日志**（只追加）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT | 主键 |
| user_id | BIGINT | 谁改的 |
| action | VARCHAR(16) | create／update／delete／enable／disable／review／revert |
| table_name、record_id | VARCHAR(64)、BIGINT | 改的是哪张表哪条记录 |
| before_json、after_json | JSON | 改前改后；Cookie字段只记已更新，不记内容 |
| created_at | DATETIME(3) | 时间 |
| reverted_by_log_id | BIGINT | 被哪条revert日志撤销，没撤销为NULL |

**watch_item 监测入口**

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT | 主键 |
| platform | VARCHAR(16) | tmall／taobao |
| platform_product_id | VARCHAR(32) | 从链接id参数取，录入时就能拿到 |
| product_id | BIGINT | 关联dim_product，第一次采集成功后补上 |
| source_url | TEXT | 用户粘贴的完整链接，原样保存 |
| entry_key | CHAR(64) | 去重键：链接参数排序后（去掉skuId）算SHA-256，唯一 |
| entry_label | VARCHAR(64) | 入口备注，如百亿补贴入口 |
| is_own | TINYINT | 1本品／0竞品 |
| status | VARCHAR(16) | active／paused／archived |
| note | VARCHAR(255) | 备注 |
| created_by、created_at、updated_at | | 创建人和时间 |

**collector_account 淘宝采集账号**

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT | 主键 |
| alias | VARCHAR(64) | 别名，不存淘宝账号名 |
| vip_status | VARCHAR(16) | 88vip／none／unknown |
| login_method | VARCHAR(16) | cookie／qr |
| cookie_ciphertext | VARBINARY(8192) | 加密后的Cookie，扫码登录时为NULL |
| cookie_key_version | INT | 用哪一版密钥加密，换密钥时用 |
| cookie_updated_at | DATETIME(3) | Cookie最后更新时间 |
| login_status | VARCHAR(16) | ok／expired过期／risk_blocked被风控／unknown |
| last_verified_at、last_error | DATETIME(3)、VARCHAR(255) | 最后一次验证登录的时间和错误 |
| status | VARCHAR(16) | active／disabled |

**collect_setting 采集设置**（只有一行）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TINYINT | 固定为1 |
| slots | JSON | 采集时间点，北京时间，如["00:30","12:00","20:30"]，最多3个 |
| collect_detail_images | TINYINT | 是否采详情页图片 |
| detail_image_limit | INT | 详情页取前几张，默认3 |
| enable_recognition | TINYINT | 是否开图片识别 |
| max_retry | INT | 单个任务失败自动重试次数，默认2 |
| updated_by、updated_at | | 最后修改人和时间 |

**alert_rule 提醒规则**

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT | 主键 |
| rule_type | VARCHAR(32) | price_change改价／new_promo新优惠／promo_ended优惠结束／image_change换图／sku_change规格增减 |
| watch_item_id | BIGINT | 只对某个入口生效；NULL表示对全部 |
| threshold_pct | DECIMAL(5,2) | 价格变化超过百分之几才提醒，只对改价有效 |
| threshold_fen | BIGINT | 价格变化超过多少分才提醒，和上面任一满足即提醒 |
| enabled | TINYINT | 启用 |
| updated_by、updated_at | | 最后修改人和时间 |

**crawl_batch 采集批次**

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT | 主键 |
| scheduled_at | DATETIME(3) | 计划时间 |
| trigger_type | VARCHAR(16) | schedule定时／manual手动 |
| account_id | BIGINT | 用哪个淘宝账号 |
| status | VARCHAR(16) | queued／running／done／partial／failed／need_login／cancelled |
| started_at、finished_at | DATETIME(3) | 实际开始结束时间 |
| task_total、task_ok、task_failed | INT | 任务数统计 |
| created_by | BIGINT | 手动触发人，定时为NULL |

定时批次按（scheduled_at，trigger_type）唯一，同一时间点不会重复生成。

**crawl_task 采集任务**

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT | 主键 |
| batch_id、watch_item_id | BIGINT | 哪一轮、哪个入口，两者组合唯一 |
| status | VARCHAR(16) | queued／running／done／partial／failed／need_login／cancelled |
| price_status、promo_status、image_status、recognize_status | VARCHAR(16) | 各阶段：pending／ok／partial／failed／skipped |
| attempt | INT | 第几次尝试 |
| lease_owner、lease_until | VARCHAR(64)、DATETIME(3) | 哪个工作进程领了、租约到期时间，到期没完成可被重新领取 |
| started_at、finished_at | DATETIME(3) | 实际开始结束时间 |
| error_code、error_message | VARCHAR(64)、VARCHAR(500) | 失败原因，脱敏 |

## 9．2026-11-14调整：品牌、竞品店铺层级

新增品牌、品牌负责人、关注店铺三张表，升级店铺表和商品表，`watch_item`从「一个监测入口」改为「一个品牌盯一个商品」，采集任务改挂商品。完整表设计见`docs/pm-20261114-brand-shop-structure.md`第6节，以那里为准。


## 10．2026-12-01 MySQL落地版（取代第5、8、9节，2026-12-01用户确认）

> 2026-12-04用户同意精简：DWD、DWS、ADS部分（10.4、10.5）和`dwd_image_mechanism`以`docs/warehouse-redesign-20261204.md`为准，ODS和其余DIM不变。

背景：11-13定了数据分层写进阿里云MySQL，之后采集方式换成Chrome扩展，数据一直只存服务器文件，MySQL没有落地（详见`docs/project-map.md`）。本节按现在实际采到的数据重新定表，只建有数据来源的表；第5、8节里网页账号、采集账号、提醒规则、采集任务租约这些现在没有对应功能的表不建。

### 10.1 怎么写入

- 库：阿里云RDS新建`tmall_promo_monitor`，不用`tmall_promo_monitor_test`（里面有别的程序写的`_youyang`表）。
- 服务器文件继续保留，作为原始备份；每轮上传完成后（`collector/after-upload.sh`）把这一轮写进MySQL，历史48轮一次性补导。
- ODS只追加：同一条采集记录（批次号＋watch_id）再导一次不新增、不改。
- DIM按最新一次采集更新当前值；DWD由ODS重新算出，同一条采集记录重导时先删后插，结果一样。
- 活动、代表规格、审核结果现在仍由网页存在`results/state/*.json`，每次入库时整份同步到对应的DIM表，以文件为准；12-04起网页读采集结果和变化记录已改成读MySQL，这些设置的写入仍在文件，以后再搬。
- 图片文件留在服务器`results/images/`，库里只存SHA-256和服务器路径；OSS以后再接。
- 不入库：收货地址、账号专属提示（采集时已经不保存）；首屏截图只存路径。
- 时间统一存UTC，另存北京日期和时段（0:30／12:00／20:30），方便按天按轮查。金额按分存整数。

### 10.2 ODS：原样落库

| 表 | 一行是什么 | 主键 | 字段 |
|---|---|---|---|
| ods_crawl_batch | 一轮采集 | run_id | source（chrome_extension／home／旧服务器采集为空）、agent（mac／server／windows）、started_at、ended_at、stopped、stopped_at、raw_json（整份batch.json）、loaded_at |
| ods_item_capture | 一个商品在一轮里的采集记录 | run_id＋watch_id | product_id、status（complete／partial／login_required／verification_required等）、login_state、collector、started_at、observed_at、ended_at、page_seconds、image_seconds、images_failed、screenshot_path、verify_note、record_json（整份observation.json）、components_json（首屏组件原文，有就存）、loaded_at |
| ods_shop_ranking | 一家店一天的销量榜 | rank_day＋shop_key | fetched_at、raw_json。现在还没有数据，表先建 |
| ods_image_recognition | 一张图被一个模型识别一次 | sha256＋model＋prompt_sha256 | started_at、returned_model、cost_cny、usage_json、output_json |

### 10.3 DIM：维度

| 表 | 一行是什么 | 主键 | 字段 |
|---|---|---|---|
| dim_shop | 一家店 | shop_id（平台shopId） | seller_id、shop_name、seller_type、first_seen_at、last_seen_at |
| dim_product | 一个商品 | product_id | shop_id、title（最新）、first_seen_at、last_seen_at |
| dim_sku | 一个规格 | sku_id | product_id、sku_name（最新）、prop_path、first_seen_at、last_seen_at |
| dim_image | 一份图片文件 | sha256 | server_path、byte_size、width、height、format、first_seen_at |
| dim_watch_item | 商品登记表的一行 | watch_id | product_id、source_url（完整链接，保留活动参数）、group_name、main_sku_id（来自meta.json） |
| dim_campaign | 一个监测活动 | campaign_id | name、brand、start_date、end_date、phases_json、shops_json（锁定店铺、搜索词、前几名） |
| dim_campaign_product | 活动里的一个商品 | campaign_id＋product_id | source（指定商品／店铺榜单）、source_url、excluded |

### 10.4 DWD：清洗后的明细

| 表 | 粒度 | 字段 |
|---|---|---|
| dwd_item_capture | 一次商品采集 | run_id、watch_id、product_id、shop_id、status、agent、observed_at、bj_date、slot、title、sales_text、price_label、price_fen、extra_price_label、extra_price_fen、price_qualifier、rank_name、rank_number、belt_start、belt_end、detail_image_total、dom_check_match、parser_version |
| dwd_sku_price | 一次采集×一个规格 | run_id、watch_id、sku_id、seq（页面上的规格顺序）、sku_name、price_label、price_fen、sub_price_label、sub_price_fen（价格标签照抄页面，如优惠前、平台加补后）、stock_text、buy_limit |
| dwd_promo | 一次采集×一条优惠 | run_id、watch_id、seq、source_type、group_title、promo_text（去掉末尾剩余时间）、raw_text（原文）、sku_scope、state、included_in_price（是／否／未知）、account_specific |
| dwd_coupon_row | 一次采集×优惠行的一项 | run_id、watch_id、row_label（已享受／可再享）、seq、item_text |
| dwd_image_occurrence | 一次采集×一张图 | run_id、watch_id、seq（这次采集里的先后）、role（主图／规格图／详情图／活动横幅）、position、sku_id、sha256、source_url、status、downloaded_at。规格图每个规格都从1排，所以主键用seq |
| dwd_image_set | 一次采集×角色 | 这一角色全部图片按顺序拼出的指纹；有图没下载成功就不算指纹 |
| dwd_product_prop | 一次采集×一项参数 | run_id、watch_id、seq、prop_name、prop_value |
| dwd_image_mechanism | 一张图×识别出的一条机制 | sha256、seq、source（模型／人工审核）、model、mech_type、evidence_text、amount_yuan、threshold_yuan、quantity、gifts_json、applicable_spec、review_verdict（来自reviews.json，没审为空） |

优惠沿用页面的叫法：不把「优惠前」改称原价，不把预计券后价当成交价，不把「享正装量」写成赠送正装。

### 10.5 DWS和ADS：先做视图

| 视图 | 粒度 | 用途 |
|---|---|---|
| dws_sku_price_slot | 规格×北京日期×时段 | 每个时段一条价格，没采到就是空，不往前补 |
| dws_promo_period | 商品×优惠文字 | 第一次、最后一次看到的时间，给时间线用 |
| dws_image_set_version | 商品×角色×一次采集 | 带上前一次的指纹，变了就是换图 |
| dws_capture_pair | 一次成功采集 | 同一商品前一次、前两次成功采集，变化提醒用 |
| ads_price_detail | 一个规格一次采集 | 每日价格明细（Excel）：店、商品、规格、价格、优惠、规格图 |
| ads_change_alert | 一次变化 | 改价、新优惠、优惠结束、换图、规格新增、规格下架（连续两次没出现），带前后值和两次采集时间；两次的优惠识别规则版本不同时不比优惠增减；某一轮这个规格整个没有价格算没采到，不算改价 |
| ads_product_timeline | 商品×日期×时段 | 单品时间线：各规格价格和当时的优惠 |

### 10.6 历史数据的差异

48轮、229条商品记录里，parser_version有3、2和空三种；早期服务器采集的记录没有collector字段，`shop`、`page_coupon_rows`、`props`在早期记录里没有。缺的字段入库为空，不补、不猜。

建表语句在`collector/warehouse.sql`，入库程序`collector/warehouse.py`，测试`tests/test_warehouse.py`。
