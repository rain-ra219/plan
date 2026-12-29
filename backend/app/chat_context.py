"""Per-session model input window. Stored transcripts are never shortened."""

from .catalog import load

MAX_ROUNDS = 5
SETTING = "context.rounds"


def rounds_for(conn):
    value = load(conn, SETTING, MAX_ROUNDS)
    return value if type(value) is int and 1 <= value <= MAX_ROUNDS else MAX_ROUNDS


def recent_turns(conn, session_id, user_id):
    rows = conn.execute(
        """SELECT id,role,content,sources_json FROM chat_messages
           WHERE session_id=? AND user_id=?
           ORDER BY created_at DESC,rowid DESC LIMIT ?""",
        (session_id, user_id, 2 * rounds_for(conn)),
    ).fetchall()
    # Only adjacent, complete exchanges can become model context.
    return [
        row
        for i in reversed(range(len(rows) - 1))
        if rows[i]["role"] == "assistant" and rows[i + 1]["role"] == "user"
        for row in (rows[i + 1], rows[i])
    ]
