import json
from pathlib import Path

from app.database import now_iso, to_json


def ensure_schema(conn):
    from .operations_schema import ensure_schema as ensure_operations
    ensure_operations(conn)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS commerce_shops (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, platform TEXT NOT NULL,
            app_key_env TEXT NOT NULL, app_secret_env TEXT NOT NULL, session_env TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1, snapshot_id TEXT,
            last_sync_at TEXT, last_attempt_at TEXT, last_status TEXT NOT NULL DEFAULT 'not_connected',
            last_error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS commerce_inventory_snapshots (
            id TEXT PRIMARY KEY, shop_id TEXT NOT NULL REFERENCES commerce_shops(id),
            captured_at TEXT NOT NULL, item_count INTEGER NOT NULL, row_count INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS commerce_inventory_rows (
            snapshot_id TEXT NOT NULL REFERENCES commerce_inventory_snapshots(id),
            item_id TEXT NOT NULL, sku_id TEXT NOT NULL, title TEXT NOT NULL,
            outer_id TEXT NOT NULL, properties TEXT NOT NULL, quantity INTEGER,
            price TEXT, listing_status TEXT NOT NULL, level TEXT NOT NULL, modified TEXT NOT NULL,
            PRIMARY KEY(snapshot_id, item_id, sku_id)
        );
        CREATE TABLE IF NOT EXISTS commerce_competitors (
            id TEXT PRIMARY KEY, label TEXT NOT NULL, url TEXT NOT NULL UNIQUE,
            platform TEXT NOT NULL, sku_note TEXT NOT NULL DEFAULT '',
            reference_price TEXT, currency TEXT NOT NULL DEFAULT 'CNY',
            comparable INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS commerce_price_observations (
            id TEXT PRIMARY KEY, competitor_id TEXT NOT NULL REFERENCES commerce_competitors(id),
            run_id TEXT, checked_at TEXT NOT NULL, status TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '', price TEXT, low_price TEXT, high_price TEXT,
            currency TEXT NOT NULL DEFAULT '', price_type TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL, evidence_json TEXT NOT NULL DEFAULT '{}', note TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS commerce_price_history ON commerce_price_observations(competitor_id,checked_at DESC);
    """)
    # Additive upgrades preserve existing snapshots and observations.
    for table, column, definition in (
        ('commerce_shops', 'last_run_id', 'TEXT'),
        ('commerce_price_observations', 'sku_note', "TEXT NOT NULL DEFAULT ''"),
    ):
        columns = {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
        if column not in columns:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
    current = now_iso()
    manifest = json.loads(Path(__file__).with_name('manifest.json').read_text(encoding='utf-8'))
    conn.execute("""INSERT OR IGNORE INTO modules
        (id,name,version,enabled,status,capabilities_json,manifest_json,created_at,updated_at)
        VALUES ('commerce','电商运营','0.1.0',1,'configured',?,?,?,?)""",
        (to_json(manifest['provides']), to_json(manifest), current, current))
    for workflow_id, name in [('commerce-inventory-sync', '淘宝／天猫库存读取'), ('commerce-price-capture', '竞品公开价格采集')]:
        conn.execute("""INSERT OR IGNORE INTO workflows
            (id,name,description,definition_json,enabled,created_at,updated_at) VALUES (?,?,?,?,1,?,?)""",
            (workflow_id, name, manifest['description'], to_json({'steps': [{'module': 'commerce', 'capability': workflow_id}]}), current, current))
