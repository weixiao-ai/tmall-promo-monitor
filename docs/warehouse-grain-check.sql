-- 竞品活动监测：DWD、DWS、ADS粒度核对和查数示例。库建好、入库后在RDS上执行。
USE tmall_promo_monitor;

-- 1. 粒度核对：每张表的行数应该等于粒度键去重后的个数，不相等说明粒度键有重复
SELECT 'dwd_item_capture' AS 表名, COUNT(*) AS 行数, COUNT(DISTINCT run_id, watch_id) AS 粒度键数 FROM dwd_item_capture
UNION ALL SELECT 'dwd_sku_price', COUNT(*), COUNT(DISTINCT run_id, watch_id, sku_id) FROM dwd_sku_price
UNION ALL SELECT 'dwd_promo', COUNT(*), COUNT(DISTINCT run_id, watch_id, seq) FROM dwd_promo
UNION ALL SELECT 'dwd_coupon_row', COUNT(*), COUNT(DISTINCT run_id, watch_id, row_label, seq) FROM dwd_coupon_row
UNION ALL SELECT 'dwd_image_occurrence', COUNT(*), COUNT(DISTINCT run_id, watch_id, seq) FROM dwd_image_occurrence
UNION ALL SELECT 'dwd_image_set', COUNT(*), COUNT(DISTINCT run_id, watch_id, role) FROM dwd_image_set
UNION ALL SELECT 'dwd_product_prop', COUNT(*), COUNT(DISTINCT run_id, watch_id, seq) FROM dwd_product_prop
UNION ALL SELECT 'dwd_image_mechanism', COUNT(*), COUNT(DISTINCT sha256, seq) FROM dwd_image_mechanism
UNION ALL SELECT 'dws_sku_price_slot', COUNT(*), COUNT(DISTINCT sku_id, bj_date, slot) FROM dws_sku_price_slot
UNION ALL SELECT 'dws_capture_pair', COUNT(*), COUNT(DISTINCT run_id, watch_id) FROM dws_capture_pair
UNION ALL SELECT 'dws_promo_period', COUNT(*), COUNT(DISTINCT product_id, promo_text) FROM dws_promo_period
UNION ALL SELECT 'dws_image_set_version', COUNT(*), COUNT(DISTINCT run_id, watch_id, role) FROM dws_image_set_version
UNION ALL SELECT 'ads_price_detail', COUNT(*), COUNT(DISTINCT run_id, watch_id, sku_id) FROM ads_price_detail
UNION ALL SELECT 'ads_change_alert', COUNT(*), COUNT(DISTINCT product_id, observed_at, change_type, subject) FROM ads_change_alert
UNION ALL SELECT 'ads_product_timeline', COUNT(*), COUNT(DISTINCT sku_id, bj_date, slot) FROM ads_product_timeline;

-- 2. 每张表看几行。示例商品526498885740是OLAY水光小白瓶，换成别的商品编号即可

-- 一次采集一行：这个商品每轮采到没有、首屏大字价格
SELECT run_id, watch_id, bj_date, slot, status, agent, price_label, price_fen, extra_price_label, extra_price_fen, parser_version
FROM dwd_item_capture WHERE product_id = '526498885740' ORDER BY observed_at DESC LIMIT 10;

-- 一次采集×一个规格：每个规格的价格，标签照抄页面
SELECT run_id, sku_id, sku_name, price_label, price_fen, sub_price_label, sub_price_fen, stock_text
FROM dwd_sku_price WHERE product_id = '526498885740' ORDER BY run_id DESC, sku_id LIMIT 20;

-- 一次采集×一条优惠
SELECT run_id, seq, source_type, group_title, promo_text, raw_text, state, sku_scope
FROM dwd_promo WHERE product_id = '526498885740' ORDER BY run_id DESC, seq LIMIT 20;

-- 一次采集×已享受或可再享×行内第几项
SELECT run_id, row_label, seq, item_text
FROM dwd_coupon_row WHERE product_id = '526498885740' ORDER BY run_id DESC, row_label, seq LIMIT 20;

-- 一次采集×一张图
SELECT run_id, seq, role, position, sku_id, note, LEFT(sha256, 12) AS sha
FROM dwd_image_occurrence WHERE product_id = '526498885740' ORDER BY run_id DESC, seq LIMIT 20;

-- 一次采集×图片角色：整组图的指纹
SELECT run_id, role, image_count, LEFT(fingerprint, 12) AS fp
FROM dwd_image_set WHERE product_id = '526498885740' ORDER BY run_id DESC, role LIMIT 20;

-- 一次采集×一项参数
SELECT run_id, seq, prop_name, prop_value
FROM dwd_product_prop WHERE product_id = '526498885740' ORDER BY run_id DESC, seq LIMIT 20;

-- 一张图×识别出的一条机制
SELECT LEFT(sha256, 12) AS sha, seq, source, review_verdict, mech_type, evidence_text, amount_yuan, threshold_yuan
FROM dwd_image_mechanism ORDER BY sha256, seq LIMIT 20;

-- 规格×北京日期×时段：每个时段一条价格
SELECT bj_date, slot, sku_id, sku_name, price_label, price_fen, sub_price_label, sub_price_fen
FROM dws_sku_price_slot WHERE product_id = '526498885740' ORDER BY bj_date DESC, slot, sku_id LIMIT 30;

-- 一次成功采集：前一次、前两次是哪轮
SELECT run_id, watch_id, observed_at, prev_run_id, prev_observed_at, prev2_run_id
FROM dws_capture_pair WHERE product_id = '526498885740' ORDER BY observed_at DESC LIMIT 10;

-- 商品×优惠文字：第一次、最后一次看到
SELECT promo_text, first_seen_at, last_seen_at, seen_times
FROM dws_promo_period WHERE product_id = '526498885740' ORDER BY first_seen_at;

-- 一次成功采集×图片角色：和前一次比换没换图
SELECT run_id, role, observed_at, image_count, fingerprint <> prev_fingerprint AS 换图
FROM dws_image_set_version WHERE product_id = '526498885740' ORDER BY observed_at DESC, role LIMIT 20;

-- 一次采集×一个规格：每日价格明细（对应Excel）
SELECT bj_date, slot, shop_name, title, sku_name, price_label, price_fen, sub_price_label, sub_price_fen, promos
FROM ads_price_detail WHERE product_id = '526498885740' ORDER BY observed_at DESC, sku_id LIMIT 20;

-- 一次变化：最近7天全部商品的变化提醒
SELECT product_id, prev_observed_at, observed_at, change_type, subject, before_value, after_value
FROM ads_change_alert WHERE observed_at >= NOW() - INTERVAL 7 DAY ORDER BY observed_at DESC, product_id;

-- 规格×北京日期×时段：单品时间线
SELECT bj_date, slot, sku_name, price_label, price_fen, sub_price_label, sub_price_fen, promos
FROM ads_product_timeline WHERE product_id = '526498885740' ORDER BY bj_date, slot, sku_id;
