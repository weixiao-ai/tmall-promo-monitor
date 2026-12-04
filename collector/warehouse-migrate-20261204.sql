-- 12-04精简（docs/warehouse-redesign-20261204.md）一次性迁移：删12-01版的派生表和视图，ODS不动。
-- 之后运行warehouse init建新表、warehouse load从ODS全量重算。
DROP VIEW IF EXISTS ads_change_alert, ads_product_timeline, ads_price_detail,
  dws_sku_price_slot, dws_promo_period, dws_image_set_version, dws_capture_pair;
DROP TABLE IF EXISTS dwd_coupon_row, dwd_image_set, dwd_product_prop, dwd_image_mechanism,
  dwd_item_capture, dwd_sku_price, dwd_promo, dwd_image_occurrence
