-- 竞品活动监测：DIM、DWD、ADS粒度核对和查数示例（12-04精简版，设计见docs/warehouse-redesign-20261204.md）。在RDS上执行。
USE tmall_promo_monitor;

-- 1. 粒度核对：每张表的行数应该等于粒度键去重后的个数，不相等说明粒度键有重复
SELECT 'dim_image_mechanism' AS 表名, COUNT(*) AS 行数, COUNT(DISTINCT sha256, seq) AS 粒度键数 FROM dim_image_mechanism
UNION ALL SELECT 'dwd_item_capture', COUNT(*), COUNT(DISTINCT run_id, watch_id) FROM dwd_item_capture
UNION ALL SELECT 'dwd_sku_price', COUNT(*), COUNT(DISTINCT run_id, watch_id, sku_id) FROM dwd_sku_price
UNION ALL SELECT 'dwd_promo', COUNT(*), COUNT(DISTINCT run_id, watch_id, seq) FROM dwd_promo
UNION ALL SELECT 'dwd_image_occurrence', COUNT(*), COUNT(DISTINCT run_id, watch_id, seq) FROM dwd_image_occurrence
UNION ALL SELECT 'dwd_change_event', COUNT(*), COUNT(DISTINCT run_id, watch_id, change_type, subject) FROM dwd_change_event
UNION ALL SELECT 'ads_price_detail', COUNT(*), COUNT(DISTINCT run_id, watch_id, sku_id) FROM ads_price_detail
UNION ALL SELECT 'ads_change_alert', COUNT(*), COUNT(DISTINCT run_id, watch_id, change_type, subject) FROM ads_change_alert;

-- 2. 每张表看几行。示例商品526498885740是OLAY水光小白瓶，换成别的商品编号即可

-- 一次采集一行：这个商品每轮采到没有、首屏大字价格、首图和参数
SELECT run_id, watch_id, bj_date, slot, status, agent, price_label, price_fen, extra_price_label, extra_price_fen,
       parser_version, LEFT(cover_sha256, 12) AS cover, LEFT(gallery_fingerprint, 12) AS gallery_fp, promos_json, props_json
FROM dwd_item_capture WHERE product_id = '526498885740' ORDER BY observed_at DESC LIMIT 10;

-- 一次采集×一个规格：每个规格的价格，标签照抄页面；has_price为0是这一轮没采到价格
SELECT bj_date, slot, sku_id, sku_name, price_label, price_fen, sub_price_label, sub_price_fen, has_price, stock_text
FROM dwd_sku_price WHERE product_id = '526498885740' ORDER BY observed_at DESC, sku_id LIMIT 20;

-- 一次采集×一条优惠
SELECT run_id, seq, source_type, group_title, promo_text, raw_text, state, sku_scope
FROM dwd_promo WHERE product_id = '526498885740' ORDER BY run_id DESC, seq LIMIT 20;

-- 一次采集×一张图
SELECT run_id, seq, role, position, sku_id, note, LEFT(sha256, 12) AS sha
FROM dwd_image_occurrence WHERE product_id = '526498885740' ORDER BY run_id DESC, seq LIMIT 20;

-- 一张图×识别出的一条机制
SELECT LEFT(sha256, 12) AS sha, seq, source, review_verdict, mech_type, evidence_text, amount_yuan, threshold_yuan
FROM dim_image_mechanism ORDER BY sha256, seq LIMIT 20;

-- 一次变化：各类变化有多少条
SELECT change_type, COUNT(*) AS 条数 FROM dwd_change_event GROUP BY change_type ORDER BY 条数 DESC;

-- 一次采集×一个规格：价格明细（对应Excel），按时段筛就是单品时间线
SELECT bj_date, slot, shop_name, title, sku_name, price_label, price_fen, sub_price_label, sub_price_fen, promos
FROM ads_price_detail WHERE product_id = '526498885740' ORDER BY observed_at DESC, sku_id LIMIT 20;

-- 一次变化：最近7天全部商品的变化提醒
SELECT bj_date, slot, shop_name, title, change_type, subject, sku_name, before_value, after_value, diff_fen
FROM ads_change_alert WHERE observed_at >= NOW() - INTERVAL 7 DAY ORDER BY observed_at DESC, product_id;
