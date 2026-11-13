CREATE TABLE IF NOT EXISTS project_meta (
  `key` VARCHAR(64) PRIMARY KEY, `value` VARCHAR(255) NOT NULL
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS shops (
  id BIGINT PRIMARY KEY, platform VARCHAR(16) NOT NULL,
  platform_shop_id VARCHAR(64) NOT NULL, name VARCHAR(255) NOT NULL,
  UNIQUE KEY shop_identity(platform,platform_shop_id)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS products (
  id BIGINT PRIMARY KEY, shop_id BIGINT NOT NULL, platform_product_id VARCHAR(64) NOT NULL,
  UNIQUE KEY product_identity(shop_id,platform_product_id),
  FOREIGN KEY(shop_id) REFERENCES shops(id)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS variants (
  id BIGINT PRIMARY KEY, product_id BIGINT NOT NULL, platform_sku_id VARCHAR(64) NOT NULL,
  UNIQUE KEY variant_identity(product_id,platform_sku_id),
  UNIQUE KEY variant_product(id,product_id),
  FOREIGN KEY(product_id) REFERENCES products(id)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS snapshots (
  id BIGINT PRIMARY KEY, observation_id VARCHAR(192) NOT NULL UNIQUE,
  product_id BIGINT NOT NULL, variant_id BIGINT,
  observed_at VARCHAR(32) NOT NULL, source_url TEXT NOT NULL,
  entry_context VARCHAR(192) NOT NULL, browser_context TEXT NOT NULL,
  product_title TEXT NOT NULL, variant_name TEXT, currency VARCHAR(8) NOT NULL,
  before_price_fen BIGINT, displayed_price_fen BIGINT, displayed_price_label VARCHAR(64),
  estimated_coupon_price_fen BIGINT, activity_name TEXT, activity_evidence TEXT,
  status VARCHAR(16) NOT NULL, error TEXT, raw_json JSON NOT NULL,
  KEY snapshot_history(product_id,variant_id,entry_context,observed_at),
  FOREIGN KEY(product_id) REFERENCES products(id),
  FOREIGN KEY(variant_id,product_id) REFERENCES variants(id,product_id),
  CHECK(before_price_fen >= 0), CHECK(displayed_price_fen >= 0),
  CHECK(estimated_coupon_price_fen >= 0), CHECK(status IN ('ok','partial','failed'))
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS image_assets (
  id BIGINT PRIMARY KEY, url TEXT NOT NULL, url_sha256 CHAR(64) CHARACTER SET ascii NOT NULL UNIQUE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS snapshot_images (
  snapshot_id BIGINT NOT NULL, image_id BIGINT NOT NULL, `role` VARCHAR(32) NOT NULL,
  position INT NOT NULL, observed_text TEXT, text_method VARCHAR(16),
  PRIMARY KEY(snapshot_id,`role`,position),
  FOREIGN KEY(snapshot_id) REFERENCES snapshots(id),
  FOREIGN KEY(image_id) REFERENCES image_assets(id),
  CHECK(position > 0), CHECK(`role` IN ('sku_display','gallery','detail')),
  CHECK(text_method IN ('visual','ocr') OR text_method IS NULL)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS offers (
  id BIGINT PRIMARY KEY, snapshot_id BIGINT NOT NULL, label VARCHAR(255) NOT NULL,
  state VARCHAR(16) NOT NULL, amount_fen BIGINT, threshold_fen BIGINT,
  evidence TEXT NOT NULL, conditions_verified TINYINT NOT NULL,
  FOREIGN KEY(snapshot_id) REFERENCES snapshots(id),
  CHECK(state IN ('applied','available','unknown')),
  CHECK(amount_fen >= 0), CHECK(threshold_fen >= 0), CHECK(conditions_verified IN (0,1))
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS image_blobs (
  sha256 CHAR(64) CHARACTER SET ascii PRIMARY KEY, relative_path VARCHAR(255) NOT NULL UNIQUE,
  byte_size BIGINT NOT NULL, mime_type VARCHAR(64) NOT NULL, created_at VARCHAR(32) NOT NULL,
  CHECK(byte_size > 0)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS image_archive_attempts (
  id BIGINT PRIMARY KEY, snapshot_id BIGINT NOT NULL, `role` VARCHAR(32) NOT NULL,
  position INT NOT NULL, sha256 CHAR(64) CHARACTER SET ascii,
  status VARCHAR(16) NOT NULL, archived_at VARCHAR(32) NOT NULL,
  acquisition VARCHAR(32) NOT NULL, timing VARCHAR(16) NOT NULL,
  resolved_url TEXT, error TEXT,
  FOREIGN KEY(snapshot_id,`role`,position) REFERENCES snapshot_images(snapshot_id,`role`,position),
  FOREIGN KEY(sha256) REFERENCES image_blobs(sha256),
  KEY archive_snapshot(snapshot_id,`role`,position,id),
  CHECK(status IN ('ok','failed')), CHECK(acquisition IN ('http','browser_download')),
  CHECK(timing IN ('collection','backfill')),
  CHECK((status='ok' AND sha256 IS NOT NULL AND error IS NULL)
     OR (status='failed' AND sha256 IS NULL AND error IS NOT NULL))
) ENGINE=InnoDB;
