-- 竞品活动监测的MySQL分层表，设计见docs/warehouse-redesign-20261204.md（取代data-model-draft第10节的DWD、DWS、ADS部分）。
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

CREATE TABLE IF NOT EXISTS dim_image_mechanism (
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
  cover_sha256 CHAR(64) COMMENT '轮播图第一张；没下载成功为空',
  gallery_fingerprint CHAR(64) COMMENT '各角色全部图片按顺序拼起来的SHA-256，有一张没下载成功就为空',
  sku_image_fingerprint CHAR(64),
  detail_fingerprint CHAR(64),
  banner_fingerprint CHAR(64),
  props_json JSON COMMENT '详情页参数信息；页面这次没下发为空',
  promos_json JSON COMMENT '页面展示口径的优惠：去掉剩余时间、横幅标题已在别的优惠里的不算',
  PRIMARY KEY (run_id, watch_id),
  KEY idx_product (product_id, observed_at)
) DEFAULT CHARSET=utf8mb4 COMMENT='一次商品采集，没采到的轮次也有一行，只有状态';

CREATE TABLE IF NOT EXISTS dwd_sku_price (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  sku_id VARCHAR(20) NOT NULL,
  seq SMALLINT NOT NULL COMMENT '页面上规格的顺序，从1起',
  product_id VARCHAR(20) NOT NULL,
  observed_at DATETIME(3),
  bj_date DATE NOT NULL,
  slot VARCHAR(8) NOT NULL,
  sku_name VARCHAR(255),
  price_label VARCHAR(32),
  price_fen INT,
  price_qualifier VARCHAR(8),
  sub_price_label VARCHAR(32),
  sub_price_fen INT,
  sub_price_qualifier VARCHAR(8),
  stock_text VARCHAR(64),
  buy_limit VARCHAR(16),
  has_price TINYINT NOT NULL COMMENT '优惠前和主显示价至少有一个；没有就是这一轮没采到，不算改价',
  PRIMARY KEY (run_id, watch_id, sku_id),
  KEY idx_sku (sku_id),
  KEY idx_product (product_id, bj_date)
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

CREATE TABLE IF NOT EXISTS dwd_change_event (
  run_id VARCHAR(20) NOT NULL,
  watch_id VARCHAR(16) NOT NULL,
  change_type VARCHAR(16) NOT NULL COMMENT '改价／新优惠／优惠结束／换主图／换图／参数变化／横幅结束时间／规格新增／规格下架',
  subject VARCHAR(255) NOT NULL COMMENT '规格ID、优惠文字、图片角色、参数名',
  product_id VARCHAR(20) NOT NULL,
  observed_at DATETIME(3),
  bj_date DATE NOT NULL,
  slot VARCHAR(8) NOT NULL,
  prev_run_id VARCHAR(20) NOT NULL,
  prev_observed_at DATETIME(3),
  before_value VARCHAR(1000),
  after_value VARCHAR(1000),
  diff_fen INT,
  display_changed TINYINT COMMENT '改价时主显示价的金额或标签变了',
  PRIMARY KEY (run_id, watch_id, change_type, subject),
  KEY idx_product (product_id, observed_at)
) DEFAULT CHARSET=utf8mb4 COMMENT='同一watch_id相邻两次成功采集的变化，由collector/warehouse.py的change_rows算出';

-- DWS：暂不建，复盘只有recap.py一个使用方

-- ADS：视图

CREATE OR REPLACE VIEW ads_price_detail AS
SELECT s.bj_date, s.slot, s.observed_at, s.run_id, s.watch_id, sh.shop_name, s.product_id, c.title,
       s.sku_id, s.sku_name, s.price_label, s.price_fen, s.sub_price_label, s.sub_price_fen, s.stock_text,
       c.price_label AS page_price_label, c.price_fen AS page_price_fen,
       c.extra_price_label AS page_extra_price_label, c.extra_price_fen AS page_extra_price_fen,
       c.promos_json AS promos,
       (SELECT i.sha256 FROM dwd_image_occurrence i
          WHERE i.run_id = s.run_id AND i.watch_id = s.watch_id AND i.role = 'sku' AND i.sku_id = s.sku_id
          ORDER BY i.seq LIMIT 1) AS sku_image_sha256,
       c.screenshot_path
FROM dwd_sku_price s
JOIN dwd_item_capture c ON c.run_id = s.run_id AND c.watch_id = s.watch_id
LEFT JOIN dim_product dp ON dp.product_id = s.product_id
LEFT JOIN dim_shop sh ON sh.shop_id = COALESCE(c.shop_id, dp.shop_id);

CREATE OR REPLACE VIEW ads_change_alert AS
SELECT e.bj_date, e.slot, e.observed_at, e.prev_observed_at, e.run_id, e.watch_id, sh.shop_name, e.product_id,
       p.title, e.change_type, e.subject, k.sku_name, e.before_value, e.after_value, e.diff_fen, e.display_changed
FROM dwd_change_event e
LEFT JOIN dim_product p ON p.product_id = e.product_id
LEFT JOIN dim_shop sh ON sh.shop_id = p.shop_id
LEFT JOIN dim_sku k ON k.sku_id = e.subject AND e.change_type IN ('改价', '规格新增', '规格下架');
