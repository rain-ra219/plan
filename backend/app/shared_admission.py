"""Shared admission for chat. No prompts or model credentials leave the application."""
import logging
import os
from contextlib import contextmanager
from functools import lru_cache
from uuid import uuid4

from .chat_limits import ChatLimitError, StorageUnavailable

log = logging.getLogger(__name__)
LEASE_SECONDS = 600

# Redis TIME avoids clock skew between API workers. Every member has its own expiry.
ACQUIRE = """
local t = tonumber(redis.call('TIME')[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', t)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then return 0 end
redis.call('ZADD', KEYS[1], t + tonumber(ARGV[2]), ARGV[3])
redis.call('EXPIRE', KEYS[1], ARGV[2])
return 1
"""


@lru_cache(maxsize=1)
def cache():
    from redis import Redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    return Redis(host=os.environ["PLAN_REDIS_HOST"], password=os.environ["PLAN_REDIS_PASSWORD"],
                 socket_connect_timeout=2, socket_timeout=2, max_connections=24,
                 retry=Retry(NoBackoff(), 0))


def database():
    import psycopg

    return psycopg.connect(host=os.environ["PLAN_PG_HOST"], dbname="plan", user="plan",
                           password=os.environ["PLAN_PG_PASSWORD"], connect_timeout=3,
                           options="-c statement_timeout=5000 -c lock_timeout=2500")


def initialize(conn):
    # Backfill the previous 48 hours on cutover and after a rollback.
    cache().ping()
    rows = conn.execute("""SELECT id,user_id,created_at FROM chat_request_usage
        WHERE created_at > unixepoch() - 172800""").fetchall()
    if conn.execute("SELECT 1 FROM chat_request_slots WHERE expires_at > unixepoch() LIMIT 1").fetchone():
        raise RuntimeError("Wait for active local chat leases to drain")
    with database() as db:
        db.execute("SELECT pg_advisory_xact_lock(15487643)")
        db.execute("""CREATE TABLE IF NOT EXISTS chat_usage (
            id text PRIMARY KEY, user_id text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
            active_until timestamptz)""")
        db.execute("ALTER TABLE chat_usage ADD COLUMN IF NOT EXISTS department TEXT NOT NULL DEFAULT ''")
        db.execute("CREATE INDEX IF NOT EXISTS usage_team ON chat_usage(department,created_at)")
        db.execute("CREATE INDEX IF NOT EXISTS usage_owner ON chat_usage(user_id, created_at)")
        db.execute("CREATE INDEX IF NOT EXISTS usage_expiry ON chat_usage(created_at)")
        db.execute("CREATE INDEX IF NOT EXISTS usage_active ON chat_usage(user_id) WHERE active_until IS NOT NULL")
        with db.cursor() as cur:
            cur.executemany("""INSERT INTO chat_usage(id,user_id,created_at)
                VALUES (%s,%s,to_timestamp(%s)) ON CONFLICT(id) DO NOTHING""", [tuple(r) for r in rows])


def ready():
    with database() as db:
        db.execute("SELECT 1 FROM chat_usage LIMIT 1")
    return cache().ping()


def reserve(user_id, token, concurrent, daily, team="", limits=None):
    with database() as db:
        # Serialize check and insert for one account, including across Redis restarts.
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))", (user_id,))
        if team and limits and (limits.get("daily") or limits.get("concurrent")):
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 43))",(team,))
            total,busy=db.execute("""SELECT count(*),count(*) FILTER(WHERE active_until>now())
                FROM chat_usage WHERE department=%s AND created_at>now()-interval '24 hours'""",(team,)).fetchone()
            if (limits.get("daily") and total>=limits["daily"]) or (limits.get("concurrent") and busy>=limits["concurrent"]):
                raise ChatLimitError("已达到部门并发或近 24 小时用量上限")
        count, active = db.execute("""SELECT count(*), count(*) FILTER (WHERE active_until > now())
            FROM chat_usage WHERE user_id=%s AND created_at > now() - interval '24 hours'""",
            (user_id,)).fetchone()
        if active >= concurrent:
            raise ChatLimitError("已有回答正在生成，请稍后再试")
        if count >= daily:
            raise ChatLimitError("已达到最近 24 小时的问答请求额度")
        db.execute("""INSERT INTO chat_usage(id,user_id,active_until,department)
            VALUES (%s,%s,now() + %s * interval '1 second',%s)""", (token, user_id, LEASE_SECONDS,team))
        db.execute("DELETE FROM chat_usage WHERE created_at < now() - interval '48 hours'")


@contextmanager
def shared_slot(conn, user_id, team="", limits=None):
    token = uuid4().hex
    key = "plan:chat:active:" + user_id
    acquired = reserved = False
    try:
        try:
            concurrent = max(1, int(os.getenv("CHAT_USER_CONCURRENCY", "1")))
            daily = max(1, int(os.getenv("CHAT_DAILY_REQUEST_LIMIT", "200")))
            acquired = cache().eval(ACQUIRE, 1, key, concurrent, LEASE_SECONDS, token)
            if not acquired:
                raise ChatLimitError("已有回答正在生成，请稍后再试")
            reserve(user_id, token, concurrent, daily,team,limits)
            reserved = True
        except ChatLimitError:
            raise
        except Exception as exc:
            log.warning("Chat admission unavailable (%s)", type(exc).__name__)
            raise StorageUnavailable("问答额度服务暂不可用，请稍后再试") from None
        with conn:
            yield
    finally:
        if reserved:
            try:
                with database() as db:
                    db.execute("UPDATE chat_usage SET active_until=NULL WHERE id=%s", (token,))
            except Exception:
                log.warning("Database lease release deferred to expiry")
        if acquired:
            try:
                cache().zrem(key, token)
            except Exception:
                log.warning("Redis lease release deferred to expiry")


def restore_local(conn):
    """Run with API workers stopped, before reverting to the SQLite-only release."""
    with database() as db:
        if db.execute("SELECT 1 FROM chat_usage WHERE active_until > now() LIMIT 1").fetchone():
            raise RuntimeError("Active requests remain")
        rows = db.execute("""SELECT id, user_id, extract(epoch FROM created_at)::float8 FROM chat_usage
            WHERE created_at > now() - interval '48 hours'""").fetchall()
    conn.executemany("INSERT OR IGNORE INTO chat_request_usage VALUES (?,?,?)", rows)
    return len(rows)
