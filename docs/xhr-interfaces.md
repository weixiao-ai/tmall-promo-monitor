# 竞品监测用到的接口和数据位置（2026-12-01整理，教学用）

整条链路分两段：

1. **淘宝那一段**：扩展装在正常打开的Chrome里，打开商品页和店铺页，页面自己会去请求数据。扩展只在旁边截一份返回内容，不自己去调淘宝接口。
2. **自家服务器那一段**：扩展把截到的数据签名后上传到服务器，网页再从服务器读出来做复盘。

```
淘宝商品页 / 店铺页
  ├─ 随文档下发的 __ICE_APP_CONTEXT__   （规格、价格、优惠、参数信息、主图）
  ├─ XHR：mtop.taobao.detail.getdesc     （详情图链接）
  └─ JSONP：/i/asynSearch.htm            （店铺销量榜）
        │  hook.js 只读截取
        ▼
Chrome扩展 background.js  ──签名上传──▶  服务器 /api/ingest/*  ──▶  results/ 目录
                                                                   │
                                          网页 /api/state 等  ◀────┘
```

## 一、淘宝页面上的数据来源

### 1. 商品页首屏数据（随文档下发，严格说不是XHR）

- **在哪里**：打开`https://detail.tmall.com/item.htm?id=<商品ID>`，页面HTML里带着一段脚本数据，在控制台输入`window.__ICE_APP_CONTEXT__.loaderData.home.data.res`就能看到。
- **怎么拿**：扩展用`chrome.scripting.executeScript`在页面环境里读这个变量（`extension/background.js`第133行）。
- **结构**：和淘宝`pcdetail.data.adjust`接口返回的`data`一样，包含全部规格的价格，所以不用逐个点规格。

用到的字段（解析代码在`collector/collect_once.py`的`parse`和`base_props`）：

| 字段路径（都在`res`下） | 取什么 | 存成 |
|---|---|---|
| `item.itemId` | 商品ID，入库时核对是不是这个商品 | `item.item_id` |
| `componentsVO.titleVO.title.title`、`titleVO.salesDesc` | 标题、销量文字 | `item.title`、`item.sales_text` |
| `seller.shopId`、`sellerId`、`shopName`、`sellerType` | 店铺信息 | `shop` |
| `skuBase.props[].values[]` | 规格名和规格图（`pid:vid`对应名称） | `skus[].name`、规格图 |
| `skuBase.skus[]` | 每个规格的`skuId`和`propPath` | `skus[]` |
| `skuCore.sku2info.<skuId>` | `price`（优惠前）、`subPrice`（如平台加补后）、`quantityText`库存、`limit` | `skus[].price`、`sub_price`、`stock_text` |
| `componentsVO.priceVO.price`、`extraPrice` | 首屏大字价格和价格标签 | `page_price` |
| `componentsVO.priceVO.mainBelt.rightBelt` | 活动横幅的开始、结束时间 | `campaign_belt` |
| `componentsVO.extensionInfoVO.infos[]`，`type`为`DAILY_COUPON`、`BIG_MARK_DOWN_COUPON`、`CAN_BE_ENJOYED_AGAIN`等 | 优惠分组和每条优惠文字 | `promos` |
| `componentsVO.extensionInfoVO.infos[]`，`type`为`BASE_PROPS` | 详情页「参数信息」：功效、核心功效、备案号、原料成分、净含量、适合肤质…… | `props` |
| `componentsVO.promotionBannerVO.promotionBannerVOList[]` | 优惠横幅标题（如首单礼金） | `promos` |
| `componentsVO.rankEndorsePcDetailVO` | 榜单名次（如某某榜第几名） | `rank` |
| `componentsVO.itemEndorseVO.endorseList` | 商品背书标签 | `endorse` |
| `componentsVO.headImageVO.images` | 轮播图链接 | `images`（role为gallery） |

每次还把整个`componentsVO`原样存一份`components.json`，以后要新字段可以回头从历史数据里拆，参数信息就是这样补录的。

**不保存的字段**：`deliveryVO`、`getaddresslist`（含收货地址），`plusViewVO.headAtmosphereBeltVO`（账号专属提示）。课上演示时这几块也不要展开。

### 2. 详情图：`mtop.taobao.detail.getdesc`（XHR或fetch）

- **谁发的**：商品页往下加载详情时，页面自己请求`https://h5api.m.tmall.com/h5/mtop.taobao.detail.getdesc/1.0/?...`（开发者工具Network里搜`getdesc`就能看到）。
- **怎么截**：`extension/hook.js`改写了页面的`XMLHttpRequest.open/send`和`fetch`，地址里含`mtop.taobao.detail.getdesc`的，等返回后把文字存到`window.__tpmDesc`，后台再读走。原请求照常完成，不改内容。
- **取什么**：返回文字里所有`img.alicdn.com`的图片链接，按顺序取前3张（`collect_once.py`第111行）。
- **存成**：`images`（role为detail），`detail_source`记为`getdesc`。

### 3. 店铺销量榜：`/i/asynSearch.htm`（JSONP，有时是XHR）

- **怎么触发**：扩展打开店铺搜索页`https://<店铺域名>/search.htm?orderType=hotsell_desc`；填了店内搜索词时打开`/view_shop.htm?search=y&orderType=hotsell_desc&keyword=<GBK编码>`（拼地址在`extension/shop-top-items.js`的`salesUrl`）。
- **页面自己发的请求**：`https://<店铺域名>/i/asynSearch.htm?...&orderType=hotsell_desc&callback=jsonp123...`，返回形如`jsonp123("<HTML片段>")`。`mid`、`wid`、`path`、`callback`都是页面生成的，扩展不自己拼这个请求。
- **怎么截**：页面多数时候用`<script src>`取这个列表，`hook.js`监听插进页面的脚本标签，在页面的回调函数被调用时顺手读参数；如果页面改用XHR或fetch，同一套改写也能接住。
- **取什么**：在独立模板里解析HTML片段，`.J_TItems dl.item`的顺序就是销量名次，`a.item-name`的链接里取商品ID和完整链接，`dt img`取图，片段里的`shop_id`、`seller_id`用来核对是不是这家店。
- **注意**：搜索词要按GBK编码提交，浏览器没有GBK编码器，`encodeKeyword`用自带的GBK解码反建了一张表。

### 4. 图片文件：`img.alicdn.com`

图片不经过浏览器，服务器收到链接后自己下载原图（`collector/run.py`的`archive_image`），按文件内容的SHA-256去重保存。这是图片文件下载，不是淘宝的数据接口。

### 5. 例外：读页面上显示的内容

规定是数据只取网络返回和随文档下发的原始数据，以下几处例外：

- 登录判断：是否跳到`login.`、`passport.`域名，页面上有没有看得见的验证框。
- 首屏截图：`chrome.tabs.captureVisibleTab`。
- 价格下面「已享受」「可再享」两行：目前还是读页面元素（`[class*="enjoyedLabel"]`）。对应的网络字段已经找到（上面`extensionInfoVO.infos`那几类），读法写在`extension/coupon-rows.js`，等攒够样本逐个核对后再换掉。

## 二、自家服务器的接口

服务器上的后台是`collector/web.py`，nginx把`/monitor/api/`转给它，所以下面的路径在浏览器里前面要加`/monitor`。

### 扩展上传用（都要签名）

签名规则（`collector/ingest.py`的`sign`）：请求头带`X-Ts`（秒级时间戳）和`X-Sig`，`X-Sig`是用密钥对`时间戳\n方法\n路径\n请求体的SHA-256`算的HMAC-SHA256。时间差超过5分钟、签名不对、同一个签名用第二次，都会被拒。密钥只在服务器和本机`extension/config.local.js`里。

| 方法和路径 | 什么时候调 | 内容 |
|---|---|---|
| `GET /api/ingest/shops` | 每天第一轮开头 | 今天要读榜的店铺：销量页地址、取前几名 |
| `POST /api/ingest/ranking` | 每读完一家店 | 这家店的榜单（名次、商品ID、链接、图片）；进榜商品自动加进活动 |
| `GET /api/ingest/watchlist` | 读完榜单后 | 这一轮要采的商品清单（按监测活动排期） |
| `POST /api/ingest/item` | 每采完一个商品 | 首屏数据`res`、详情文字、优惠两行、截图；服务器校验后入库并下载图片 |
| `POST /api/ingest/finish` | 一轮结束 | 本轮每个商品的结果、是否中途停止、哪台电脑采的；随后发飞书、识别主图 |

### 网页用

| 方法和路径 | 用途 |
|---|---|
| `GET /api/state` | 网页全部数据：商品、规格价格历史、参数信息、变化记录、采集批次、活动和复盘 |
| `GET /api/img/<sha256>` | 按内容哈希取归档图片 |
| `GET /api/shot/<批次>/<商品编号>` | 某一次采集的首屏截图 |
| `GET /api/export.xlsx` | 导出带图Excel |
| `GET /api/recap.xlsx?c=<活动>&g=<竞品组>` | 导出活动复盘Excel |
| `POST /api/campaigns` | 保存监测活动 |
| `POST /api/products` | 粘贴链接登记新商品 |
| `POST /api/products/<商品编号>/meta` | 改竞品组和代表规格 |
| `POST /api/products/<商品编号>/toggle` | 暂停或恢复 |
| `POST /api/reviews/<sha256>` | 保存主图识别结果的人工审核 |

## 三、数据存在哪

服务器代码目录是`/opt/tmall-promo-monitor/feasibility`，下面的路径都相对这里。

| 内容 | 位置 |
|---|---|
| 每一轮采集 | `results/full/<批次，如20261201T024406Z>/` |
| 一轮的汇总 | `results/full/<批次>/batch.json` |
| 某个商品这一次的观察 | `results/full/<批次>/<w001>/observation.json`，解析后的规格价格、优惠、参数信息、图片清单都在`observation`里 |
| 首屏组件原文 | `results/full/<批次>/<w001>/components.json`（11-20起） |
| 首屏截图 | `results/full/<批次>/<w001>/first-screen.jpg` |
| 图片原图 | `results/images/<哈希前两位>/<sha256>.<扩展名>` |
| 主图识别结果 | `results/vision/<sha256>.json` |
| 店铺销量榜 | `results/rankings/<日期>/`（第一次读榜后才会有这个目录，目前活动没锁店铺，还没有） |
| 监测活动 | `results/state/campaigns.json` |
| 竞品组、代表规格 | `results/state/meta.json` |
| 人工审核 | `results/state/reviews.json` |
| 商品登记表 | `data/feasibility/watchlist.csv` |

## 四、课上演示建议

1. 打开一个天猫商品页，按F12，在Console里输入`window.__ICE_APP_CONTEXT__.loaderData.home.data.res.componentsVO`，展开`extensionInfoVO.infos`，找到`BASE_PROPS`就是参数信息，`DAILY_COUPON`就是已享受的优惠。
2. 切到Network，过滤`getdesc`，往下滚页面，看详情接口什么时候发出来，Response里能搜到`img.alicdn.com`。
3. 打开店铺首页，点「销量」排序，Network过滤`asynSearch`，Response是`jsonp数字("HTML")`。
4. 对照服务器上同一个商品的`observation.json`，讲原始字段怎么变成网页上的价格和参数。

演示时注意：首屏截图里有淘宝昵称和收货城市，Console展开`res`时不要点开`deliveryVO`。
