from __future__ import annotations

import os
import time
import uuid
from contextlib import contextmanager


class StorageUnavailable(RuntimeError):
    pass


def shared_enabled():
    mode = os.getenv("PLAN_CHAT_STORE", "local")
    if mode not in {"local", "shared"}:
        raise RuntimeError("Invalid PLAN_CHAT_STORE")
    return mode == "shared"


class ChatLimitError(ValueError):
    pass


@contextmanager
def chat_slot(conn, user_id: str):
    """SQLite admission applies across API processes. Crash leases expire."""
    from .catalog import policy,TEAMS
    row=conn.execute("SELECT department FROM users WHERE id=?", (user_id,)).fetchone()
    team=row[0] if row else ""
    limits=policy(conn,team) if team in TEAMS else {}
    if shared_enabled():
        from .shared_admission import shared_slot
        with shared_slot(conn, user_id, team, limits):
            yield
        return
    now = time.time()
    token = uuid.uuid4().hex
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    conn.execute("DELETE FROM chat_request_slots WHERE expires_at <= ?", (now,))
    if team:
        for field,table,where,args in [
            ("concurrent","chat_request_slots","expires_at>?",(now,)),
            ("daily","chat_request_usage","created_at>?",(now-86400,)),
        ]:
            cap=limits.get(field,0)
            if cap and conn.execute(f"SELECT count(*) FROM {table} x JOIN users u ON x.user_id=u.id WHERE u.department=? AND x.{where}",(team,*args)).fetchone()[0]>=cap:
                raise ChatLimitError("已达到部门并发或近 24 小时用量上限")
    active = conn.execute("SELECT COUNT(*) FROM chat_request_slots WHERE user_id=?", (user_id,)).fetchone()[0]
    if active >= max(1, int(os.getenv("CHAT_USER_CONCURRENCY", "1"))):
        raise ChatLimitError("已有回答正在生成，请稍后再试")
    count = conn.execute("SELECT COUNT(*) FROM chat_request_usage WHERE user_id=? AND created_at > ?", (user_id, now - 86400)).fetchone()[0]
    if count >= max(1, int(os.getenv("CHAT_DAILY_REQUEST_LIMIT", "200"))):
        raise ChatLimitError("已达到最近 24 小时的问答请求额度")
    conn.execute("INSERT INTO chat_request_slots VALUES (?, ?, ?)", (token, user_id, now + 600))
    conn.execute("INSERT INTO chat_request_usage VALUES (?, ?, ?)", (token, user_id, now))
    conn.execute("DELETE FROM chat_request_usage WHERE created_at < ?", (now - 86400 * 2,))
    conn.commit()
    try:
        yield
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("DELETE FROM chat_request_slots WHERE id=?", (token,))
        conn.commit()
