-- 竞品活动监测的MySQL分层表，设计见docs/data-model-draft-20261113.md第10节。
-- 时间都是UTC，北京日期和时段另存。金额按分存整数。语句之间只用分号分隔，collector/warehouse.py逐条执行。

-- ODS：原样落库，只追加

CREATE TABLE IF NOT EXISTS ods_crawl_batch (
  run_id VARCHAR(20) PRIMARY KEY,
  source VARCHAR(32),
  agent VARCHAR(20),
  started_at DATETIME(3),
  ended_at DATETIME(3),
  stopped VARCHAR(32),
  stopped_at VARCHAR(16),
  raw_json JSON NOT NULL,
  loaded_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
) DEFAULT CHARSET=utf8mb4 COMMENT='一轮采集，raw_json是整份batch.json';

CREATE TABLE IF NOT EXISTS ods_item_capture (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  product_id VARCHAR(20) NOT NULL,
  status VARCHAR(32) NOT NULL,
  login_state VARCHAR(32),
  collector VARCHAR(32),
  started_at DATETIME(3),
  observed_at DATETIME(3),
  ended_at DATETIME(3),
  page_seconds DECIMAL(8,2),
  image_seconds DECIMAL(8,2),
  images_failed INT,
  screenshot_path VARCHAR(255),
  verify_note VARCHAR(800),
  record_json JSON NOT NULL,
  components_json JSON,
  loaded_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (run_id, watch_id),
  KEY idx_product (product_id, observed_at)
) DEFAULT CHARSET=utf8mb4 COMMENT='一个商品在一轮里的采集记录，record_json是整份observation.json，components_json是首屏组件原文';

CREATE TABLE IF NOT EXISTS ods_shop_ranking (
  rank_day DATE NOT NULL,
  key_hash CHAR(12) NOT NULL,
  shop_key VARCHAR(255) NOT NULL,
  status VARCHAR(32) NOT NULL,
  read_at DATETIME(3),
  raw_json JSON NOT NULL,
  loaded_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (rank_day, key_hash)
) DEFAULT CHARSET=utf8mb4 COMMENT='一家店一天的销量榜，shop_key是店铺域名|店内搜索词';

CREATE TABLE IF NOT EXISTS ods_image_recognition (
  sha256 CHAR(64) NOT NULL,
  model VARCHAR(64) NOT NULL,
  prompt_sha256 CHAR(64) NOT NULL,
  status VARCHAR(16),
  started_at DATETIME(3),
  finished_at DATETIME(3),
  returned_model VARCHAR(64),
  cost_cny DECIMAL(14,7),
  raw_json JSON NOT NULL,
  loaded_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (sha256, model, prompt_sha256)
) DEFAULT CHARSET=utf8mb4 COMMENT='一张图被一个模型识别一次';

-- DIM：维度，放当前值

CREATE TABLE IF NOT EXISTS dim_shop (
  shop_id VARCHAR(20) PRIMARY KEY,
  seller_id VARCHAR(20),
  shop_name VARCHAR(128),
  seller_type VARCHAR(8),
  first_seen_at DATETIME(3),
  last_seen_at DATETIME(3)
) DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS dim_product (
  product_id VARCHAR(20) PRIMARY KEY,
  shop_id VARCHAR(20),
  title VARCHAR(255),
  first_seen_at DATETIME(3),
  last_seen_at DATETIME(3)
) DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS dim_sku (
  sku_id VARCHAR(20) PRIMARY KEY,
  product_id VARCHAR(20) NOT NULL,
  sku_name VARCHAR(255),
  prop_path VARCHAR(255),
  first_seen_at DATETIME(3),
  last_seen_at DATETIME(3),
  KEY idx_product (product_id)
) DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS dim_image (
  sha256 CHAR(64) PRIMARY KEY,
  server_path VARCHAR(255) NOT NULL,
  byte_size INT,
  width INT,
  height INT,
  format VARCHAR(16),
  first_seen_at DATETIME(3)
) DEFAULT CHARSET=utf8mb4 COMMENT='图片文件在服务器results/下的相对路径';

CREATE TABLE IF NOT EXISTS dim_watch_item (
  watch_id VARCHAR(16) PRIMARY KEY,
  product_id VARCHAR(20) NOT NULL,
  source_url TEXT NOT NULL,
  shop_hint VARCHAR(128),
  category_hint VARCHAR(128),
  paused TINYINT NOT NULL,
  group_name VARCHAR(64),
  main_sku_id VARCHAR(20)
) DEFAULT CHARSET=utf8mb4 COMMENT='商品登记表watchlist.csv加paused.json、meta.json，每次入库整份同步';

CREATE TABLE IF NOT EXISTS dim_campaign (
  campaign_id VARCHAR(32) PRIMARY KEY,
  name VARCHAR(128) NOT NULL,
  brand VARCHAR(64),
  start_date DATE NOT NULL,
  end_date DATE NOT NULL,
  phases_json JSON,
  shops_json JSON
) DEFAULT CHARSET=utf8mb4 COMMENT='监测活动，来自campaigns.json，每次入库整份同步';

CREATE TABLE IF NOT EXISTS dim_campaign_product (
  campaign_id VARCHAR(32) NOT NULL,
  product_id VARCHAR(20) NOT NULL,
  source VARCHAR(8) NOT NULL COMMENT '指定商品／店铺榜单',
  source_url TEXT,
  shop_key VARCHAR(255),
  first_day DATE,
  best_rank INT,
  excluded TINYINT NOT NULL,
  PRIMARY KEY (campaign_id, product_id)
) DEFAULT CHARSET=utf8mb4;

-- DWD：清洗后的明细，由ODS算出，同一条采集记录重导时先删后插

CREATE TABLE IF NOT EXISTS dwd_item_capture (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  product_id VARCHAR(20) NOT NULL,
  shop_id VARCHAR(20),
  status VARCHAR(32) NOT NULL,
  agent VARCHAR(20),
  observed_at DATETIME(3),
  bj_date DATE NOT NULL COMMENT '这一轮开始时的北京日期',
  slot VARCHAR(8) NOT NULL COMMENT '00:30／12:00／20:30／手动',
  title VARCHAR(255),
  sales_text VARCHAR(64),
  price_label VARCHAR(32),
  price_fen INT,
  price_qualifier VARCHAR(8),
  extra_price_label VARCHAR(32),
  extra_price_fen INT,
  extra_price_qualifier VARCHAR(8),
  rank_name VARCHAR(64),
  rank_type VARCHAR(32),
  rank_number INT,
  belt_start VARCHAR(32),
  belt_end VARCHAR(32),
  detail_image_total INT,
  dom_check_match TINYINT,
  parser_version INT,
  screenshot_path VARCHAR(255),
  PRIMARY KEY (run_id, watch_id),
  KEY idx_product (product_id, observed_at)
) DEFAULT CHARSET=utf8mb4 COMMENT='一次商品采集，没采到的轮次也有一行，只有状态';

CREATE TABLE IF NOT EXISTS dwd_sku_price (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  sku_id VARCHAR(20) NOT NULL,
  product_id VARCHAR(20) NOT NULL,
  sku_name VARCHAR(255),
  price_label VARCHAR(32),
  price_fen INT,
  price_qualifier VARCHAR(8),
  sub_price_label VARCHAR(32),
  sub_price_fen INT,
  sub_price_qualifier VARCHAR(8),
  stock_text VARCHAR(64),
  buy_limit VARCHAR(16),
  PRIMARY KEY (run_id, watch_id, sku_id),
  KEY idx_sku (sku_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='价格标签照抄页面，如优惠前、平台加补后';

CREATE TABLE IF NOT EXISTS dwd_promo (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  seq INT NOT NULL,
  product_id VARCHAR(20) NOT NULL,
  source_type VARCHAR(64),
  group_title VARCHAR(32),
  promo_text VARCHAR(255) NOT NULL COMMENT '去掉末尾剩余时间后的优惠名',
  raw_text VARCHAR(255) NOT NULL,
  sku_scope VARCHAR(16),
  state VARCHAR(16),
  included_in_price VARCHAR(8),
  account_specific TINYINT,
  PRIMARY KEY (run_id, watch_id, seq),
  KEY idx_product (product_id)
) DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS dwd_coupon_row (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  row_label VARCHAR(16) NOT NULL COMMENT '已享受／可再享',
  seq INT NOT NULL,
  product_id VARCHAR(20) NOT NULL,
  item_text VARCHAR(255) NOT NULL,
  PRIMARY KEY (run_id, watch_id, row_label, seq)
) DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS dwd_image_occurrence (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  seq INT NOT NULL COMMENT '这次采集里图片的先后顺序',
  product_id VARCHAR(20) NOT NULL,
  role VARCHAR(16) NOT NULL COMMENT 'gallery主图／sku规格图／detail详情图／banner活动横幅',
  position INT,
  sku_id VARCHAR(20),
  note VARCHAR(32),
  sha256 CHAR(64),
  source_url TEXT,
  status VARCHAR(16),
  downloaded_at DATETIME(3),
  PRIMARY KEY (run_id, watch_id, seq),
  KEY idx_sha (sha256)
) DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS dwd_image_set (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  role VARCHAR(16) NOT NULL,
  product_id VARCHAR(20) NOT NULL,
  image_count INT NOT NULL,
  fingerprint CHAR(64) NOT NULL COMMENT '这一角色全部图片按顺序拼起来的SHA-256',
  PRIMARY KEY (run_id, watch_id, role)
) DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS dwd_product_prop (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  seq INT NOT NULL,
  product_id VARCHAR(20) NOT NULL,
  prop_name VARCHAR(128) NOT NULL,
  prop_value VARCHAR(1000),
  PRIMARY KEY (run_id, watch_id, seq)
) DEFAULT CHARSET=utf8mb4 COMMENT='详情页参数信息，如功效、备案号';

CREATE TABLE IF NOT EXISTS dwd_image_mechanism (
  sha256 CHAR(64) NOT NULL,
  seq INT NOT NULL,
  source VARCHAR(8) NOT NULL COMMENT '模型／人工审核',
  model VARCHAR(64),
  review_verdict VARCHAR(16),
  mech_type VARCHAR(32),
  evidence_text VARCHAR(500),
  amount_yuan VARCHAR(32),
  threshold_yuan VARCHAR(32),
  quantity VARCHAR(255),
  gifts_json JSON,
  applicable_spec VARCHAR(255),
  conditions_json JSON,
  PRIMARY KEY (sha256, seq)
) DEFAULT CHARSET=utf8mb4 COMMENT='审核过的用审核结果，没审的用模型结果';

-- DWS：视图

CREATE OR REPLACE VIEW dws_sku_price_slot AS
SELECT product_id, sku_id, bj_date, slot, run_id, watch_id, observed_at, sku_name,
       price_label, price_fen, sub_price_label, sub_price_fen
FROM (
  SELECT s.product_id, s.sku_id, c.bj_date, c.slot, s.run_id, s.watch_id, c.observed_at, s.sku_name,
         s.price_label, s.price_fen, s.sub_price_label, s.sub_price_fen,
         ROW_NUMBER() OVER (PARTITION BY s.sku_id, c.bj_date, c.slot ORDER BY c.observed_at DESC) AS rn
  FROM dwd_sku_price s
  JOIN dwd_item_capture c ON c.run_id = s.run_id AND c.watch_id = s.watch_id
  WHERE c.status IN ('complete', 'partial')
) t
WHERE rn = 1;

CREATE OR REPLACE VIEW dws_promo_period AS
SELECT p.product_id, p.promo_text, MIN(c.observed_at) AS first_seen_at, MAX(c.observed_at) AS last_seen_at,
       COUNT(DISTINCT p.run_id, p.watch_id) AS seen_times
FROM dwd_promo p
JOIN dwd_item_capture c ON c.run_id = p.run_id AND c.watch_id = p.watch_id
GROUP BY p.product_id, p.promo_text;

CREATE OR REPLACE VIEW dws_image_set_version AS
SELECT i.product_id, i.role, i.run_id, i.watch_id, c.observed_at, i.image_count, i.fingerprint,
       LAG(i.fingerprint) OVER (PARTITION BY i.product_id, i.role ORDER BY c.observed_at) AS prev_fingerprint,
       LAG(c.observed_at) OVER (PARTITION BY i.product_id, i.role ORDER BY c.observed_at) AS prev_observed_at
FROM dwd_image_set i
JOIN dwd_item_capture c ON c.run_id = i.run_id AND c.watch_id = i.watch_id
WHERE c.status IN ('complete', 'partial');

-- ADS：视图

CREATE OR REPLACE VIEW ads_price_detail AS
SELECT c.bj_date, c.slot, c.observed_at, c.run_id, c.watch_id, sh.shop_name, c.product_id, c.title,
       s.sku_id, s.sku_name, s.price_label, s.price_fen, s.sub_price_label, s.sub_price_fen, s.stock_text,
       c.price_label AS page_price_label, c.price_fen AS page_price_fen,
       c.extra_price_label AS page_extra_price_label, c.extra_price_fen AS page_extra_price_fen,
       (SELECT JSON_ARRAYAGG(JSON_OBJECT('text', p.promo_text, 'state', p.state, 'scope', p.sku_scope))
          FROM dwd_promo p WHERE p.run_id = c.run_id AND p.watch_id = c.watch_id) AS promos,
       (SELECT i.sha256 FROM dwd_image_occurrence i
          WHERE i.run_id = c.run_id AND i.watch_id = c.watch_id AND i.role = 'sku' AND i.sku_id = s.sku_id
          ORDER BY i.seq LIMIT 1) AS sku_image_sha256,
       c.screenshot_path
FROM dwd_sku_price s
JOIN dwd_item_capture c ON c.run_id = s.run_id AND c.watch_id = s.watch_id
LEFT JOIN dim_product dp ON dp.product_id = c.product_id
LEFT JOIN dim_shop sh ON sh.shop_id = COALESCE(c.shop_id, dp.shop_id);

-- 相邻两次成功采集（同一商品）的对照，变化提醒和时间线都从这里取前一次
CREATE OR REPLACE VIEW dws_capture_pair AS
SELECT run_id, watch_id, product_id, observed_at, parser_version,
       LAG(run_id) OVER w AS prev_run_id, LAG(watch_id) OVER w AS prev_watch_id,
       LAG(observed_at) OVER w AS prev_observed_at, LAG(parser_version) OVER w AS prev_parser_version,
       LAG(run_id, 2) OVER w AS prev2_run_id, LAG(watch_id, 2) OVER w AS prev2_watch_id
FROM dwd_item_capture
WHERE status IN ('complete', 'partial')
WINDOW w AS (PARTITION BY product_id ORDER BY observed_at);

CREATE OR REPLACE VIEW ads_change_alert AS
SELECT q.product_id, q.prev_observed_at, q.observed_at, '改价' AS change_type, s.sku_id AS subject,
       CONCAT_WS(' ', o.price_label, o.price_fen, o.sub_price_label, o.sub_price_fen) AS before_value,
       CONCAT_WS(' ', s.price_label, s.price_fen, s.sub_price_label, s.sub_price_fen) AS after_value
FROM dws_capture_pair q
JOIN dwd_sku_price s ON s.run_id = q.run_id AND s.watch_id = q.watch_id
JOIN dwd_sku_price o ON o.run_id = q.prev_run_id AND o.watch_id = q.prev_watch_id AND o.sku_id = s.sku_id
-- 某一轮这个规格整个没采到价格，是没采到，不算改价
WHERE COALESCE(o.price_fen, o.sub_price_fen) IS NOT NULL AND COALESCE(s.price_fen, s.sub_price_fen) IS NOT NULL
  AND NOT (o.price_fen <=> s.price_fen AND o.sub_price_fen <=> s.sub_price_fen
           AND o.price_label <=> s.price_label AND o.sub_price_label <=> s.sub_price_label)
UNION ALL
-- 同一次采集里去掉剩余时间后可能有两条同名优惠，只报一次
SELECT DISTINCT q.product_id, q.prev_observed_at, q.observed_at, '新优惠', p.promo_text, NULL, p.promo_text
FROM dws_capture_pair q
JOIN dwd_promo p ON p.run_id = q.run_id AND p.watch_id = q.watch_id
WHERE q.prev_run_id IS NOT NULL AND q.parser_version <=> q.prev_parser_version
  AND NOT EXISTS (SELECT 1 FROM dwd_promo o WHERE o.run_id = q.prev_run_id AND o.watch_id = q.prev_watch_id
                  AND o.promo_text = p.promo_text)
UNION ALL
SELECT DISTINCT q.product_id, q.prev_observed_at, q.observed_at, '优惠结束', o.promo_text, o.promo_text, NULL
FROM dws_capture_pair q
JOIN dwd_promo o ON o.run_id = q.prev_run_id AND o.watch_id = q.prev_watch_id
WHERE q.parser_version <=> q.prev_parser_version
  AND NOT EXISTS (SELECT 1 FROM dwd_promo p WHERE p.run_id = q.run_id AND p.watch_id = q.watch_id
                  AND p.promo_text = o.promo_text)
UNION ALL
SELECT v.product_id, v.prev_observed_at, v.observed_at, '换图', v.role, v.prev_fingerprint, v.fingerprint
FROM dws_image_set_version v
WHERE v.prev_fingerprint IS NOT NULL AND v.prev_fingerprint <> v.fingerprint
UNION ALL
SELECT q.product_id, q.prev_observed_at, q.observed_at, '规格新增', s.sku_id, NULL, s.sku_name
FROM dws_capture_pair q
JOIN dwd_sku_price s ON s.run_id = q.run_id AND s.watch_id = q.watch_id
WHERE q.prev_run_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM dwd_sku_price o WHERE o.run_id = q.prev_run_id AND o.watch_id = q.prev_watch_id
                  AND o.sku_id = s.sku_id)
UNION ALL
-- 连续两次完整采集都没出现才算下架（决定D14）
SELECT q.product_id, q.prev_observed_at, q.observed_at, '规格下架', o.sku_id, o.sku_name, NULL
FROM dws_capture_pair q
JOIN dwd_sku_price o ON o.run_id = q.prev2_run_id AND o.watch_id = q.prev2_watch_id
WHERE NOT EXISTS (SELECT 1 FROM dwd_sku_price s WHERE s.run_id = q.prev_run_id AND s.watch_id = q.prev_watch_id
                  AND s.sku_id = o.sku_id)
  AND NOT EXISTS (SELECT 1 FROM dwd_sku_price s WHERE s.run_id = q.run_id AND s.watch_id = q.watch_id
                  AND s.sku_id = o.sku_id);

CREATE OR REPLACE VIEW ads_product_timeline AS
SELECT d.product_id, d.bj_date, d.slot, d.sku_id, d.sku_name, d.price_label, d.price_fen,
       d.sub_price_label, d.sub_price_fen,
       (SELECT JSON_ARRAYAGG(p.promo_text) FROM dwd_promo p
          WHERE p.run_id = d.run_id AND p.watch_id = d.watch_id) AS promos
FROM dws_sku_price_slot d;
