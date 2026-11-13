PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS shops (
    id INTEGER PRIMARY KEY,
    platform TEXT NOT NULL,
    platform_shop_id TEXT NOT NULL,
    name TEXT NOT NULL,
    UNIQUE(platform, platform_shop_id)
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    platform_product_id TEXT NOT NULL,
    UNIQUE(shop_id, platform_product_id)
);
CREATE TABLE IF NOT EXISTS variants (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(id),
    platform_sku_id TEXT NOT NULL,
    UNIQUE(product_id, platform_sku_id),
    UNIQUE(id, product_id)
);
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY,
    observation_id TEXT NOT NULL UNIQUE,
    product_id INTEGER NOT NULL REFERENCES products(id),
    variant_id INTEGER,
    observed_at TEXT NOT NULL,
    source_url TEXT NOT NULL,
    entry_context TEXT NOT NULL,
    browser_context TEXT NOT NULL,
    product_title TEXT NOT NULL,
    variant_name TEXT,
    currency TEXT NOT NULL DEFAULT 'CNY',
    before_price_fen INTEGER CHECK(before_price_fen >= 0),
    displayed_price_fen INTEGER CHECK(displayed_price_fen >= 0),
    displayed_price_label TEXT,
    estimated_coupon_price_fen INTEGER CHECK(estimated_coupon_price_fen >= 0),
    activity_name TEXT,
    activity_evidence TEXT,
    status TEXT NOT NULL CHECK(status IN ('ok', 'partial', 'failed')),
    error TEXT,
    raw_json TEXT NOT NULL,
    FOREIGN KEY(variant_id, product_id) REFERENCES variants(id, product_id)
);
CREATE INDEX IF NOT EXISTS idx_snapshot_history
    ON snapshots(product_id, variant_id, entry_context, observed_at);
CREATE TABLE IF NOT EXISTS image_assets (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS snapshot_images (
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id),
    image_id INTEGER NOT NULL REFERENCES image_assets(id),
    role TEXT NOT NULL CHECK(role IN ('sku_display', 'gallery', 'detail')),
    position INTEGER NOT NULL CHECK(position > 0),
    observed_text TEXT,
    text_method TEXT CHECK(text_method IN ('visual', 'ocr') OR text_method IS NULL),
    PRIMARY KEY(snapshot_id, role, position)
);
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id),
    label TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('applied', 'available', 'unknown')),
    amount_fen INTEGER CHECK(amount_fen >= 0),
    threshold_fen INTEGER CHECK(threshold_fen >= 0),
    evidence TEXT NOT NULL,
    conditions_verified INTEGER NOT NULL CHECK(conditions_verified IN (0, 1))
);

CREATE VIEW IF NOT EXISTS snapshot_export AS
SELECT s.id AS snapshot_id, s.observation_id, sh.name AS shop_name,
       p.platform_product_id AS product_id, v.platform_sku_id AS sku_id,
       s.product_title, s.variant_name, s.observed_at, s.entry_context,
       s.before_price_fen / 100.0 AS before_price_yuan,
       s.displayed_price_fen / 100.0 AS displayed_price_yuan,
       s.displayed_price_label,
       s.estimated_coupon_price_fen / 100.0 AS estimated_coupon_price_yuan,
       s.activity_name, s.status, s.source_url,
       (SELECT a.url FROM snapshot_images si JOIN image_assets a ON a.id=si.image_id
        WHERE si.snapshot_id=s.id AND si.role='sku_display' AND si.position=1) AS sku_image_url
FROM snapshots s JOIN products p ON p.id=s.product_id
JOIN shops sh ON sh.id=p.shop_id LEFT JOIN variants v ON v.id=s.variant_id;

CREATE TABLE IF NOT EXISTS image_blobs (
    sha256 TEXT PRIMARY KEY CHECK(length(sha256) = 64),
    relative_path TEXT NOT NULL UNIQUE,
    byte_size INTEGER NOT NULL CHECK(byte_size > 0),
    mime_type TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS image_archive_attempts (
    id INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    position INTEGER NOT NULL,
    sha256 TEXT REFERENCES image_blobs(sha256),
    status TEXT NOT NULL CHECK(status IN ('ok', 'failed')),
    archived_at TEXT NOT NULL,
    acquisition TEXT NOT NULL CHECK(acquisition IN ('http', 'browser_download')),
    timing TEXT NOT NULL CHECK(timing IN ('collection', 'backfill')),
    resolved_url TEXT,
    error TEXT,
    CHECK((status='ok' AND sha256 IS NOT NULL AND error IS NULL)
       OR (status='failed' AND sha256 IS NULL AND error IS NOT NULL)),
    FOREIGN KEY(snapshot_id, role, position)
       REFERENCES snapshot_images(snapshot_id, role, position)
);
CREATE INDEX IF NOT EXISTS idx_archive_snapshot
    ON image_archive_attempts(snapshot_id, role, position, id);

CREATE VIEW IF NOT EXISTS archived_images AS
SELECT si.snapshot_id, si.role, si.position, a.url AS source_url,
       ar.sha256, b.relative_path, b.byte_size, b.mime_type,
       ar.archived_at, ar.acquisition, ar.timing,
       COALESCE(ar.status, 'pending') AS archive_status, ar.error
FROM snapshot_images si JOIN image_assets a ON a.id=si.image_id
LEFT JOIN image_archive_attempts ar ON ar.id=COALESCE(
    (SELECT MIN(x.id) FROM image_archive_attempts x
     WHERE x.snapshot_id=si.snapshot_id AND x.role=si.role AND x.position=si.position AND x.status='ok'),
    (SELECT MAX(x.id) FROM image_archive_attempts x
     WHERE x.snapshot_id=si.snapshot_id AND x.role=si.role AND x.position=si.position))
LEFT JOIN image_blobs b ON b.sha256=ar.sha256;
