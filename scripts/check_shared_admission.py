"""Run inside an isolated backend container with a disposable admission database."""
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from app import shared_admission as store
from app.chat_limits import ChatLimitError, StorageUnavailable, chat_slot
from app.database import get_conn, init_db


def main():
    if os.getenv("PLAN_TEST_ISOLATED") != "yes" or os.getenv("PLAN_DATA_DIR") != "/tmp/check-admission":
        raise RuntimeError("Only run in the isolated test container")
    init_db()
    uid = "fixture_" + uuid4().hex
    os.environ.update(CHAT_USER_CONCURRENCY="1", CHAT_DAILY_REQUEST_LIMIT="3")
    with get_conn() as conn:
        conn.execute("INSERT INTO chat_request_usage VALUES (?,?,unixepoch())", (uid, uid))
        store.initialize(conn)
        store.initialize(conn)
    assert store.ready()
    barrier = Barrier(6)

    def compete(_):
        with get_conn() as conn:
            try:
                with chat_slot(conn, uid):
                    barrier.wait(timeout=20)
                    return True
            except ChatLimitError:
                barrier.wait(timeout=20)
                return False

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(compete, range(6))) == 1
    print("6 concurrent requests, 1 admitted")
    with get_conn() as conn:
        with chat_slot(conn, uid):
            store.cache().delete("plan:chat:active:" + uid)
            try:
                with chat_slot(conn, uid):
                    raise AssertionError("cache loss allowed duplicate")
            except ChatLimitError:
                pass
        try:
            with chat_slot(conn, uid):
                raise AssertionError("daily quota bypassed")
        except ChatLimitError as exc:
            assert "24" in str(exc)
        store.restore_local(conn)
        store.restore_local(conn)
        assert conn.execute("SELECT count(*) FROM chat_request_usage WHERE user_id=?", (uid,)).fetchone()[0] == 3
        with chat_slot(conn, uid + "other"):
            conn.execute("SELECT 1")
        print("cache loss, daily limit, account isolation and idempotent rollback passed")
        store.cache.cache_clear()
        os.environ["PLAN_REDIS_PASSWORD"] = "intentionally-invalid"
        try:
            with chat_slot(conn, uid + "offline"):
                raise AssertionError("failed open")
        except StorageUnavailable:
            print("unavailable cache denied")
        assert isinstance(conn, sqlite3.Connection)


if __name__ == "__main__":
    main()
