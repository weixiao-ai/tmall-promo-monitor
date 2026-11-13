# 工单00阶段结果与Claude接手说明

交付日期：2026年11月13日。状态：**阶段交付，工单未完成**。用户要求先交付当前结果，由Claude决定下一步。

续测更新：**Chromium启动及第8个商品的页面登录显示、加补后价格已验证，见第11节**。第1—10节保留上一轮交接时的状态，不代表续测后的环境状态；7天工单仍未完成。

本文优先描述本轮实际产物。旧`CLAUDE_HANDOFF.md`与`BATCH_COLLECTION_PLAN.md`是前一阶段背景；当前范围以`AGENTS.md`、`docs/tickets/00-feasibility.md`和用户最新指示为准。旧数据库和旧入库脚本没有用于本轮写入。

## 1．结论

- ECS的SSH连接已验证，可用本机已有密钥直接连接，未使用或保存用户提供的服务器密码。
- 采集代码和9个商品的清单已准备并部署，但Chromium下载未完成，**尚未访问这9个商品，尚无服务器采集成功率、验证页面频率、Cookie有效期或字段覆盖数据**。
- 百炼API密钥已实际验证可调用`qwen3.8-flash`。另外，按用户补充要求，使用此前归档的9张商品图完成了Flash和Max共18次真实图片识别。
- Flash的9份结果中8份通过固定JSON格式校验，Max为9份全部通过。**格式校验通过率不是识别准确率**，内容仍交给用户和Claude审核。
- 本轮18次图片识别按实际Token和官方标准单价估算合计**0.272496元**，不包含此前极短文本权限探针，不等于账单实际扣费。
- 已生成可交互的本地核对HTML。未建数据库表、未写数据库、未做网站、未设置定时采集、未开始7天计时。

## 2．原工单要求与本轮完成情况

| 要求 | 当前结果 | 验收状态 |
|---|---|---|
| 约20个商品、尽量覆盖5店3类目 | 收到10条链接，1条完全重复，保留9个不同商品；用户明确先做这9个 | 数量变更已获用户指示；店铺和类目未核实，不能声称满足原覆盖 |
| 服务器Cookie采集 | Cookie已加密保存；采集驱动能启动，Chromium未完成下载／启动验证 | 未完成 |
| 连续7天、每天北京时间00:30／12:00／20:30 | 没有启动cron/systemd，没有正式时间点记录 | 未开始；对应Asia/Seoul为01:30／13:00／21:30 |
| 全SKU价格及各SKU优惠 | 新白名单提取器及测试已有，未对9商品进行实际验证 | 未完成 |
| 轮播、SKU图、活动横幅、详情前3张 | 图片下载和候选提取代码已有；角色映射、完整性及详情前三张未验收 | 未完成 |
| 逐SKU补采耗时和请求数 | 尚无实测；运行器明确标记待实现，不冒充已补采 | 未完成 |
| 新采50张活动图、双模型识别 | 按用户要求提前测试历史9图、18次调用 | 历史试验完成，不替代正式50图 |
| 图片和结果并排核对 | 已生成本地HTML，支持标记、备注及导出 | JavaScript语法已验证；浏览器端交互未实测 |
| 每个数字可追溯 | 本文已发生的测试数字均对应JSON文件 | 本阶段已具备；正式采集指标仍缺 |

## 3．服务器与凭据状态

服务器：`root@8.159.157.142:22`。SSH使用本机已有密钥，严格主机校验已通过。

| 项目 | 已核实状态 |
|---|---|
| 操作系统 | Alibaba Cloud Linux 3.2104 U13.2，x86_64 |
| CPU／内存 | 2核；总内存1915892KiB |
| 磁盘 | 初检可用27.8GiB；不是下载后的剩余量 |
| Python | 系统默认3.6.8，另有3.11.13；试验使用独立3.11虚拟环境 |
| 依赖 | Playwright 1.65.1、Pillow 13.0.0、cryptography 50.0.2 |
| 驱动 | `sync_playwright()`启动成功 |
| 浏览器 | 官方下载提示系统不受支持，选择Ubuntu 24.04兼容包；下载未完成，也没有浏览器启动验证 |
| 定时任务 | 未配置 |

服务器目录：

```text
/opt/tmall-promo-monitor/feasibility/
  .venv/                    独立Python运行环境
  browsers/                 浏览器下载目录，未完成安装
  collector/                本轮试验代码
  data/feasibility/          清单及历史图片选择清单
  data/images/               用户授权用于提前识图的历史9张图
  results/historical-vision/ 18份模型结果及配置
  results/model-auth-probe.json
  results/installer-handoff.json

/root/.config/tmall-feasibility/  0700，仓库之外
  taobao-cookies.enc            0600，Fernet加密Cookie
  bailian-key.enc               0600，Fernet加密百炼Key
  cookie-key.env               0600，解密用环境配置
```

两份凭据都通过不回显输入保存，未将明文放入代码、命令参数或报告。启动脚本载入环境配置，Python取得密钥后从环境中移除，避免将其传给浏览器子进程。本文只提供位置，不含值。无需让用户重复发送凭据。

用户提供的是Cookie请求头，不包含原始域、路径或到期属性。目前转换为`.tmall.com`、路径`/`、secure Cookie，未扩展到`.taobao.com`。这种导入能否获得有效登录及88VIP视角尚未验证；不能把将来出现的登录页直接解释为Cookie自然过期。

拟用的持久浏览器资料目录为`/dev/shm/tmall-feasibility-profile`（内存文件系统、0700），尚未启动建立资料。可跨同次服务器启动内的多轮使用，重启后需要重建；这个边界要写进后续Cookie寿命报告。

下载过程中最后一次字节级检查发现已下载约161MB且仍增长。用户要求阶段交接后，已明确停止本轮安装进程，退出码130，避免留下继续安装的后台任务；这不是采集失败或反爬结论。见[installer-handoff.json](../data/feasibility/installer-handoff.json)。

## 4．商品输入

正式输入文件：[watchlist.csv](../data/feasibility/watchlist.csv)。

商品ID：`526498885740`、`538766297543`、`539379501045`、`12976800504`、`17798564300`、`665262178114`、`833652317503`、`13106528311`、`652194211362`。

最后一个商品在用户消息中完全重复一次，已去掉重复；其余所有查询参数原样保留。Markdown链接中用于转义的反斜杠不属于网址，没有写入实际URL。完整链接在CSV，不需要重新拼接。

店铺和类目字段留空，尚未浏览验证；不能仅凭共同入口参数断定全部属于同店或同类目。输入统计见[watchlist-intake.json](../data/feasibility/watchlist-intake.json)。

## 5．本轮采集代码做到了哪里

代码目录：[collector/](../collector/)，使用说明见[collector/README.md](../collector/README.md)。

| 文件 | 实现内容 | 尚缺的验证或功能 |
|---|---|---|
| `extract.py` | JSON／JSONP解析，返回码分类，商品字段白名单，结构骨架，原图后缀处理 | 尚未用9商品响应验证字段差异 |
| `run.py` | 单页面串行采集、监听页面自身请求、文件输出、门禁停止、图片下载及哈希归档 | 尚未运行真实商品；SKU切换补采待实现；图组角色完整性待核实 |
| `server-run.sh` | 载入受限环境配置，使用独立浏览器目录及内存资料目录 | 尚未实际启动商品采集 |
| `vision.py` | 两模型读取选定归档图片、固定JSON输出校验、耗时及用量计费记录 | 正式50图样本未产生，人工准确率未审核 |
| `review.py` | 生成可独立打开的HTML核对页，图片与两模型结果并排 | 浏览器端交互未实测 |
| `test_extract.py` | 12项提取、隐私、格式和费用计算测试 | 不代表端到端采集验证 |

网络监听只处理商品详情相关的`h5api.m.tmall.com`／`h5api.m.taobao.com`响应，不手工签名，不重放接口。计划读取的已知核心接口仍为`mtop.taobao.pcdetail.data.adjust/1.0`；本轮没有新的商品响应，所以不能把此前单商品的证据写成9商品的覆盖结果。

白名单包括：

- `data.item`中指定的商品ID、标题及类目ID。
- `data.skuCore.sku2info.<sku>.price/subPrice`中的`priceMoney`、`priceText`、`priceTitle`，排除汇总键`0`。
- `data.skuBase.skus`的SKU ID、属性路径，以及属性值图片；属性图不会自动当作完整SKU图。
- `data.componentsVO.titleVO`的标题／销量文字。
- `data.componentsVO.headImageVO.images`，目前角色为`head_images_unmapped`，没有伪称已对应所有SKU。
- `data.componentsVO.extensionInfoVO.infos`中`DAILY_COUPON`的优惠原文。无法确认所选SKU时归属为`unresolved`，状态及是否包含在展示价中保持未知。

完整响应只在内存处理，落盘的是白名单结果和键名／值类型骨架。骨架的动态键使用占位符，不保存SKU ID以外潜在的私人标识。每份将来的结果带实际保留字段路径。错误记录只保存错误类型或固定状态，不记录可能含签名、账户或地址的完整错误消息。

图片下载：对已识别的原始图片扩展名，移除其后尺寸或格式后缀；只访问HTTPS的`*.alicdn.com`，重定向仍校验域名；上限20MiB、超时30秒；Pillow校验格式及结构；按SHA-256保存内容，并保存每次出现的角色、顺序、SKU及URL。下载失败不拿缩略图冒充原图。**这些是实现内容，本轮尚无新商品下载证据。**

门禁：发现登录页或验证提示，停止整轮，余下商品记为`skipped_batch_stopped`，不自动完成验证或重试。截图拟仅截验证提示区域，避免带入买家信息；这一行为也尚未在实际验证页面上测试。

## 6．真实模型试验结果

输入来自此前已归档的9张图片，用户明确要求可用它们提前测试。来源、哈希及图片位置见[historical-image-manifest.json](../data/feasibility/historical-image-manifest.json)。包含4个SKU展示图及5个轮播图，没有凑成50张，也没有伪称是本轮服务器新采图片。

每张图分别调用`qwen3.8-flash`和`qwen3.8-max`，使用相同提示词、非思考模式，要求输出原文、机制、金额、门槛、件数、赠品、适用规格和不确定项。不得把享正装量改写成赠送整件正装；不清楚的字段填NULL。所有结果均标记待人工审核。

| 模型 | 图片调用数 | JSON格式通过数 | 平均耗时／秒 | 输入Token合计 | 输出Token合计 | 标准价估算／元 |
|---|---:|---:|---:|---:|---:|---:|
| qwen3.8-flash | 9 | 8 | 5.306 | 9465 | 3360 | 0.016644 |
| qwen3.8-max | 9 | 9 | 8.732 | 9465 | 3952 | 0.255852 |
| 合计 | 18 | 17 | 不混算为单模型耗时 | 18930 | 7312 | 0.272496 |

汇总来源：[vision-summary.json](../data/feasibility/vision-summary.json)；逐张证据目录：[historical-vision/](../data/feasibility/historical-vision/)。每份文件含图片哈希、请求模型、返回模型、开始结束时间、耗时、实际Token、标准费用、模型输出与校验状态。

Flash失败的那一份仍返回了原文和机制，但缺少要求的`uncertainties`字段，因此记为`invalid_output`，没有自动补字段伪装成功。具体文件为`2d59a0a1a34b4caf4735f02fe89c49388d04f7068844c71ebe8477b58e04d7ef-qwen3.8-flash.json`。它的机制分类及赠品解释也应由人工核对，不能以格式统计代替内容判断。

价格依据：2026年11月13日查询的[百炼官方模型价格](https://help.aliyun.com/zh/model-studio/model-pricing)，北京地域标准价格每百万Token：Flash输入0.8元、输出2.7元；Max输入12元、输出36元。计算式为`输入Token×输入单价/1000000＋输出Token×输出单价/1000000`。未核算账户免费额度、活动折扣或实际账单抵扣，因此字段名为`standard_cost_cny`，实际扣费保持NULL。

另有一次极短文本权限探针：Flash成功、耗时0.525秒、28个输入Token和1个输出Token。它不属于图片识别样本，见[model-auth-probe.json](../data/feasibility/model-auth-probe.json)。

## 7．可交互核对文件

文件：[/Users/yuxian/.codex/visualizations/2026/11/13/01a1d404-ba6b-7972-bc82-d7d50f87bff7/tmall-model-review.html](/Users/yuxian/.codex/visualizations/2026/11/13/01a1d404-ba6b-7972-bc82-d7d50f87bff7/tmall-model-review.html)。

这是独立HTML文档，不是部署的网站。可用浏览器打开，查看原图、放大、比较两模型结果，按正确／有错误／仍不确定标记并填写备注；通过按钮导出审核JSON。审核暂存在浏览器本地，不上传、不写数据库。文件内嵌历史图片，作为本地交付置于仓库之外；正式采集原图仍应留服务器。

已验证生成后的JavaScript通过`node --check`。尝试启动本地预览服务时受到运行环境端口权限限制，未启动服务；没有因此宣称浏览器交互验证通过。已向Codex提交打开文件的请求，工具返回queued，不能据此确认用户已看到页面。若没有预览，直接用Chrome打开上述HTML。

在同机重新生成：

```sh
cd /Users/yuxian/work_place/tmall-promo-monitor
python3 -m collector.review \
  --manifest data/feasibility/historical-image-manifest.json \
  --image-root data \
  --results data/feasibility/historical-vision \
  --output /tmp/tmall-model-review.html
```

## 8．本轮验证与限制

- 本地最终运行`python3 -m unittest collector.test_extract -v`：12项全部通过。涵盖不执行JSONP脚本、排除非白名单数据、骨架不含值、优惠不跨SKU套用、敏感值过滤、原图URL转换、金额缺失不补零、门禁错误分类、视觉JSON字段及费用计算。
- 部署早期在ECS运行过其中9项提取测试，全部通过；后补的3项视觉测试最终也已同步并在ECS运行，结果见`data/feasibility/final-server-check.json`。
- Playwright驱动可启动；没有运行Chromium，也没有执行`collector.run`的商品批次。当前采集成功率、有效Cookie时长、各字段覆盖数均为未测，不填0%冒充测量结果。
- HTML生成语法检查通过；切图、审核、导出未做真实浏览器点击验收。
- 没有安装或改动系统级包，没有替换系统Python，没有修改现有应用，没有运行旧数据库导入。
- 运行过程曾因明文保存Cookie被自动审批拒绝，随后采用加密存储成功；没有放宽保护或通过其他途径存明文Cookie。本文及代码不含任何密钥值。

## 9．Claude下一步应指挥什么

1. **先完成环境与单商品验证。** 重新下载Chromium并实际启动；系统不受官方支持是待测风险，不是已经证明不可用。若确需安装系统依赖或改变运行方式，先明确方案与影响。先确认一件商品能够登录并看到正确账号权益，再扩至9件。
2. **补齐采集实现的缺口。** 观察真实响应与DOM后实现SKU选择及完整映射，验证优惠、轮播、SKU图、横幅和详情前三图；测量切换规格增加的请求与耗时。不能直接把现有`partial`运行器挂7天就算覆盖测试完成。
3. **确定正式样本与开始时间。** 目前用户允许9件先做；若最终保留9件，要在验收里明确样本范围变更。正式启动后记录每天3个时间点，缺失时间点必须显式说明，不能以未运行的时间点充数。
4. **安排7天或按工单提前失败分支。** cron/systemd未配置。遇验证或登录失效停止该轮；只有实际第1—2天持续受阻，才按工单转Mac一天对照。本轮没有足够证据触发这个结论。
5. **先人工审核历史9图。** 尤其检查Flash缺字段的那张，以及买赠／加量的区分。再从正式A阶段图片选50张，覆盖主图、SKU图、横幅、详情图，重复两模型对照；不要把同图重复调用当新增样本。
6. **最终再决定数据库与网站。** 当前仍处于可行性阶段，不建表、不迁移旧样例、不做网站。

服务器上继续识图时，使用已有加密Key，不需要再次索要。`vision.py`不会覆盖已存在的成功结果；需要重跑失败或更换规则时使用新的输出目录，保留旧证据。模型名、提示词哈希、收费参考日期都要保留。

## 10．本轮产物导航

- [代码及运行说明](../collector/README.md)
- [商品清单](../data/feasibility/watchlist.csv)
- [服务器初检](../data/feasibility/server-preflight.json)
- [下载停止记录](../data/feasibility/installer-handoff.json)
- [模型Key权限探针](../data/feasibility/model-auth-probe.json)
- [历史图片清单](../data/feasibility/historical-image-manifest.json)
- [逐图模型输出](../data/feasibility/historical-vision/)
- [模型试验汇总](../data/feasibility/vision-summary.json)
- [最终服务器核验](../data/feasibility/final-server-check.json)
- [工单原文](tickets/00-feasibility.md)

需要交给Claude的核心判断：**已有凭据、输入清单、提取代码和真实模型结果；服务器商品采集尚未发生，工单整体尚未完成。**

## 11．续测：Chromium与第8个商品（2026-11-13）

### 11.1 本轮结论与范围

**本轮指定的单商品页面验证通过。** ECS上的Chromium能启动；使用已有加密Cookie访问`watchlist.csv`第8行`w008 / 13106528311`，最终在同一次页面观察中确认页头显示登录账号，价格区域显示**平台加补后579元起，优惠前639元**。页面实际标签是“平台加补后”，没有将它改写成旧截图的“补贴后”。

最终观察：2026-11-13 **11:39:25.650—11:39:39.392 UTC**，即北京时间19:39:25.650—19:39:39.392。完整运行从11:39:23.290到11:39:39.676 UTC，约16.386秒。对应[最终结果JSON](../data/feasibility/single-product/20261113T113923289354Z/result.json)和[价格局部截图](../data/feasibility/single-product/20261113T113923289354Z/attempt-1/subsidy-price.png)。

- “起”保留为价格限定，`sku_id=null`、`sku_mapping_verified=false`。这是页面起价，本轮没有切换规格，不能当成全部SKU的价格，也不应与之前某个SKU价格直接计算涨跌。
- 登录证据为页头可见账号与注入Cookie中的账号字段匹配；只保存`nickname_visible=true`，不保存账号名。结论是**页面显示已登录**，没有单独验证完整账号权限、88VIP资格或结算价。
- 本轮只访问这一件商品；未扩到9件、未安排cron/systemd、未开始7天计时、未建表或写库、未调用视觉模型。

### 11.2 Chromium安装方法与实际验证

Playwright的`install chromium --dry-run`返回官方包地址：`https://cdn.playwright.dev/builds/cft/158.0.8127.18/linux64/chrome-linux64.zip`。服务器下载慢，本轮改由Mac下载完整包，再经SSH上传，在项目专用目录解压并恢复ZIP中的文件权限。

| 项目 | 结果 |
|---|---|
| ZIP字节数 | 207460506 |
| Mac与ECS的SHA-256 | 一致：`c6cb06e1574ac2f6c5c38e31551157fbcaa67e6366c89974084553c5a5772592` |
| ZIP CRC检查 | 通过 |
| 浏览器版本 | 158.0.8127.18 |
| 可执行文件 | `/opt/tmall-promo-monitor/feasibility/browsers/chromium-1254/chrome-linux64/chrome` |
| 启动方法 | Playwright的`executable_path`明确指向上述完整Chromium，`headless=True` |
| 空白页与真实商品页 | 均成功启动／访问 |
| 系统依赖变更 | 没有安装或升级系统依赖，没有更换系统Python |

证据：[安装核验](../data/feasibility/chromium-install-check.json)。这是官方ZIP的独立安装，**没有把Playwright整套浏览器安装流程标为完成**，也没有安装额外的headless shell／FFmpeg。现有批量`run.py`默认浏览器查找方式未调整，不能据此宣称`server-run.sh`已可直接批量运行；本轮使用独立的[单商品探针](../collector/single_probe.py)。

### 11.3 全部观察与Cookie域试验

本轮总共向同一完整商品链接导航5次，分为3次探针运行和2次定位检查。每次只有一个商品页面，保留了所有入口参数。下表保留未成功的中间观察，不只展示最终结果。

| 开始时间（UTC） | 操作／Cookie范围 | 实际结果与证据 |
|---|---|---|
| 11:35:18.298 | 首次探针，仅`.tmall.com` | 页头显示账号，读到优惠前639；旧规则只匹配“补贴后”，未提取到页面主价。记录为`price_not_visible`，不代表页面没有任何主价。[结果](../data/feasibility/single-product/20261113T113518296779Z/result.json) |
| 11:36:23.936 | 重开同一内存资料目录检查结构，未重新注入Cookie | 出现登录提示并停止本次检查。[结果](../data/feasibility/single-product/20261113T113518296779Z/price-structure-check.json)。这是存在会话恢复缺口的检查，不能据此判定原Cookie过期或`.tmall.com`域无效 |
| 11:37:11.772 | 按用户授权补试`.tmall.com`＋`.taobao.com`，重新注入Cookie | 页头显示账号；DOM价格元素为579、优惠前639；旧规则仍漏掉实际标签。[结果及元素结构](../data/feasibility/single-product/20261113T113711771439Z/result.json) |
| 11:38:25.466 | 同一商品价格组件检查，重新注入双域Cookie | 可见文字为“平台加补后／￥／579／起”，保存价格局部截图。[检查结果](../data/feasibility/single-product/20261113T113711771439Z/price-label-check.json) |
| 11:39:23.290 | 修正标签匹配后，双域Cookie最终验证 | 同一次观察同时满足页面登录显示与加补后价提取，`status=success`。[最终结果](../data/feasibility/single-product/20261113T113923289354Z/result.json) |

没有观察到滑块或其他验证页面，未执行验证处理。以上仅为一次人工推进的短时排查，不作为稳定性、验证码频率或Cookie寿命统计。

**域名结论有限：**双域最终验证成功；但首次仅`.tmall.com`时已经显示账号，主要价格缺口来自标签匹配。因此本轮不能证明`.taobao.com`是成功的必要条件。

**会话恢复缺口：**已有33条Cookie均没有`expires`属性，属于本次导入构造的会话Cookie；持久资料目录不能被当作重启后必定保持会话的保证。中间一次未重新注入的检查出现登录提示，后续均显式重新注入。原批量运行器“导入标记存在即跳过注入”的逻辑还需要单独验证或修正，不能直接启动定时任务。本轮没有改动批量运行器。

### 11.4 实现、证据和隐私验证

新增`collector/single_probe.py`，硬性检查清单第8行必须是`w008 / 13106528311`。默认先注入`.tmall.com`，明确遇到登录提示时才追加一次`.taobao.com`并重开同一链接；`--taobao-fallback-only`只用于本轮已记录登录提示后的人工续测。Cookie原加密文件不改，扩域副本仅在服务器内存中构造。

探针保存价格、原标签、“起”、时间、域范围和登录布尔信号。监听页面自己发出的详情相关响应，仅记录API名、HTTP状态及脱敏结果码；没有保存原始响应、请求参数或配送信息。本轮记录到`mtop.alibaba.detail.getaddresslist`与`mtop.taobao.detail.getdesc`的成功状态，但**未取得`mtop.taobao.pcdetail.data.adjust`的价格响应**；本轮价格证据来自可见DOM和局部截图，不宣称已验证全SKU接口采集。

已验证：

- 官方包本地／服务器哈希一致，CRC通过；空白页启动成功，真实商品探针最终退出码0。
- 提取代码语法通过；旧“补贴后562.32”和实际“平台加补后579起”两个格式均有检查。
- [服务器审计JSON](../data/feasibility/single-product/audit.json)：检查本轮5份结果JSON与探针代码，未命中已有Cookie值、解密密钥或百炼Key；3个凭据文件权限均为0600。
- 价格截图已人工查看，只包含价格文字，不含账号、地址。浏览器资料留在服务器`/dev/shm`的0700目录；完整网页截图和明文Cookie文件未保存到仓库。

本轮产物均在`data/feasibility/single-product/`和`data/feasibility/chromium-install-check.json`。后续仍需Claude决定下一张工单；本次成功不授权自动扩采，原工单的多商品、逐SKU、图片完整性、7天稳定性和正式50图识别仍未完成。

## 12．工单01：单个商品采全（2026-11-13，Claude执行）

用户改为由Claude直接执行。全程只用w008（13106528311），链接原样使用，每次重新注入Cookie（`.tmall.com`和`.taobao.com`两个域），没有遇到验证页面。

### 12.1 全规格数据从哪来

打开商品页就带全部规格的价格，不用切换规格：数据在页面全局变量`window.__ICE_APP_CONTEXT__.loaderData.home.data.res`里，顶层键是`seller、item、feature、plusViewVO、skuCore、params、skuBase、plusViewFieldMappingVO、pcTrade、componentsVO、frontendVO`，结构和`pcdetail.data.adjust`的`data`一致，所以首屏不会再发adjust请求。证据：[探查结果](../data/feasibility/single-product-full/discover/result.json)、[结构骨架（只有键名和类型）](../data/feasibility/single-product-full/discover/skeleton.json)。

| 要的信息 | 来源 | 要不要点规格 |
|---|---|---|
| 全部规格价格 | `skuCore.sku2info.<规格ID>.price／subPrice`（标签、按分的金额） | 不用 |
| 规格名、规格图 | `skuBase.skus[].propPath`对应`skuBase.props[].values[]`的`name`和`image` | 不用 |
| 库存和限购文字 | `sku2info.<规格ID>.quantityText／limit` | 不用 |
| 页面起价 | `componentsVO.priceVO.price／extraPrice`（带起字） | 不用 |
| 活动横幅和活动起止时间 | `componentsVO.priceVO.mainBelt`：`priceBeltImg`、`logo`、`rightBelt.startTime／endTime` | 不用 |
| 优惠和活动文字 | `componentsVO.extensionInfoVO.infos`里`type`为`DAILY_COUPON`（优惠）和`ACTIVITIES`（活动）的`items[].text` | 不用；但数据里没有写明适用哪个规格 |
| 轮播图 | `componentsVO.headImageVO.images`（和`item.images`相同） | 不用 |
| 详情图 | 页面往下滚动后自己发出的`mtop.taobao.detail.getdesc`响应，只取图片链接 | 不用 |
| 榜单 | `componentsVO.rankEndorsePcDetailVO` | 不用 |

不保存的部分：`componentsVO.deliveryVO`和`getaddresslist`接口含收货地址；`plusViewVO.headAtmosphereBeltVO`是账号专属提示（本次是这个账号有多少消费券待使用），会影响到手价的判断，但属于账号信息，不入库。

### 12.2 采全一次的结果

运行`20261113T115021Z`，状态complete，页面显示已登录。打开页面到拿到数据15.24秒，下载14张原图1.41秒。结果：[observation.json](../data/feasibility/single-product-full/20261113T115021Z/observation.json)。

| 规格 | 优惠前 | 平台加补后 | 库存 |
|---|---:|---:|---|
| 四步全套抗老 | 851 | 791 | 有货（限购3件） |
| 四步高能抗老 | 851 | 791 | 有货（限购3件） |
| 三步滋润抗老 | 649 | 589 | 有货（限购3件） |
| 三步紧致抗老 | 639 | 579 | 有货（限购3件） |

- 页面上看到的平台加补后579起，和数据里的值一致（DOM核对match=true）。
- 优惠：满480减60；活动：送你500淘金币，下单直抵5元。四个规格的平台加补后都正好比优惠前少60元，和满480减60金额相同，但数据没写明这60元是不是满减，所以`included_in_displayed_price`仍记为未知。
- 活动横幅：起止时间为北京时间2026-10-15 00:00到2026-11-13 23:59:59，就是双11这一档活动。
- 榜单：天猫榜单胜肽保湿套装热销榜第2名。
- 图片14张全部下载成功：规格图4、活动横幅2、轮播图5、详情图前3（详情图一共32张）。

和下午的旧样例比：

- 这次用的是清单里的新链接，下午是另一条活动链接，入口不同，价格不能直接比。
- 轮播图5张的链接和下午完全一样，但下午存的是`_q50.jpg_.webp`压缩图，这次是原图，所以哈希不同。这不是换图。以后比较图片版本，两边必须用同一种取图规则。
- 规格图的链接本身没有尺寸后缀，图片服务器两次返回的都是800×800的WebP，哈希和下午一致。规格图能不能拿到更高清的原文件，还没找到办法。

### 12.3 Cookie寿命观察

`collector/cookie_watch.py`由服务器cron每2小时第17分钟跑一次（`17 */2 * * *`），每次重新注入Cookie打开w008，只记登录状态、有无验证页面、耗时，写入服务器`results/cookie-watch.csv`。截止时间为首次运行后72小时；出现未登录、验证页面或到截止时间，脚本会记一行并删掉自己的cron。用文件锁避免和其他浏览器任务同时跑。

首次手动运行：2026-11-13 11:51:22 UTC，页面显示已登录，耗时7.79秒。

### 12.4 新增代码

- `collector/discover.py`：在页面全局变量里找带`skuCore`或`skuBase`的对象，只保存位置、结构骨架和白名单提取结果。
- `collector/collect_once.py`：采一个商品一次，产出白名单观察和原图归档；遇到登录页或验证页立即停止。
- `collector/cookie_watch.py`和服务器上的`collector/cookie-watch.sh`：Cookie寿命观察。

拉回本地的结果只命中了字段名`deliveryVO`、`addressId`和接口名`getaddresslist`，没有实际地址、账号名或Cookie值。

## 13．扩到9个商品（2026-11-13，Claude执行）

`collector/collect_once.py`改成按清单逐个采（`--watch-id all`），一个浏览器只开一个页面，商品之间随机等8到15秒；遇到登录页或验证页停止整轮，剩下的记`skipped_batch_stopped`。和Cookie观察共用一个文件锁，不会同时开两个浏览器。

### 13.1 两轮结果

| 轮次 | 北京时间 | 结果 | 证据 |
|---|---|---|---|
| 第1轮 | 19:54:17—19:58:19 | 9个全部complete，已登录，无验证页 | [batch.json](../data/feasibility/batch-runs/20261113T115417Z/batch.json) |
| 第2轮（修复后） | 19:59:06—20:02:52 | 9个全部complete，已登录，无验证页 | [batch.json](../data/feasibility/batch-runs/20261113T115906Z/batch.json) |

第2轮：43个规格全部有价格和规格名；109张图片全部下载成功；单个商品平均16秒（页面加图片），加上间隔，9个商品一轮约4分钟。按这个速度，100个商品一轮约45分钟，一天3轮没有问题。

9个商品的首屏数据位置和结构都和w008相同，都能直接拿到全部规格价格，不用切换规格。

### 13.2 第1轮发现并修掉的两个问题

1. **多层规格没有名字**：w001、w003、w004、w005、w007、w009的规格有两到三层（比如容量、肤质、款式），`propPath`是用分号连起来的多段，第1轮只按单段对名字，这些规格名全是空的，规格图也没对上。改成按段拼名字（如`50g 【单支装】 / 混油肤质 【轻润版】 / 基础款`），图取第一个有图的那层。
2. **价格标签不止一种**：w005的价格标签是店铺优惠后，不是平台加补后，第1轮页面核对因此没做。改成按数据里的标签去页面文字里找，第2轮9个商品页面价和数据全部一致。

另外补了店铺信息（`seller`里的店铺ID、卖家ID、店名、类型），验证w001为olay官方旗舰店（店铺ID 68491548）。

### 13.3 两轮之间的变化检测

两轮间隔约5分钟，43个规格价格没有一个变化，同一位置的图片内容也完全相同（w001、w009第2轮多出规格图，是修复带来的，不是商品变化）。说明同一取图规则下，重复采集不会误报换图或改价。

### 13.4 样本局限

9个商品标题都是OLAY，第2轮抽查的w001店铺就是olay官方旗舰店，很可能全部来自同一家店、同一个护肤类目。工单要求的5家店、3个类目没有覆盖到，其他店铺的页面结构还要验证。

活动横幅：8个商品的活动在北京时间11月13日23:59:59结束，w009没有活动横幅。双11档期今晚结束，明天再采一轮，正好能看到活动结束后价格和图片怎么变。

## 14．每天3次定时采集（2026-11-13挂上）

服务器时区是北京时间（Asia/Shanghai）。cron：

```text
30 0,20 * * *  collector/collect-run.sh   # 北京时间0:30、20:30
0 12 * * *     collector/collect-run.sh   # 北京时间12:00
17 */2 * * *   collector/cookie-watch.sh  # Cookie观察，72小时后自删
```

`collect-run.sh`按清单把全部商品采一轮，和Cookie观察共用一把文件锁，最多等10分钟，整轮最长1小时；每轮开始、结束和每个商品的结果追加到服务器`results/collect-cron.log`，采集结果在`results/full/<批次>/`，原图在`results/images/`。两个脚本的副本已同步到本地`collector/`。

挂上前用和cron相同的精简环境（只有`/usr/bin:/bin`）试跑了w003，结果complete、已登录。第一次正式运行是北京时间2026-11-13 20:30，正好在双11档期结束（23:59:59）之前；下一次0:30在结束之后。

还没做的：结果只在服务器上，没有汇总、没有变化对比，也没有入库；采集失败或掉登录不会通知任何人，要去看日志。
