# 竞品活动监测：数仓分层精简方案（2026-12-04）

> 本文回答两件事：一套干净的数仓分层应该怎么分；本项目12-01版MySQL分层（`docs/data-model-draft-20261113.md`第10节、`collector/warehouse.sql`）怎么精简。
> 12-04初稿写完后，对照`warehouse.sql`、`warehouse.py`、`recap.py`、`web.py`逐条核对过一遍，本版按核对结论改写：去掉站不住的理由，修正会出错的设计，补上漏掉的根本问题。
> **状态**：12-04用户同意按本版改云数据库。ODS四张表不动，派生表和视图删掉重建，从ODS全量重算。网页和Excel已在12-04改读MySQL（第7节第3步）。

---

## 1. 12-01版的问题

12-01版一共26张表和视图（ODS4、DIM7、DWD8、DWS4、ADS3）。项目要做的事只有一件：盯竞品热卖款在活动前后的价格、优惠、主图变化，活动结束后复盘并导出。按这个目的逐层看，问题如下。

### 1.1 根本问题：同一套比较规则有三份实现，已经对不上

和上一次采集比，判断改价、优惠增减、换图、规格增减，这套规则现在写在三个地方：

| 位置 | 给谁用 | 比什么 | 规格不见了怎么处理 |
|---|---|---|---|
| `collector/web.py`的`changes_between` | 网页变化记录、Excel第二页 | 价格、优惠、轮播图、参数、横幅结束时间 | 一次没看到就报 |
| `collector/warehouse.sql`的`ads_change_alert` | MySQL（目前没人读） | 价格、优惠、各角色的图，不比参数和横幅 | 连续两次没看到才报下架（决定D14） |
| `collector/recap.py`里的`evs` | 首页复盘、复盘Excel | 代表规格的价格、优惠、第一张主图 | 不处理 |

优惠比较也不一样：网页和SQL按去掉剩余时间后的全部优惠比，复盘按页面展示口径比（横幅标题已经包含在别的优惠里就不单算）。

DWS那两张工具视图、`ads_change_alert`的6段`UNION ALL`，都是为了在SQL里再写一遍这套规则。初稿还打算在SQL里新写一份`ads_campaign_recap`，再和`recap.py`对账，这样就成了第四份实现。

### 1.2 放错层、内容重复的表

- `dwd_coupon_row`：采集时`collector/collect_once.py`的`build_observation`已经把已享受、可再享两行逐条并进`promos`，并且标了`state`，这张表的内容和`dwd_promo`完全重复。
- `dwd_image_set`：每次采集每个角色一行图片指纹，它是从`dwd_image_occurrence`算出来的，粒度和`dwd_item_capture`一样，做成采集表上的几列就够了。
- `dwd_product_prop`：参数只在相邻两轮之间比较时用，没有跨商品查询的需求，存成JSON列即可。
- `dwd_image_mechanism`：粒度是一张图的一条机制，跟采集轮次没关系，由`sync_state`整表重写，应该放在维度层。

### 1.3 没人用或只为省一段SQL的视图

- `dws_promo_period`：只有`docs/warehouse-grain-check.sql`在查它。
- `dws_capture_pair`、`dws_image_set_version`：没有聚合，只是给`ads_change_alert`准备上一轮的编号。
- `ads_price_detail`和`ads_product_timeline`内容高度重叠。

### 1.4 初稿里站不住的理由（本版已去掉）

- **用「下游零引用」当删表理由**：网页和Excel目前一张MySQL表都不读，所有DWS和ADS都没人引用，这条区分不出该删哪张。该删的理由见1.2和1.3。
- **性能**：12-01共48轮、229条采集记录；一个活动按40个商品、每天3轮、30天估算，也只有三千多条采集、几万行规格价格。窗口视图在这个量下几毫秒就算完，相关子查询走的是`(run_id, watch_id)`主键索引。变化事件改成实体表，理由是飞书推送只需要算新进来的一轮、规则只写一份，跟性能无关。
- **事实表没冗余日期时段**：按主键关联是一行对一行，成本很低。本版只在最常用的`dwd_sku_price`上冗余日期、时段和采集时间，图个查询方便。

---

## 2. 一个好的分层该怎么分

### 2.1 五层各管什么

| 分层 | 打个比方 | 一句话定位 | 放什么、怎么做 | 不要做什么 |
|---|---|---|---|---|
| **ODS**<br>原始数据层 | 原材料冷库 | 原样留底，只进不改 | 采集端来什么样就存什么样（JSON），只追加，用来兜底重算和追查 | 不在ODS清洗、不覆盖历史 |
| **DIM**<br>维度层 | 食材档案 | 回答按什么分组看 | 稳定的实体属性：店铺、商品、规格、活动、图片和图片上识别出的机制 | 不把随时间发生的事件放进DIM |
| **DWD**<br>明细事实层 | 洗好切好的食材 | 一件事一行 | 按业务过程建表；统一时间和金额，去掉倒计时，标出空价；业务口径在这里一次定型 | 不按JSON字段硬拆碎表；不把维度属性放进来 |
| **DWS**<br>汇总层 | 高汤、半成品 | 按实体乘周期预先汇总 | 只放被两个以上下游共用的汇总指标 | 不把一段SQL的中间步骤包装成DWS；没人复用就不建 |
| **ADS**<br>应用层 | 端上桌的菜 | 一个页面或一份导出对应一张 | 前端、Excel直接`SELECT`，不再加工 | ADS之间不互相套用 |

### 2.2 判断分层好坏的四条规则

1. **形状像沙漏**：ODS可以杂，DWD要规整，DWS最少，ADS按使用场景展开。DWS比ADS还多，多半是拆过头了。
2. **业务口径只实现一次**：像红包去倒计时、整格空价不算改价、不同`parser_version`不比优惠、规格连续两次没出现才算下架，这些规则只写在一个地方。本项目的规则已经用Python写好并有测试，所以就收在Python里：入库时调用同一份函数，算好写进表；SQL只负责存和查，不再重写一遍。
3. **粒度一句话说得清**：每张表的主键就是粒度。很少跨行聚合的辅助信息（参数、整组图片指纹）作为列或JSON列挂在主表上，不拆碎表。
4. **按体量裁剪**：几十万行以内的小项目，不必每条线都凑齐五层。只有多个报表反复算同一套按天、按活动的指标时，才抽成DWS。

---

## 3. 精简后的结构（26张变19张，加工层15张变7张）

- ODS四张不动，随时可以从它全量重算。
- DIM保留登记表`dim_watch_item`（见4.2），识图机制从DWD移进来。
- DWD只留四张业务明细，加一张变化事件表。变化事件由入库脚本用Python算，算一次，网页、Excel、复盘、飞书推送都读它。
- DWS这次不建。复盘按活动、按代表规格、按天的汇总只有`recap.py`一个使用方，网页单品走势图按每次采集画点，也用不上按天汇总。等以后有第二个使用方再抽。
- ADS两张视图，对应价格明细Excel和变化提醒。复盘继续由`recap.py`计算，网页切MySQL后改成从DWD取数据。

```mermaid
flowchart LR
  subgraph ODS["ODS 原样落库（4张）"]
    O1["ods_crawl_batch"]
    O2["ods_item_capture"]
    O3["ods_shop_ranking"]
    O4["ods_image_recognition"]
  end

  subgraph DIM["DIM 维度（8张）"]
    M1["dim_shop"]
    M2["dim_product"]
    M3["dim_sku"]
    M4["dim_image"]
    M5["dim_image_mechanism"]
    M6["dim_watch_item"]
    M7["dim_campaign"]
    M8["dim_campaign_product"]
  end

  subgraph DWD["DWD 明细（5张）"]
    D1["dwd_item_capture（含图片指纹、参数、优惠JSON）"]
    D2["dwd_sku_price（含日期时段、是否有价）"]
    D3["dwd_promo"]
    D4["dwd_image_occurrence"]
    D5["dwd_change_event（Python算）"]
  end

  subgraph ADS["ADS（2个视图）"]
    A1["ads_price_detail"]
    A2["ads_change_alert"]
  end

  R["recap.py 活动复盘（网页首页、复盘Excel）"]

  O1 --> D1
  O2 --> D1 & D2 & D3 & D4 & M1 & M2 & M3 & M4
  O4 --> M5
  D1 & D2 --> D5
  D1 & D2 & M1 --> A1
  D5 & M2 & M3 --> A2
  D1 & D2 & D5 & M6 & M7 & M8 & M5 --> R
```

---

## 4. 逐层表设计

> 约定：时间统一存UTC，另存北京日期`bj_date`和时段`slot`（`00:30`、`12:00`、`20:30`、`手动`）；金额按分存整数；价格标签照抄页面（不把「优惠前」改称原价，不把预计券后价当成交价，不把「享正装量」写成赠送正装）。

### 4.1 ODS（4张，只追加，不改）

| 表名 | 粒度 | 说明 |
|---|---|---|
| `ods_crawl_batch` | `run_id` | 一轮采集，整份`batch.json` |
| `ods_item_capture` | `run_id, watch_id` | 一个商品在一轮里的采集记录，整份`observation.json`加`components.json` |
| `ods_shop_ranking` | `rank_day, key_hash` | 一家店一天的销量榜 |
| `ods_image_recognition` | `sha256, model, prompt_sha256` | 一张图被一个模型识别一次 |

### 4.2 DIM（8张，存当前值）

| 表名 | 粒度 | 相对12-01版 |
|---|---|---|
| `dim_shop` | `shop_id` | 不变 |
| `dim_product` | `product_id` | 不变 |
| `dim_sku` | `sku_id` | 不变 |
| `dim_image` | `sha256` | 不变 |
| `dim_image_mechanism` | `sha256, seq` | 由`dwd_image_mechanism`改名而来，字段不变。审核过的用审核结果，没审的用模型结果 |
| `dim_watch_item` | `watch_id` | 不变，**不并进`dim_product`**，原因见下 |
| `dim_campaign` | `campaign_id` | 不变 |
| `dim_campaign_product` | `campaign_id, product_id` | 不变 |

**为什么不合并`dim_watch_item`和`dim_product`**：

- 两张表的刷新方式相反。`dim_product`在每次采集时按新值更新，商品移出登记表以后仍然保留，第一次和最后一次出现的时间也留着；`dim_watch_item`每次入库都先整表删掉，再按`watchlist.csv`重写。合成一张表，整表重写会删掉已移出登记表的商品和它的出现时间；只更新不删除，登记表里删掉的行又会一直留着。
- `watch_id`代表观察环境，也就是带活动参数的那条链接。项目规定以商品、规格、观察环境和采集时间定位记录，活动入口参数可能影响价格，DWD主键也是`(run_id, watch_id)`。两表合并等于提前排除同一商品挂多条链接的可能，只为省一次关联，不划算。

### 4.3 DWD（5张，按`run_id + watch_id`先删后插；变化事件按`watch_id`整段重算）

| 表名 | 粒度 | 字段 | 相对12-01版 |
|---|---|---|---|
| `dwd_item_capture` | `run_id, watch_id` | 原有字段，加：`cover_sha256`、`gallery_fingerprint`、`sku_image_fingerprint`、`detail_fingerprint`、`banner_fingerprint`、`props_json`、`promos_json` | 指纹四个角色都保留，规格图和活动横幅换图照常能报，省掉`dwd_image_set`；参数存`props_json`，省掉`dwd_product_prop`；`promos_json`存页面展示口径的优惠（见第5节），明细视图不再用子查询拼 |
| `dwd_sku_price` | `run_id, watch_id, sku_id` | 原有字段，加：`seq`（页面上的规格顺序）、`observed_at`、`bj_date`、`slot`、`has_price` | `has_price`表示优惠前和主显示价至少有一个不为空，空价不算改价的规则收在这里 |
| `dwd_promo` | `run_id, watch_id, seq` | 不变 | 唯一的优惠明细表，`dwd_coupon_row`并入 |
| `dwd_image_occurrence` | `run_id, watch_id, seq` | 不变 | 每次快照保留具体原图版本，导出用当时的图 |
| `dwd_change_event` | `run_id, watch_id, change_type, subject` | `product_id, observed_at, bj_date, slot, prev_run_id, prev_observed_at, before_value, after_value, diff_fen, display_changed` | **新增**，取代`ads_change_alert`里的比较逻辑。同一个`watch_id`的相邻两次成功采集比一次（同一条链接、同一个账号才放一起比） |

几个字段的取法：

- `cover_sha256`：轮播图里位置最靠前那张的哈希。这张没下载成功就为空，不判断首图换没换。
- 四个指纹：这一角色全部图片按顺序拼接后取SHA-256。只要有一张没下载成功，指纹就为空，不误报换图。
- `props_json`：页面这次没下发参数信息时为空，比较时跟最近一次拿到参数的采集比。
- `diff_fen`：改价时主显示价（`sub_price`）前后都有并且金额变了，用它的差；否则在优惠前价格两边都有时用优惠前的差。
- `display_changed`：改价时，主显示价前后都有值，并且金额或标签变了，记为1。复盘只统计代表规格上这一类改价，和现在`recap.py`的口径一致。

### 4.4 DWS：这次不建

12-01版的四个DWS视图全部删除。`dws_sku_price_slot`的每时段取最后一次，`ads_price_detail`带上时段列后可以直接筛；其他三个见第1节。

### 4.5 ADS（2个视图）

| 视图 | 粒度 | 用途 |
|---|---|---|
| `ads_price_detail` | `run_id, watch_id, sku_id` | 价格明细Excel和单品时间线：店、商品、规格、价格、优惠（取`promos_json`）、规格图、截图。取代原`ads_price_detail`和`ads_product_timeline` |
| `ads_change_alert` | `run_id, watch_id, change_type, subject` | 变化提醒：`dwd_change_event`带上店铺名、商品标题、规格名 |

活动复盘不进ADS。复盘结果取决于活动设置、代表规格和审核结果，这些在网页上一改，存起来的结果就过时了；`recap.py`现算只要不到一秒。网页切MySQL时，把`build_state`改成从DWD和`dwd_change_event`取数据，复盘里的变化统计改读`dwd_change_event`，`recap.py`里的`evs`和`web.py`的`changes_between`随之删除。

---

## 5. 变化事件的统一规则

只在`collector/warehouse.py`里实现一份。只比同一个`watch_id`的相邻两次成功采集（状态`complete`或`partial`）。

| 类型`change_type` | `subject` | 什么时候记 |
|---|---|---|
| 改价 | 规格`sku_id` | 两次都有价（`has_price`），优惠前或主显示价的金额、标签有任一变化 |
| 新优惠 | 优惠文字 | 两次`parser_version`相同，这次有、上次没有 |
| 优惠结束 | 优惠文字 | 两次`parser_version`相同，上次有、这次没有 |
| 换主图 | `cover` | 和上一次有首图的成功采集比，首图哈希变了 |
| 换图 | 角色（`gallery`、`sku`、`detail`、`banner`） | 和最近一次拿到这一角色指纹的成功采集比，指纹变了 |
| 参数变化 | 参数名 | 和最近一次拿到参数信息的成功采集比，这一项的值不同（包括新增、消失） |
| 横幅结束时间 | `belt_end` | 活动横幅的结束时间变了（包括出现、消失） |
| 规格新增 | 规格`sku_id` | 这次有、上次没有 |
| 规格下架 | 规格`sku_id` | 前两次有，上次和这次都没有（决定D14） |

优惠比较用页面展示口径：去掉红包剩余时间后去重，横幅标题已经包含在别的优惠文字里就不单算（复用`collector/web.py`的`offers_of`）。

重算方式：每次入库，把这一轮涉及的`watch_id`的变化事件整段删掉，从它的全部采集记录重新算。数据量小，这样最简单，历史重导、补采插队都不会算错。

---

## 6. 新旧对照

| 层 | 12-01版 | 本版 | 原因 |
|---|---|---|---|
| ODS | 4张 | 全部保留 | 原始留底，重算的基础 |
| DIM | `dim_shop`、`dim_product`、`dim_sku`、`dim_image`、`dim_watch_item`、`dim_campaign`、`dim_campaign_product` | 全部保留 | `dim_watch_item`不合并，见4.2 |
| DWD | `dwd_image_mechanism` | 改名`dim_image_mechanism` | 不随采集轮次变化 |
| DWD | `dwd_item_capture` | 保留，加宽 | 加图片指纹、参数、优惠JSON |
| DWD | `dwd_sku_price` | 保留，加宽 | 加日期时段、`has_price` |
| DWD | `dwd_promo`、`dwd_image_occurrence` | 保留 | |
| DWD | `dwd_coupon_row` | 删除 | 采集时已并进`promos` |
| DWD | `dwd_image_set` | 删除 | 指纹改成`dwd_item_capture`的列 |
| DWD | `dwd_product_prop` | 删除 | 改成`props_json` |
| DWD | 无 | 新增`dwd_change_event` | 比较规则只留一份 |
| DWS | `dws_sku_price_slot`、`dws_promo_period`、`dws_image_set_version`、`dws_capture_pair` | 全部删除 | 没有第二个使用方，或只是SQL中间步骤 |
| ADS | `ads_price_detail` | 保留，优惠改取`promos_json` | |
| ADS | `ads_product_timeline` | 删除 | 并进`ads_price_detail` |
| ADS | `ads_change_alert` | 保留名字，改成读`dwd_change_event`的视图 | |

---

## 7. 上线步骤

1. ~~确认方案~~：12-04用户同意，同步改`docs/data-model-draft-20261113.md`第10节、`docs/warehouse-grain-check.sql`、`docs/project-map.md`。
2. 云数据库：删掉12-01版的派生表和视图（ODS不动），按新`warehouse.sql`建表，从ODS全量重算，逐轮对账、粒度核对。回退办法：用12-01版的`warehouse.sql`和`warehouse.py`重新建表、重算即可，原始数据都在ODS和服务器文件里。
3. ~~网页和Excel改读MySQL~~：12-04做完。`build_state`改从DWD取，变化记录和复盘的变化统计改读`dwd_change_event`，删掉`web.py`的`changes_between`和`recap.py`的`evs`。切之前拿网页现在的结果和库里算的逐商品对过一遍，结果记在WORKLOG。为了保持页面上的规格顺序，`dwd_sku_price`加了`seq`列。

## 8. 显示口径（12-04用户确认，三项都按下面做）

1. 规格消失：网页现在一次没看到就报「这次没看到的规格」，统一后按D14连续两次没看到才报下架。
2. 复盘的「主图更换次数」继续按第一张主图算（换主图）；整组轮播图变化另记为换图，不计入这个次数。
3. 优惠增减统一用页面展示口径，横幅标题已经包含在别的优惠里时不单独报。12-01版的`ads_change_alert`没有做这一步，所以统一后会少报一些。
