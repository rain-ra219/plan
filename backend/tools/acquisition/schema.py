from __future__ import annotations


def ensure_schema(conn):
    """Additive startup schema. Existing lead/customer rows are not rewritten."""
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS acquisition_contents (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
            target_customer TEXT NOT NULL DEFAULT '', product TEXT NOT NULL DEFAULT '',
            platform TEXT NOT NULL DEFAULT '', topic TEXT NOT NULL DEFAULT '',
            source_draft_id TEXT REFERENCES personal_shop_drafts(id),
            status TEXT NOT NULL DEFAULT 'draft', published_url TEXT NOT NULL DEFAULT '',
            revision INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS acquisition_lead_state (
            lead_id TEXT PRIMARY KEY REFERENCES leads(id),
            owner TEXT NOT NULL DEFAULT '', next_followup_at TEXT,
            source_content_id TEXT REFERENCES acquisition_contents(id),
            source_confirmation TEXT NOT NULL DEFAULT 'unknown', source_note TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '', priority TEXT NOT NULL DEFAULT 'unknown',
            validity TEXT NOT NULL DEFAULT 'pending', valid_reason TEXT NOT NULL DEFAULT '',
            outcome TEXT NOT NULL DEFAULT 'open', outcome_note TEXT NOT NULL DEFAULT '',
            deal_reference TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
            order_id TEXT REFERENCES personal_shop_orders(id),
            revision INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS acquisition_unique_won_reference
            ON acquisition_lead_state(deal_reference COLLATE NOCASE)
            WHERE outcome='won' AND deal_reference<>'';
        CREATE UNIQUE INDEX IF NOT EXISTS acquisition_unique_won_order
            ON acquisition_lead_state(order_id) WHERE outcome='won' AND order_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS acquisition_lead_next ON acquisition_lead_state(outcome,next_followup_at);
        CREATE TABLE IF NOT EXISTS acquisition_inquiry_requests (
            request_id TEXT PRIMARY KEY, payload_hash TEXT NOT NULL,
            lead_id TEXT NOT NULL REFERENCES leads(id), created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS acquisition_followups (
            id TEXT PRIMARY KEY, lead_id TEXT NOT NULL REFERENCES leads(id),
            note TEXT NOT NULL, occurred_at TEXT NOT NULL, next_followup_at TEXT,
            actor TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS acquisition_followup_lead ON acquisition_followups(lead_id,created_at);
        CREATE TABLE IF NOT EXISTS acquisition_analyses (
            id TEXT PRIMARY KEY, lead_id TEXT NOT NULL REFERENCES leads(id),
            input_hash TEXT NOT NULL, result_json TEXT NOT NULL,
            actor TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS acquisition_analysis_lead ON acquisition_analyses(lead_id,created_at);
        CREATE TABLE IF NOT EXISTS acquisition_audit (
            id TEXT PRIMARY KEY, lead_id TEXT NOT NULL REFERENCES leads(id),
            changes_json TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL
        );
    ''')
