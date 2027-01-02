"""Private text versions, scoped to a single assignment. Never embedded in shared work."""
import json
import logging
import re
import time
from uuid import uuid4

from .catalog import load, save

WEEK = 168 * 3600
PREFIX = "plan.v11."
# The old agent editor also uses draft.<team>. Only task keys have a numeric assignment.
TASK_KEY = re.compile(r"(draft|workdraft)\.[a-zA-Z0-9-]{12,64}\.[1-9][0-9]*")
logger = logging.getLogger(__name__)


def private_key(task):
    return f"workdraft.{task['id']}.{task['assignment']}"


def remove(conn, key):
    conn.execute("DELETE FROM app_settings WHERE key=?", (PREFIX + key,))


def prune(book, now):
    book["versions"] = [v for v in book["versions"] if v["expires"] > now]
    if not any(v["id"] == book["current"] for v in book["versions"]):
        book.update(current="", confirmed=False)
    if book.get("job") and book["job"]["expires"] <= now:
        book.pop("job")


def read(conn, task):
    key = private_key(task)
    now = time.time()
    data = load(conn, key, None)
    if data is None:
        data = load(conn, key.removeprefix("work"), None)
    if data and "versions" in data:
        if data["owner"] != task["assignee"]:
            raise ValueError("Private work owner mismatch")
        prune(data, now)
        return data
    # Convert single drafts in memory. Persist only on the owner's next change.
    book = dict(owner=task["assignee"], versions=[], counter=0, current="", confirmed=False)
    if data and data["expires"] > now:
        if data.get("text"):
            book["versions"].append(dict(id="legacy", number=1, source="原有私稿",
                created=data["expires"]-WEEK, expires=data["expires"], text=data["text"]))
            book.update(counter=1, current="legacy", confirmed=data["state"] == "confirmed")
        if data["state"] in ("running", "error"):
            book["job"] = {k: v for k, v in data.items() if k != "text"}
    return book


def expire_goal(task, now):
    """Later edits may outlive the secretary's original private instruction."""
    if task.get("personal") and task.get("goalExpires", task["expires"]) <= now:
        task["criteria"] = ""
        task.pop("goalExpires", None)
        return True
    return False


def persist(conn, task, book):
    key = private_key(task)
    remove(conn, key.removeprefix("work"))
    deadlines = [v["expires"] for v in book["versions"]]
    if book.get("job"):
        deadlines.append(book["job"]["expires"])
    if deadlines:
        save(conn, key, book)
        if task.get("personal"):
            if task["criteria"]:
                task.setdefault("goalExpires", task["expires"])
            task["expires"] = max(deadlines)
    else:
        remove(conn, key)
        if task.get("personal"):
            remove(conn, "work." + task["id"])


def current(book):
    return next((v for v in book["versions"] if v["id"] == book["current"]), None)


def working(book):
    version = current(book)
    job = book.get("job")
    if job:
        result = dict(job, text=version["text"] if version else "")
        if result["state"] == "running" and result["started"] < time.time() - 600:
            result.update(state="error", error="执行中断或超时，请先核对用量，系统不会自动重试。")
        if version:
            result.update(id=version["id"], expires=version["expires"])
        return result
    if version:
        return dict(version, state="confirmed" if book["confirmed"] else "ready")
    return None


def record(book, text, source, confirmed=False):
    previous = current(book)
    book.pop("job", None)
    book["confirmed"] = confirmed
    # Confirming or re-saving unchanged text never renews its retention period.
    if previous and previous["text"] == text:
        return
    now = time.time()
    book["counter"] += 1
    book["current"] = uuid4().hex
    book["versions"].append(dict(id=book["current"], number=book["counter"], source=source,
                                text=text, created=now, expires=now + WEEK))


def begin(book, token):
    started = time.time()
    book["job"] = dict(state="running", token=token, started=started, expires=started + WEEK)


def cleanup(conn):
    now = time.time()
    for prefix in ("work.", "workdraft.", "draft."):
        rows = conn.execute("SELECT key,value FROM app_settings WHERE key LIKE ?", (PREFIX+prefix+"%",)).fetchall()
        for full, raw in rows:
            key = full.removeprefix(PREFIX)
            if prefix != "work." and not TASK_KEY.fullmatch(key):
                continue
            try:
                data = json.loads(raw)
                if prefix == "work.":
                    if not data.get("personal"):
                        continue
                    if data["expires"] > now:
                        if expire_goal(data, now):
                            save(conn, key, data)
                        continue
                if prefix == "workdraft." and "versions" in data:
                    size = len(data["versions"])
                    had_job = bool(data.get("job"))
                    prune(data, now)
                    if data["versions"] or data.get("job"):
                        if len(data["versions"]) != size or had_job != bool(data.get("job")):
                            save(conn, key, data)
                        continue
                elif data["expires"] > now:
                    continue
                remove(conn, key)
            except (ValueError, KeyError, TypeError, AttributeError):
                logger.warning("Skipped invalid private work record in %s", prefix)
