from __future__ import annotations


def ensure_schema(conn):
    """Startup-only DDL; request handlers never implicitly commit transactions."""
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS personal_shop_products (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, sku TEXT NOT NULL UNIQUE COLLATE NOCASE,
            source_url TEXT NOT NULL DEFAULT '', supplier TEXT NOT NULL DEFAULT '',
            variant TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT '',
            material TEXT NOT NULL DEFAULT '', dimensions TEXT NOT NULL DEFAULT '',
            package_contents TEXT NOT NULL DEFAULT '', facts TEXT NOT NULL DEFAULT '',
            fulfillment TEXT NOT NULL DEFAULT 'undecided', lead_days INTEGER,
            after_sales TEXT NOT NULL DEFAULT '', material_permission TEXT NOT NULL DEFAULT 'unknown',
            purchase_price INTEGER, sale_price INTEGER, packaging_cost INTEGER, shipping_cost INTEGER,
            trial_budget INTEGER, status TEXT NOT NULL DEFAULT 'draft', revision INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS personal_shop_expenses (
            id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES personal_shop_products(id),
            category TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount >= 0), note TEXT NOT NULL DEFAULT '',
            spent_on TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS personal_shop_orders (
            id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES personal_shop_products(id),
            order_no TEXT NOT NULL UNIQUE COLLATE NOCASE, quantity INTEGER NOT NULL CHECK(quantity > 0),
            paid_amount INTEGER NOT NULL CHECK(paid_amount >= 0),
            refund_amount INTEGER NOT NULL DEFAULT 0 CHECK(refund_amount >= 0 AND refund_amount <= paid_amount),
            cost_amount INTEGER CHECK(cost_amount IS NULL OR cost_amount >= 0),
            status TEXT NOT NULL DEFAULT 'pending', issue TEXT NOT NULL DEFAULT 'none',
            note TEXT NOT NULL DEFAULT '', ordered_on TEXT NOT NULL, tracking_no TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'manual', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS personal_shop_drafts (
            id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES personal_shop_products(id),
            kind TEXT NOT NULL, mode TEXT NOT NULL, angle TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft',
            stale INTEGER NOT NULL DEFAULT 0, product_revision INTEGER NOT NULL,
            published_url TEXT NOT NULL DEFAULT '', model_name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS personal_shop_observations (
            id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES personal_shop_products(id),
            observed_on TEXT NOT NULL, impressions INTEGER, product_visits INTEGER,
            note TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'manual', created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS personal_shop_orders_product ON personal_shop_orders(product_id);
        CREATE INDEX IF NOT EXISTS personal_shop_expenses_product ON personal_shop_expenses(product_id);
        CREATE INDEX IF NOT EXISTS personal_shop_drafts_product ON personal_shop_drafts(product_id);
        CREATE INDEX IF NOT EXISTS personal_shop_observations_product ON personal_shop_observations(product_id);
    ''')
