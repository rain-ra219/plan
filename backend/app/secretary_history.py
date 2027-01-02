"""Seven-day retention for conversations created in the new workspace only."""

from datetime import datetime, timedelta
from .database import BEIJING_TZ

PREFIX = "chat_private_"


def expire_chats(db, uid=None, now=None):
    cutoff = ((now or datetime.now(BEIJING_TZ)) - timedelta(hours=168)).isoformat(
        timespec="seconds"
    )
    args = [len(PREFIX), PREFIX, cutoff, cutoff]
    owner = ""
    if uid:
        owner = " AND s.user_id=?"
        args.append(uid)
    rows = db.execute(
        """SELECT s.id,s.user_id FROM chat_sessions s
      WHERE substr(s.id,1,?)=? AND (s.updated_at<=? OR EXISTS(
        SELECT 1 FROM chat_messages m WHERE m.session_id=s.id AND m.created_at<=?))"""
        + owner,
        args,
    ).fetchall()
    for sid, user in rows:
        db.execute(
            "DELETE FROM chat_traces WHERE session_id=? AND user_id=? AND created_at<=?",
            (sid, user, cutoff),
        )
        db.execute(
            "DELETE FROM chat_messages WHERE session_id=? AND user_id=? AND created_at<=?",
            (sid, user, cutoff),
        )
        latest = db.execute(
            "SELECT id FROM chat_messages WHERE session_id=? AND user_id=? LIMIT 1",
            (sid, user),
        ).fetchone()
        if latest:
            db.execute(
                "UPDATE chat_sessions SET title=?,pending_tool_json='{}' WHERE id=? AND user_id=?",
                ("近期对话", sid, user),
            )
        else:
            db.execute(
                "DELETE FROM chat_sessions WHERE id=? AND user_id=? AND updated_at<=?",
                (sid, user, cutoff),
            )
    return len(rows)
