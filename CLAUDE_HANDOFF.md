# Claude接手说明：淘宝／天猫竞品价格、图片与促销监测

更新时间：2026年11月13日，展示时区Asia/Seoul。本文是当前项目的交接资料，不代表新增执行授权。后续按用户请求及本地AGENTS.md工作。

项目目录：`/Users/yuxian/work_place/tmall-promo-monitor`。

**1．用户要做什么**

监测竞品店铺在大促期间的主图、SKU价格和促销活动变化，了解参加了什么活动、补贴前后多少钱、满减／优惠券／赠品／加量等具体机制。

用户已明确：

- 先通过商品链接跑通，必须采集同一商品的全部SKU；以后支持批量链接，以及输入官方店铺名查找热卖品。
- 数据存到其已有MySQL服务，保留历史观察，不覆盖旧价格。
- 图片必须保存实际文件，不能只保存可能被替换或失效的源链接。
- 下载Excel时再将归档图片插入表格。
- 后续部署到服务器给朋友使用，需要自动采集与独立视觉识别能力。
- 已授权操作其浏览器做本项目采集，并在其数据库建立隔离测试库。没有要求购买、下单、领取优惠券、公开数据或发送消息。

**2．接手先读这些文件**

1. [AGENTS.md](AGENTS.md)：本项目规则；`CLAUDE.md`仅含`@AGENTS.md`。
2. 本文：实测接口、取图方法、当前实现和交接边界。
3. [BATCH_COLLECTION_PLAN.md](BATCH_COLLECTION_PLAN.md)：后续功能、部署方案、失败处理和验收标准。
4. [README.md](README.md)、[GLOSSARY.md](GLOSSARY.md)：运行入口、数据口径。
5. 按需读取`store.py`、`archive.py`、`schema.sql`、`mysql_test.py`、`mysql_schema.sql`及测试。历史操作见[WORKLOG.md](WORKLOG.md)。

用户最初提供的外部项目是[ShoppingPlatImgCatcher](https://github.com/Verlintas/ShoppingPlatImgCatcher.git)。此前查看过其README和代码，作为图片下载工具参考；当前目录是独立监测原型，不是该仓库的已改造分支。该项目原有的按图片URL去重方式不能满足本项目的图片历史版本需求。外部项目最新版本需接手者按需要另行核实。

**3．目前真正完成了什么**

| 项目 | 当前状态 |
|---|---|
| 商品页面采集 | 使用用户授权Chrome读取一件OLAY商品的4个SKU，保存示例观察；不是自动采集程序 |
| DOM转JSON | 验证过一次读取可见页面字段及图片URL，数据已保存；浏览器提取脚本未封装为项目入口 |
| 商品原始接口 | 在DevTools核实一份实际成功JSONP响应含4个SKU价格；人工摘录允许保存的字段 |
| 本地数据层 | SQLite建表、校验、事务入库、重复导入防重、历史快照已实现 |
| 图片归档 | 下载文件、SHA-256去重、关联每轮图片版本、失败记录与重试、归档校验已实现 |
| 远端MySQL | 独立测试库已建立，样例导入、回读和重复导入验证成功 |
| 图片文字 | 本次由Codex视觉查看截图／图片，部分原文已入样例；没有运行自动OCR或视觉API |
| 自动网络监听／独立HTTP调用 | 均未实现；不能将本次人工接口验证称为批量采集器 |
| 店铺热卖发现、定时任务、前端、权限、变化分析、带图Excel | 均未实现 |
| 云端图片存储、服务器部署 | 未实现；实际图片字节仍在本机 |

当前样本：1家店铺、1件商品、4个SKU、9条观察快照、10条优惠记录、9个图片URL、9个图片内容文件、15个快照图片关联。

9条快照分为：最初4条页面观察、1条DOM观察、最近4条接口价格观察。最近4条为`partial`，没有采集新图片或完整活动信息，不能当作完整监测结果。

**4．测试商品与链接**

- 店铺：olay官方旗舰店，店铺ID`68491548`。
- 商品ID：`13106528311`。
- 商品标题：`【双11】OLAY玉兰油大红瓶水乳霜4步护肤品套装抗皱抗老保湿滋润`。
- 店铺入口：`https://shop68491548.taobao.com/category.htm?topIds=13106528311`。
- 用户完整活动链接保存在`data/pilot-observations.json`的各条`source_url`；最近接口实际触发页面在`data/api-price-observations.json`的`raw_evidence.trigger_source_url`。从文件读取，不另拼一个仅含商品ID的链接替代。

保留入口参数有实际依据：同一SKU用简化链接时曾看到639元／预计券后579元，恢复完整入口后看到562.32元／预计券后502.32元。尚未隔离具体哪个参数起作用，不能把这个差异直接当商家调价。

**5．实际用过的商品数据接口**

接口名：`mtop.taobao.pcdetail.data.adjust`，版本`1.0`。

观测到的端点：

```text
https://h5api.m.tmall.com/h5/mtop.taobao.pcdetail.data.adjust/1.0/
```

响应格式为JSONP，形如回调函数包裹JSON；本次回调名为`mtopjsonppcdetailskupanel15`，不能硬编码回调名。返回`ret = ["SUCCESS::调用成功"]`。解析时移除合法JSONP包装后使用JSON解析器，不能执行响应脚本。

本次请求时间：`2026-11-13T08:59:23.412Z`，即17:59:23.412（Asia/Seoul）。摘录入库时间：`2026-11-13T09:04:30.371Z`。当前样例的`observed_at`使用摘录时间，原请求时间另存在`raw_evidence.request_at`；后续采集器应明确采集时间、响应时间和入库时间的定义。

| 路径 | 观察到的作用 | 边界 |
|---|---|---|
| `data.skuCore.sku2info` | 全SKU价格映射 | 本次含4个实际SKU及汇总键`0`；不能把`0`当规格 |
| `data.skuCore.sku2info.<skuId>.price.priceMoney` | 优惠前价，字符串形式的整数分 | 保留标签，不改叫历史原价 |
| `data.skuCore.sku2info.<skuId>.price.priceText` | 展示金额文本 | 例如`851` |
| `data.skuCore.sku2info.<skuId>.subPrice.priceMoney` | 补贴后价，字符串形式的整数分 | 例如`68888` |
| `data.skuCore.sku2info.<skuId>.subPrice.priceTitle` | 价格名称 | 本次为补贴后 |
| `data.componentsVO.extensionInfoVO.infos` | 优惠等扩展组件 | 本次核对到当前所选SKU的巅峰加补102.12元、满480减60；不能套用全部SKU |
| `data.componentsVO.headImageVO.images` | 可见图片列表入口 | 只确认存在，尚未完整取出或验证与各SKU的对应关系 |
| `data.componentsVO.priceVO` | 当前页面价格组件 | 观察到`price`、`extraPrice`、`mainBelt`，未完成通用映射 |

一次响应核对到以下价格：

| SKU ID | 规格 | 优惠前／元 | 补贴后／元 |
|---|---|---:|---:|
| 5947899423610 | 三步紧致：水乳＋精华 | 639 | 502.32 |
| 5855455561209 | 三步滋润：水乳＋面霜 | 649 | 511.12 |
| 5965926491502 | 四步全套：水乳＋面霜＋眼霜 | 851 | 688.88 |
| 6119985088923 | 四步高能：水乳＋面霜＋精华 | 851 | 688.88 |

当时选中四步全套，页面与接口均显示688.88元。名称来自此前已经核实的SKU ID映射，而非声称本次价格响应同时返回了全部名称。

如何找到接口：使用Codex的`cua_repl`控制Chrome，在商品页打开DevTools → Network，切换规格后检查请求。本次只看Fetch/XHR时没有找到，改为All后定位到上述JSONP请求。打开Preview，依次展开`data → skuCore → sku2info`检查所有SKU，另检查当前优惠组件。没有通过终端导出Cookie或编写签名重放。

本次尝试复制响应到工具剪贴板未取得完整内容，最终通过DevTools可见的Response／Preview核对摘录。项目内保存的是字段摘录，不是完整原始网络响应，也不是HAR。响应包含买家配送等不需要的信息，后续也应按允许字段提取，不将整个响应直接落库。

请求包含动态参数，尚未验证登录态、签名有效期及独立HTTP调用要求。接手者优先实现浏览器正常请求的自动响应读取，不能直接把裸端点当作可匿名调用的公共API。

曾查阅但没有实际调用的官方API：

- [淘宝客商品详情API](https://developer.alibaba.com/docs/api.htm?apiId=46283)：`taobao.tbk.item.details.get`；需要应用配置和签名，未验证是否覆盖同样的买家补贴价。
- [卖家在售商品列表API](https://developer.alibaba.com/docs/api.htm?apiId=18)：`taobao.items.onsale.get`；面向被授权卖家，不能视为任意竞品店铺列表接口。

**6．图片现在怎么取得、怎么保存**

现有图片URL来自商品页可见图片元素：商品轮播图与切换规格后的SKU展示图分开记录。此前用浏览器下载保存了4张SKU图，归档时导入这些本地文件；另外通过图片CDN的HTTPS地址直接下载轮播图及后续DOM观察的图片。并不是已经通过商品接口批量取齐了图片。

实际样例URL：

```text
https://gw.alicdn.com/bao/uploaded/i1/749391658/O1CN01ChXaI7pGnpF1chua_!!749391658.jpg_.webp
```

`archive.py`的实现：

- `download(url)`使用Python标准库`urllib`，User-Agent为`Mozilla/5.0`，发送`Cache-Control: no-cache`，30秒超时，单文件上限20MiB。
- 仅接受HTTPS的`*.alicdn.com`地址，重定向也校验域名和协议；不附加浏览器Cookie。
- 按文件签名和结束标记识别JPEG、PNG、WebP、GIF，拒绝HTML和明显截断内容。未做完整像素解码，不能将此检查等同于完整图像有效性验证。
- `save_blob()`计算SHA-256，将实际字节写入`data/images/<hash前2位>/<完整hash>.<格式>`。文件名不可变，相同内容复用文件。
- `archive_pending()`按快照图片关联处理。每个新快照会重新下载，即使URL出现过；同一历史关联成功后重试不会静默换版本。失败保留记录，不回滚已经保存的价格。
- `local_sources`支持将此前浏览器下载的文件按URL映射导入，标记`acquisition=browser_download`；普通下载为`http`。
- 当前15条成功归档记录中，4条为`browser_download`，11条为`http`；全部标为`timing=backfill`。当前函数默认也是`backfill`，后续应按真实流程明确设置，不能把补归档冒充同时采集。
- `verify_archive()`核对字节数、SHA-256及基本文件格式。

现有文件为4个SKU图和5个轮播图对应的9份不同内容。最近DOM快照重新取了6张图片，内容复用已有文件，因此共有15个关联而非15份不同图片。

同URL内容A→B→A时，应保留3轮观察关联和2份内容文件。这已包含在自动测试中。只有URL时不能声称检测到图像内容变化。

**7．活动形式与视觉读取的完成程度**

已人工核对过的例子：活动横幅双11巅峰价·百亿补贴；图片文案买3享6件正装量、买4享近8件正装量、买1套享超8件正装量；页面及当前SKU接口中的巅峰加补、满480减60等。

目前没有自动识别代码、模型密钥或模型调用日志。Codex当前对截图的理解能力不会随Python项目一起部署。服务器需要接入支持图片输入的模型，或OCR结合后续信息提取。

后续设计：按图片哈希、模型版本、提取规则版本缓存字面识别结果；新图才识别。保存原文、图中区域、活动名称、机制类别、金额／门槛、赠品及规格、适用SKU、时间条件、证据和审核状态。具体规则与当轮SKU的关联仍需核对，不能只凭图片缓存决定。

必须保留的口径：

- 买3享6件正装量不等于买3送3件完整正装。
- 优惠前不等于历史原价，预计券后不等于成交价。
- 已包含在补贴后价中的优惠不能重复减；不同规格、入口或权益状态的价格不能直接算商家涨跌价。
- 无明确证据时，活动归属、叠加关系、赠品价值、实际由谁承担补贴均保持未知。
- 图片标价和实时接口价格分开存；出现冲突要保留双方证据，不静默选择一个。

**8．代码、数据与数据库**

| 文件 | 用途 |
|---|---|
| `store.py` | 校验观察、事务导入SQLite、查询、归档和校验命令入口 |
| `schema.sql` | SQLite的9张业务表及`snapshot_export`、`archived_images`视图 |
| `archive.py` | 图片下载、内容归档、版本关联、校验 |
| `mysql_test.py` | 从SQLite导入隔离MySQL测试库，按主键防重并比较既有内容；不是生产同步服务 |
| `mysql_schema.sql` | MySQL表结构，另含`project_meta`项目标记 |
| `data/monitor.sqlite3` | 当前本地样本库 |
| `data/pilot-observations.json` | 4条最初页面观察 |
| `data/dom-observation.json` | 1条DOM观察 |
| `data/api-price-observations.json` | 4条实际接口字段摘录，价格专项，状态partial |
| `data/images/` | 9个实际图片文件，必须随项目数据迁移 |
| `data/mysql-verification.json` | 初次MySQL验证报告 |
| `data/mysql-api-price-verification.json` | 最近接口价格批次写入及回读报告 |
| `tests/test_store.py`、`tests/test_archive.py` | 合计16项自动测试 |

业务表：`shops`、`products`、`variants`、`snapshots`、`offers`、`image_assets`、`snapshot_images`、`image_blobs`、`image_archive_attempts`。

金额为整数分，未知为NULL；时间为UTC并保留时区。观察ID相同、内容相同的重复导入不新增；ID相同而内容不同则报错。按完整链接校验商品ID和SKU ID。最近API批次每行`source_url`仅将实际触发链接的SKU替换为该行SKU便于定位；实际请求页面另存`trigger_source_url`，不要误认成4次独立页面请求。

MySQL连接目标由用户提供：

```text
host: rm-uf63mqckq16f10hjvgo.mysql.rds.aliyuncs.com
port: 3306
user: Yuxian
database: tmall_promo_monitor_test
server version observed: 8.0.36
```

密码不在本文、代码、配置或报告中。接手时若要连库，需要用户通过安全方式提供连接配置或在不回显终端输入。`mysql_test.py`使用`getpass`，不通过命令行参数传密码。

远端只存图片相对路径及哈希，`project_meta`还标记本机归档根目录，不含图片字节。迁移后需明确迁移存储配置，当前测试脚本在元数据不匹配时会拒绝继续，不要通过删掉检查掩盖问题。

**9．运行和验证**

在项目目录执行。本地存储／归档只依赖Python标准库，MySQL工具额外依赖PyMySQL。本机此前用`/usr/bin/python3`成功运行MySQL脚本，不代表其他机器已经装有依赖。

```sh
cd /Users/yuxian/work_place/tmall-promo-monitor
python3 -m unittest discover -s tests -v
python3 store.py verify-archive
python3 store.py list
```

导入样例和补归档入口：

```sh
python3 store.py import data/pilot-observations.json
python3 store.py import data/dom-observation.json
python3 store.py import data/api-price-observations.json
python3 store.py archive
```

`import`默认在写入元数据后归档本批图片；已成功归档不重复替换。`--metadata-only`只跳过归档；不能据此将记录标为完整。价格专项样例没有图片清单，因此归档数为0。

远端测试导入入口，仅在已有授权和连接信息下使用：

```sh
/usr/bin/python3 mysql_test.py \
  --host rm-uf63mqckq16f10hjvgo.mysql.rds.aliyuncs.com \
  --user Yuxian \
  --report data/mysql-api-price-verification.json
```

交接本轮重新执行：16项测试全部通过；`verify-archive`检查9个文件、错误0。MySQL没有在本轮重新连接；此前实测报告记录新增4条接口价格快照、总计9条、第二次导入新增0条，且4个SKU回读金额与摘录一致。报告中的`unarchived_images=0`只说明已有图片关联都已归档，不证明价格专项批次也有图片。

**10．后续方案与下一步**

已整理的实现顺序如下，详细验收见[BATCH_COLLECTION_PLAN.md](BATCH_COLLECTION_PLAN.md)：

1. 当前商品完整采集：实现自动接收JSONP响应、全SKU价格解析；取齐并验证SKU图、轮播图、活动横幅及各SKU优惠。缺失信息回退DOM或切换规格补采。
2. 完整证据入库：每轮图片重新归档；按阶段记录价格、图片和活动的完成状态；接入新图视觉提取与人工核对。
3. 批量链接：导入、去重、队列、调度、会话管理、失败重试、进度；同一会话串行，防止页面互相切换污染。
4. 历史对比与Excel：只比较同SKU同环境；旧日期导出使用旧归档图片；不将采集失败当图片删除或商品下架。
5. 服务器部署：网页、后台采集、现有MySQL、持久图片存储、视觉模型接口；隔离应用权限与采集会话。服务端浏览器可用性需要实测，必要时先本机采集、服务器展示。
6. 店铺热卖发现：核实店铺主体、销量排序或榜单范围后选择商品；没有可靠依据时展示候选商品，不伪造店内热卖排名。

建议10个商品完整试跑，再以100个商品为容量验证目标。日常每天3次、大促每小时一次只是方案参数，未创建定时任务，未测吞吐或模型费用。

接手时最先补齐当前商品的图片和活动自动采集；不要只增加更多价格行，也不要先把样例导入工具包装成已经可部署的完整产品。不要依赖本次Codex浏览器变量、临时标签页或工具可用性；按接手环境重新确认浏览器连接和登录状态。
