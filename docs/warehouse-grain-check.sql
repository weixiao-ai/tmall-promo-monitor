-- 竞品活动监测：MySQL分层的粒度和数据核对（2026-12-04，对应网页改读MySQL之后的结构）
-- 表结构见collector/warehouse.sql，设计见docs/warehouse-redesign-20261204.md，每一项查什么、通过标准和最近一次结果见docs/warehouse-verify-20261204.md
-- 用法：在RDS（DMS或任意MySQL客户端）里整份执行或逐段执行。只读查询，不建表、不改数据
-- 除第1、2、7段是给人看的清单，其余每段结果里的计数都应该是0
-- 字符串比较一律加COLLATE utf8mb4_bin：库的默认排序规则不分大小写和全半角，会把不一样的文字当成一样

USE tmall_promo_monitor;
SET SESSION group_concat_max_len = 1048576;

-- 1. 主键就是粒度：列出每张表的主键，和文档里的粒度表对照
SELECT TABLE_NAME AS 表名, GROUP_CONCAT(COLUMN_NAME ORDER BY ORDINAL_POSITION) AS 主键
FROM information_schema.KEY_COLUMN_USAGE
WHERE TABLE_SCHEMA = DATABASE() AND CONSTRAINT_NAME = 'PRIMARY'
GROUP BY TABLE_NAME ORDER BY 表名;

-- 2. 粒度唯一：行数应该等于粒度键去重后的个数。表有主键约束，这一项主要防视图的关联把行数放大
SELECT 'ods_crawl_batch' AS 表名, COUNT(*) AS 行数, COUNT(*) - COUNT(DISTINCT run_id) AS 重复 FROM ods_crawl_batch
UNION ALL SELECT 'ods_item_capture', COUNT(*), COUNT(*) - COUNT(DISTINCT run_id, watch_id) FROM ods_item_capture
UNION ALL SELECT 'ods_shop_ranking', COUNT(*), COUNT(*) - COUNT(DISTINCT rank_day, key_hash) FROM ods_shop_ranking
UNION ALL SELECT 'ods_image_recognition', COUNT(*), COUNT(*) - COUNT(DISTINCT sha256, model, prompt_sha256) FROM ods_image_recognition
UNION ALL SELECT 'dim_shop', COUNT(*), COUNT(*) - COUNT(DISTINCT shop_id) FROM dim_shop
UNION ALL SELECT 'dim_product', COUNT(*), COUNT(*) - COUNT(DISTINCT product_id) FROM dim_product
UNION ALL SELECT 'dim_sku', COUNT(*), COUNT(*) - COUNT(DISTINCT sku_id) FROM dim_sku
UNION ALL SELECT 'dim_image', COUNT(*), COUNT(*) - COUNT(DISTINCT sha256) FROM dim_image
UNION ALL SELECT 'dim_image_mechanism', COUNT(*), COUNT(*) - COUNT(DISTINCT sha256, seq) FROM dim_image_mechanism
UNION ALL SELECT 'dim_watch_item', COUNT(*), COUNT(*) - COUNT(DISTINCT watch_id) FROM dim_watch_item
UNION ALL SELECT 'dim_campaign', COUNT(*), COUNT(*) - COUNT(DISTINCT campaign_id) FROM dim_campaign
UNION ALL SELECT 'dim_campaign_product', COUNT(*), COUNT(*) - COUNT(DISTINCT campaign_id, product_id) FROM dim_campaign_product
UNION ALL SELECT 'dwd_item_capture', COUNT(*), COUNT(*) - COUNT(DISTINCT run_id, watch_id) FROM dwd_item_capture
UNION ALL SELECT 'dwd_sku_price', COUNT(*), COUNT(*) - COUNT(DISTINCT run_id, watch_id, sku_id) FROM dwd_sku_price
UNION ALL SELECT 'dwd_promo', COUNT(*), COUNT(*) - COUNT(DISTINCT run_id, watch_id, seq) FROM dwd_promo
UNION ALL SELECT 'dwd_image_occurrence', COUNT(*), COUNT(*) - COUNT(DISTINCT run_id, watch_id, seq) FROM dwd_image_occurrence
UNION ALL SELECT 'dwd_change_event', COUNT(*), COUNT(*) - COUNT(DISTINCT run_id, watch_id, change_type, subject) FROM dwd_change_event
UNION ALL SELECT 'ads_price_detail', COUNT(*), COUNT(*) - COUNT(DISTINCT run_id, watch_id, sku_id) FROM ads_price_detail
UNION ALL SELECT 'ads_change_alert', COUNT(*), COUNT(*) - COUNT(DISTINCT run_id, watch_id, change_type, subject) FROM ads_change_alert;

-- 3. 层间对账：ODS和DWD的采集记录一一对应，状态一致；ADS视图行数等于它底下的DWD表
SELECT
  (SELECT COUNT(*) FROM ods_item_capture o LEFT JOIN dwd_item_capture d USING (run_id, watch_id) WHERE d.run_id IS NULL) AS 只在ODS,
  (SELECT COUNT(*) FROM dwd_item_capture d LEFT JOIN ods_item_capture o USING (run_id, watch_id) WHERE o.run_id IS NULL) AS 只在DWD,
  (SELECT COUNT(*) FROM dwd_item_capture d JOIN ods_item_capture o USING (run_id, watch_id)
     WHERE d.status COLLATE utf8mb4_bin <> o.status OR d.product_id <> o.product_id) AS 状态或商品对不上,
  (SELECT COUNT(*) FROM ods_item_capture o LEFT JOIN ods_crawl_batch b USING (run_id) WHERE b.run_id IS NULL) AS 采集记录没有批次,
  (SELECT COUNT(*) FROM dwd_sku_price) - (SELECT COUNT(*) FROM ads_price_detail) AS 价格明细视图少的行,
  (SELECT COUNT(*) FROM dwd_change_event) - (SELECT COUNT(*) FROM ads_change_alert) AS 变化提醒视图少的行;

-- 4. 每条采集记录拆出来的规格、优惠、图片条数，等于ODS原文JSON里的条数（没采到的轮次原文里没有observation，三项都是0）
SELECT
  COUNT(*) AS 采集记录,
  SUM(o.n_sku <> COALESCE(s.n, 0)) AS 规格条数对不上,
  SUM(o.n_promo <> COALESCE(p.n, 0)) AS 优惠条数对不上,
  SUM(o.n_image <> COALESCE(i.n, 0)) AS 图片条数对不上
FROM (SELECT run_id, watch_id,
             COALESCE(JSON_LENGTH(record_json, '$.observation.skus'), 0) AS n_sku,
             COALESCE(JSON_LENGTH(record_json, '$.observation.promos'), 0) AS n_promo,
             COALESCE(JSON_LENGTH(record_json, '$.observation.images'), 0) AS n_image
      FROM ods_item_capture) o
LEFT JOIN (SELECT run_id, watch_id, COUNT(*) AS n FROM dwd_sku_price GROUP BY run_id, watch_id) s USING (run_id, watch_id)
LEFT JOIN (SELECT run_id, watch_id, COUNT(*) AS n FROM dwd_promo GROUP BY run_id, watch_id) p USING (run_id, watch_id)
LEFT JOIN (SELECT run_id, watch_id, COUNT(*) AS n FROM dwd_image_occurrence GROUP BY run_id, watch_id) i USING (run_id, watch_id);

-- 5. 引用完整：明细里的商品、规格、图片、店铺都能在维度表里找到，子表的商品和所属采集记录一致
SELECT
  (SELECT COUNT(*) FROM dwd_item_capture c LEFT JOIN dim_product p USING (product_id) WHERE p.product_id IS NULL) AS 商品不在维度表,
  (SELECT COUNT(*) FROM dwd_item_capture c LEFT JOIN dim_shop s USING (shop_id) WHERE c.shop_id IS NOT NULL AND s.shop_id IS NULL) AS 店铺不在维度表,
  (SELECT COUNT(*) FROM dwd_sku_price s LEFT JOIN dim_sku k USING (sku_id) WHERE k.sku_id IS NULL) AS 规格不在维度表,
  (SELECT COUNT(*) FROM dwd_sku_price s JOIN dim_sku k USING (sku_id) WHERE k.product_id <> s.product_id) AS 规格挂错商品,
  (SELECT COUNT(*) FROM dwd_image_occurrence i LEFT JOIN dim_image d USING (sha256) WHERE i.sha256 IS NOT NULL AND d.sha256 IS NULL) AS 图片不在维度表,
  (SELECT COUNT(*) FROM dwd_image_occurrence WHERE (status = 'ok') <> (sha256 IS NOT NULL)) AS 下载状态和哈希对不上,
  (SELECT COUNT(*) FROM dwd_sku_price s JOIN dwd_item_capture c USING (run_id, watch_id) WHERE s.product_id <> c.product_id)
  + (SELECT COUNT(*) FROM dwd_promo s JOIN dwd_item_capture c USING (run_id, watch_id) WHERE s.product_id <> c.product_id)
  + (SELECT COUNT(*) FROM dwd_image_occurrence s JOIN dwd_item_capture c USING (run_id, watch_id) WHERE s.product_id <> c.product_id) AS 子表商品和采集记录对不上,
  (SELECT COUNT(*) FROM dim_campaign_product cp LEFT JOIN dim_campaign c USING (campaign_id) WHERE c.campaign_id IS NULL) AS 活动商品找不到活动,
  (SELECT COUNT(*) FROM dim_image_mechanism m LEFT JOIN (SELECT DISTINCT sha256 FROM ods_image_recognition) r USING (sha256) WHERE r.sha256 IS NULL) AS 机制找不到识图原文;

-- 6. 字段取法
-- 6.1 北京日期和时段：批次号是这一轮开始的UTC时间，加8小时后，落在0:30、12:00、20:30起90分钟内算这个时段，否则算手动
WITH r AS (
  SELECT 'dwd_item_capture' AS 表名, run_id, bj_date, slot FROM dwd_item_capture
  UNION ALL SELECT 'dwd_sku_price', run_id, bj_date, slot FROM dwd_sku_price
  UNION ALL SELECT 'dwd_change_event', run_id, bj_date, slot FROM dwd_change_event
), t AS (
  SELECT r.*, CONVERT_TZ(STR_TO_DATE(run_id, '%Y%m%dT%H%i%sZ'), '+00:00', '+08:00') AS bj FROM r
), m AS (
  SELECT t.*, HOUR(bj) * 60 + MINUTE(bj) AS mins FROM t
)
SELECT 表名, COUNT(*) AS 行数, SUM(bj_date <> DATE(bj)) AS 日期对不上,
       SUM(slot COLLATE utf8mb4_bin <> CASE WHEN mins BETWEEN 30 AND 119 THEN '00:30'
                                             WHEN mins BETWEEN 720 AND 809 THEN '12:00'
                                             WHEN mins BETWEEN 1230 AND 1319 THEN '20:30' ELSE '手动' END) AS 时段对不上
FROM m GROUP BY 表名;

-- 6.2 has_price：优惠前和主显示价至少有一个金额才是1
SELECT COUNT(*) AS 规格价格行, SUM(has_price <> (price_fen IS NOT NULL OR sub_price_fen IS NOT NULL)) AS 有价标记对不上,
       SUM(has_price = 0) AS 这一轮没采到价的规格行
FROM dwd_sku_price;

-- 6.3 顺序号：每条采集记录里从1起连续，不缺号不重号
SELECT 'dwd_sku_price' AS 表名, SUM(NOT (lo = 1 AND hi = n AND dn = n)) AS 顺序号不连续的采集记录
FROM (SELECT MIN(seq) lo, MAX(seq) hi, COUNT(*) n, COUNT(DISTINCT seq) dn FROM dwd_sku_price GROUP BY run_id, watch_id) x
UNION ALL SELECT 'dwd_promo', SUM(NOT (lo = 1 AND hi = n AND dn = n))
FROM (SELECT MIN(seq) lo, MAX(seq) hi, COUNT(*) n, COUNT(DISTINCT seq) dn FROM dwd_promo GROUP BY run_id, watch_id) x
UNION ALL SELECT 'dwd_image_occurrence', SUM(NOT (lo = 1 AND hi = n AND dn = n))
FROM (SELECT MIN(seq) lo, MAX(seq) hi, COUNT(*) n, COUNT(DISTINCT seq) dn FROM dwd_image_occurrence GROUP BY run_id, watch_id) x;

-- 6.4 首图和四个图片指纹，从dwd_image_occurrence重算：
--     首图是轮播图里位置最靠前那张，没下载成功为空；指纹是这一角色全部图片哈希按顺序用逗号拼起来再取SHA-256，有一张没下载成功就为空
SELECT
  COUNT(*) AS 采集记录,
  SUM(NOT (c.cover_sha256 <=> (SELECT i.sha256 FROM dwd_image_occurrence i
                                WHERE i.run_id = c.run_id AND i.watch_id = c.watch_id AND i.role = 'gallery'
                                ORDER BY i.position, i.seq LIMIT 1))) AS 首图对不上,
  SUM(NOT (c.gallery_fingerprint <=> f.gallery)) AS 轮播图指纹对不上,
  SUM(NOT (c.sku_image_fingerprint <=> f.sku)) AS 规格图指纹对不上,
  SUM(NOT (c.detail_fingerprint <=> f.detail)) AS 详情图指纹对不上,
  SUM(NOT (c.banner_fingerprint <=> f.banner)) AS 横幅指纹对不上
FROM dwd_item_capture c
LEFT JOIN (
  SELECT run_id, watch_id,
    IF(SUM(role = 'gallery') > 0 AND SUM(role = 'gallery' AND sha256 IS NULL) = 0,
       SHA2(GROUP_CONCAT(IF(role = 'gallery', sha256, NULL) ORDER BY seq SEPARATOR ','), 256), NULL) AS gallery,
    IF(SUM(role = 'sku') > 0 AND SUM(role = 'sku' AND sha256 IS NULL) = 0,
       SHA2(GROUP_CONCAT(IF(role = 'sku', sha256, NULL) ORDER BY seq SEPARATOR ','), 256), NULL) AS sku,
    IF(SUM(role = 'detail') > 0 AND SUM(role = 'detail' AND sha256 IS NULL) = 0,
       SHA2(GROUP_CONCAT(IF(role = 'detail', sha256, NULL) ORDER BY seq SEPARATOR ','), 256), NULL) AS detail,
    IF(SUM(role = 'banner') > 0 AND SUM(role = 'banner' AND sha256 IS NULL) = 0,
       SHA2(GROUP_CONCAT(IF(role = 'banner', sha256, NULL) ORDER BY seq SEPARATOR ','), 256), NULL) AS banner
  FROM dwd_image_occurrence GROUP BY run_id, watch_id
) f USING (run_id, watch_id);

-- 7. 变化事件：按docs/warehouse-redesign-20261204.md第5节的规则，用SQL从DWD独立重算一遍，和dwd_change_event逐条比
--    重算条数应该等于库里条数，库里缺、库里多都应该是0
WITH base AS (
  SELECT run_id, watch_id, observed_at, parser_version, belt_end, promos_json, props_json, cover_sha256,
         gallery_fingerprint, sku_image_fingerprint, detail_fingerprint, banner_fingerprint,
         ROW_NUMBER() OVER (PARTITION BY watch_id ORDER BY observed_at) AS n
  FROM dwd_item_capture WHERE status IN ('complete', 'partial')
), ok AS (
  -- 每次成功采集之前，最近一次拿到首图、各角色指纹、参数的是第几次
  SELECT b.*,
    MAX(IF(cover_sha256 IS NOT NULL, n, NULL)) OVER w AS cover_n,
    MAX(IF(gallery_fingerprint IS NOT NULL, n, NULL)) OVER w AS gallery_n,
    MAX(IF(sku_image_fingerprint IS NOT NULL, n, NULL)) OVER w AS sku_n,
    MAX(IF(detail_fingerprint IS NOT NULL, n, NULL)) OVER w AS detail_n,
    MAX(IF(banner_fingerprint IS NOT NULL, n, NULL)) OVER w AS banner_n,
    MAX(IF(props_json IS NOT NULL, n, NULL)) OVER w AS props_n
  FROM base b
  WINDOW w AS (PARTITION BY watch_id ORDER BY n ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
), pair AS (
  -- 同一watch_id相邻两次成功采集
  SELECT c.watch_id, c.run_id, p.run_id AS prev_run_id, c.parser_version = p.parser_version AS same_pv,
         c.belt_end AS cur_belt, p.belt_end AS prev_belt
  FROM ok c JOIN ok p ON p.watch_id = c.watch_id AND p.n + 1 = c.n
), promo AS (
  SELECT o.run_id, o.watch_id, j.label
  FROM ok o, JSON_TABLE(o.promos_json, '$[*]' COLUMNS (label VARCHAR(255) PATH '$.label')) j
), prop AS (
  SELECT o.run_id, o.watch_id, j.title, j.val
  FROM ok o, JSON_TABLE(o.props_json, '$[*]' COLUMNS (title VARCHAR(255) PATH '$.title', val VARCHAR(1000) PATH '$.value')) j
), expect AS (
  -- 改价：两次都有价，优惠前或主显示价的金额、标签有一项变了
  SELECT pr.run_id, pr.watch_id, '改价' AS change_type, s.sku_id AS subject
  FROM pair pr
  JOIN dwd_sku_price s ON s.run_id = pr.run_id AND s.watch_id = pr.watch_id
  JOIN dwd_sku_price o ON o.run_id = pr.prev_run_id AND o.watch_id = pr.watch_id AND o.sku_id = s.sku_id
  WHERE s.has_price = 1 AND o.has_price = 1
    AND NOT (s.price_fen <=> o.price_fen AND s.sub_price_fen <=> o.sub_price_fen
             AND s.price_label COLLATE utf8mb4_bin <=> o.price_label
             AND s.sub_price_label COLLATE utf8mb4_bin <=> o.sub_price_label)
  UNION ALL
  -- 规格新增：这次有、上次没有
  SELECT pr.run_id, pr.watch_id, '规格新增', s.sku_id
  FROM pair pr JOIN dwd_sku_price s ON s.run_id = pr.run_id AND s.watch_id = pr.watch_id
  WHERE NOT EXISTS (SELECT 1 FROM dwd_sku_price o WHERE o.run_id = pr.prev_run_id AND o.watch_id = pr.watch_id AND o.sku_id = s.sku_id)
  UNION ALL
  -- 规格下架：前两次有，上次和这次都没有（决定D14）
  SELECT c.run_id, c.watch_id, '规格下架', s.sku_id
  FROM ok c
  JOIN ok p1 ON p1.watch_id = c.watch_id AND p1.n + 1 = c.n
  JOIN ok p2 ON p2.watch_id = c.watch_id AND p2.n + 2 = c.n
  JOIN dwd_sku_price s ON s.run_id = p2.run_id AND s.watch_id = c.watch_id
  WHERE NOT EXISTS (SELECT 1 FROM dwd_sku_price x
                    WHERE x.watch_id = c.watch_id AND x.sku_id = s.sku_id AND x.run_id IN (p1.run_id, c.run_id))
  UNION ALL
  -- 新优惠：识别规则版本相同，这次有、上次没有（优惠用promos_json里页面展示口径的文字）
  SELECT pr.run_id, pr.watch_id, '新优惠', a.label
  FROM pair pr JOIN promo a ON a.run_id = pr.run_id AND a.watch_id = pr.watch_id
  WHERE pr.same_pv AND NOT EXISTS (SELECT 1 FROM promo b WHERE b.run_id = pr.prev_run_id AND b.watch_id = pr.watch_id
                                                          AND b.label COLLATE utf8mb4_bin = a.label)
  UNION ALL
  -- 优惠结束：识别规则版本相同，上次有、这次没有
  SELECT pr.run_id, pr.watch_id, '优惠结束', b.label
  FROM pair pr JOIN promo b ON b.run_id = pr.prev_run_id AND b.watch_id = pr.watch_id
  WHERE pr.same_pv AND NOT EXISTS (SELECT 1 FROM promo a WHERE a.run_id = pr.run_id AND a.watch_id = pr.watch_id
                                                          AND a.label COLLATE utf8mb4_bin = b.label)
  UNION ALL
  -- 横幅结束时间：和上一次比变了，出现、消失也算
  SELECT run_id, watch_id, '横幅结束时间', 'belt_end' FROM pair WHERE NOT (cur_belt COLLATE utf8mb4_bin <=> prev_belt)
  UNION ALL
  -- 换主图：和上一次拿到首图的成功采集比
  SELECT c.run_id, c.watch_id, '换主图', 'cover' FROM ok c JOIN ok k ON k.watch_id = c.watch_id AND k.n = c.cover_n
  WHERE c.cover_sha256 IS NOT NULL AND c.cover_sha256 <> k.cover_sha256
  UNION ALL
  -- 换图：各角色和上一次拿到这一角色指纹的成功采集比
  SELECT c.run_id, c.watch_id, '换图', 'gallery' FROM ok c JOIN ok k ON k.watch_id = c.watch_id AND k.n = c.gallery_n
  WHERE c.gallery_fingerprint IS NOT NULL AND c.gallery_fingerprint <> k.gallery_fingerprint
  UNION ALL
  SELECT c.run_id, c.watch_id, '换图', 'sku' FROM ok c JOIN ok k ON k.watch_id = c.watch_id AND k.n = c.sku_n
  WHERE c.sku_image_fingerprint IS NOT NULL AND c.sku_image_fingerprint <> k.sku_image_fingerprint
  UNION ALL
  SELECT c.run_id, c.watch_id, '换图', 'detail' FROM ok c JOIN ok k ON k.watch_id = c.watch_id AND k.n = c.detail_n
  WHERE c.detail_fingerprint IS NOT NULL AND c.detail_fingerprint <> k.detail_fingerprint
  UNION ALL
  SELECT c.run_id, c.watch_id, '换图', 'banner' FROM ok c JOIN ok k ON k.watch_id = c.watch_id AND k.n = c.banner_n
  WHERE c.banner_fingerprint IS NOT NULL AND c.banner_fingerprint <> k.banner_fingerprint
  UNION ALL
  -- 参数变化：和上一次拿到参数的成功采集比，一项的值不同、新出现或消失都算
  SELECT run_id, watch_id, '参数变化', title FROM (
    SELECT c.run_id, c.watch_id, x.title, x.val, 'new' AS side
    FROM ok c JOIN prop x ON x.run_id = c.run_id AND x.watch_id = c.watch_id
    WHERE c.props_n IS NOT NULL
    UNION ALL
    SELECT c.run_id, c.watch_id, x.title, x.val, 'old'
    FROM ok c JOIN ok k ON k.watch_id = c.watch_id AND k.n = c.props_n
    JOIN prop x ON x.run_id = k.run_id AND x.watch_id = k.watch_id
    WHERE c.props_json IS NOT NULL
  ) t
  GROUP BY run_id, watch_id, title
  HAVING NOT (SUM(side = 'new') = 1 AND SUM(side = 'old') = 1
              AND MIN(val COLLATE utf8mb4_bin) = MAX(val COLLATE utf8mb4_bin))
), cmp AS (
  SELECT change_type, run_id, watch_id, subject, MAX(in_x) AS in_x, MAX(in_e) AS in_e
  FROM (SELECT change_type, run_id, watch_id, subject, 1 AS in_x, 0 AS in_e FROM expect
        UNION ALL SELECT change_type, run_id, watch_id, subject, 0, 1 FROM dwd_change_event) u
  GROUP BY change_type, run_id, watch_id, subject
)
SELECT change_type AS 变化类型, SUM(in_x) AS 重算条数, SUM(in_e) AS 库里条数,
       SUM(in_x = 1 AND in_e = 0) AS 库里缺, SUM(in_e = 1 AND in_x = 0) AS 库里多,
       SUBSTRING_INDEX(GROUP_CONCAT(IF(in_x = in_e, NULL, CONCAT(run_id, ' ', watch_id, ' ', subject)) SEPARATOR ' | '),
                       ' | ', 3) AS 对不上的样例
FROM cmp GROUP BY change_type ORDER BY 库里条数 DESC;

-- 8. 变化事件的其余字段：上一次采集是不是相邻的那次成功采集，改价的差额和主显示价标记算得对不对
WITH base AS (
  SELECT run_id, watch_id, ROW_NUMBER() OVER (PARTITION BY watch_id ORDER BY observed_at) AS n
  FROM dwd_item_capture WHERE status IN ('complete', 'partial')
)
SELECT
  COUNT(*) AS 变化事件,
  SUM(c.run_id IS NULL) AS 不在成功采集上,
  SUM(NOT (e.prev_run_id <=> p.run_id)) AS 上一次采集对不上,
  SUM(e.change_type = '改价' AND NOT (e.diff_fen <=> CASE
        WHEN o.sub_price_fen IS NOT NULL AND s.sub_price_fen IS NOT NULL AND o.sub_price_fen <> s.sub_price_fen
          THEN s.sub_price_fen - o.sub_price_fen
        WHEN o.price_fen IS NOT NULL AND s.price_fen IS NOT NULL THEN s.price_fen - o.price_fen END)) AS 改价差额对不上,
  SUM(e.change_type = '改价' AND NOT (e.display_changed <=> CASE
        WHEN o.sub_price_fen IS NOT NULL AND s.sub_price_fen IS NOT NULL
          THEN (o.sub_price_fen <> s.sub_price_fen OR NOT (o.sub_price_label COLLATE utf8mb4_bin <=> s.sub_price_label))
        ELSE 0 END)) AS 主显示价标记对不上,
  SUM(e.change_type <> '改价' AND (e.diff_fen IS NOT NULL OR e.display_changed IS NOT NULL)) AS 非改价带了差额
FROM dwd_change_event e
LEFT JOIN base c ON c.run_id = e.run_id AND c.watch_id = e.watch_id
LEFT JOIN base p ON p.watch_id = e.watch_id AND p.n + 1 = c.n
LEFT JOIN dwd_sku_price s ON e.change_type = '改价' AND s.run_id = e.run_id AND s.watch_id = e.watch_id AND s.sku_id = e.subject
LEFT JOIN dwd_sku_price o ON e.change_type = '改价' AND o.run_id = e.prev_run_id AND o.watch_id = e.watch_id AND o.sku_id = e.subject;

-- 9. 抽查：每张表看几行。526498885740是OLAY水光小白瓶，换成别的商品编号即可

-- 一次采集一行：每轮采到没有、首屏大字价格、首图、优惠和参数
SELECT run_id, watch_id, bj_date, slot, status, agent, price_label, price_fen, extra_price_label, extra_price_fen,
       parser_version, LEFT(cover_sha256, 12) AS cover, LEFT(gallery_fingerprint, 12) AS gallery_fp, promos_json, props_json
FROM dwd_item_capture WHERE product_id = '526498885740' ORDER BY observed_at DESC LIMIT 10;

-- 一次采集×一个规格：标签照抄页面；has_price为0是这一轮没采到价格
SELECT bj_date, slot, seq, sku_id, sku_name, price_label, price_fen, sub_price_label, sub_price_fen, has_price, stock_text
FROM dwd_sku_price WHERE product_id = '526498885740' ORDER BY observed_at DESC, seq LIMIT 20;

-- 一次采集×一条优惠
SELECT run_id, seq, source_type, group_title, promo_text, raw_text, state, sku_scope
FROM dwd_promo WHERE product_id = '526498885740' ORDER BY run_id DESC, seq LIMIT 20;

-- 一次采集×一张图
SELECT run_id, seq, role, position, sku_id, note, status, LEFT(sha256, 12) AS sha
FROM dwd_image_occurrence WHERE product_id = '526498885740' ORDER BY run_id DESC, seq LIMIT 20;

-- 一张图×识别出的一条机制
SELECT LEFT(sha256, 12) AS sha, seq, source, review_verdict, mech_type, evidence_text, amount_yuan, threshold_yuan
FROM dim_image_mechanism ORDER BY sha256, seq LIMIT 20;

-- 一次变化：这个商品最近的变化提醒
SELECT bj_date, slot, change_type, subject, sku_name, before_value, after_value, diff_fen, display_changed, prev_observed_at
FROM ads_change_alert WHERE product_id = '526498885740' ORDER BY observed_at DESC LIMIT 20;
