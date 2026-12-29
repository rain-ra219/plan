"""Offline, all-or-nothing business data transfer. Source and target are never truncated."""
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
import re
import sqlite3

from psycopg import sql

from .pg_runtime import TABLES, connect, install


def transfer_tables(actual):
    """Keep retired tables only when present in the source. Fail on unknown schemas."""
    archived = Path(__file__).with_name("archived_transfer.sql").read_text("utf8")
    optional = {
        re.match(r"CREATE TABLE (\w+)", statement)[1]: statement
        for statement in re.findall(r"^CREATE TABLE .*?;", archived, re.M | re.S)
    }
    tables = (*TABLES, *(name for name in optional if name in actual))
    if set(tables) != actual:
        raise ValueError(f"Schema mismatch: {sorted(actual.symmetric_difference(tables))}")
    return tables, [ddl for name, ddl in optional.items() if name in actual]


def identifiers(names):
    return sql.SQL(",").join(map(sql.Identifier, names))


def copy_all(source, target):
    actual = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    tables, archived = transfer_tables(actual)
    if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or source.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Source integrity check failed")
    if source.execute("SELECT 1 FROM task_queue WHERE status IN ('pending','running') LIMIT 1").fetchone():
        raise ValueError("Drain the queue before migrating")
    install(target)
    for ddl in archived:
        target.execute(ddl)
    total = 0
    for table in tables:
        columns = [r[1] for r in source.execute(f'PRAGMA table_info("{table}")')]
        meta = target.execute("""SELECT column_name,is_identity FROM information_schema.columns
            WHERE table_schema='plan_business' AND table_name=%s""", (table,)).fetchall()
        optional = {"department"} if table == "users" and "department" not in columns else set()
        if table == "users" and "tool_usage_json" not in columns:
            optional.add("tool_usage_json")
        if set(columns) != {r[0] for r in meta} - {"_plan_order"} - optional:
            raise ValueError(f"Column mismatch: {table}")
        names = identifiers(columns)
        name = sql.Identifier(table)
        select = f'SELECT * FROM "{table}" ORDER BY rowid'
        with target.cursor().copy(sql.SQL("COPY {} ({}) FROM STDIN").format(name, names)) as copy:
            for record in source.execute(select):
                copy.write_row(tuple(record))
                total += 1
        with target.cursor(name="verify_transfer") as cursor:
            cursor.execute(sql.SQL("SELECT {} FROM {} ORDER BY _plan_order").format(names, name))
            cursor.itersize = 256
            for index, (record, restored) in enumerate(zip_longest(source.execute(select), cursor)):
                if record is None or tuple(record) != restored:
                    raise ValueError(f"Readback mismatch: {table}, row {index}")
        for col, identity in meta:
            if identity != "YES" or col == "_plan_order":
                continue
            high = source.execute(f'SELECT max("{col}") FROM "{table}"').fetchone()[0] or 0
            previous = source.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
            high = max(high, previous[0] if previous else 0)
            if high:
                target.execute("SELECT setval(pg_get_serial_sequence(%s,%s), %s)", (table, col, high))
    return total


def migrate(path, apply=False):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as source, connect() as target:
        source.execute("BEGIN")
        with target.transaction(force_rollback=not apply):
            target.execute("SELECT pg_advisory_xact_lock(4930022)")
            count = copy_all(source, target)
    print("applied" if apply else "rehearsed", count, "rows checked")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    migrate(args.snapshot, args.apply)
