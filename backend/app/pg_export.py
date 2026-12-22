"""Produce a NEW SQLite rollback image from a drained business database."""
import argparse
from itertools import zip_longest
from contextlib import closing
import os
from pathlib import Path
import sqlite3

from psycopg import sql

from .pg_migration import identifiers
from .pg_runtime import TABLES, connect


def export(template, output):
    """Use the previous SQLite snapshot for DDL only. Never overwrite a live file."""
    with closing(sqlite3.connect(Path(template).resolve().as_uri() + "?mode=ro", uri=True)) as old:
        objects = old.execute("""SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL
            AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 ELSE 2 END""").fetchall()
        if {r[1] for r in objects if r[0] == "table"} != set(TABLES):
            raise RuntimeError("Rollback template has different tables")
        high = dict(old.execute("SELECT name,seq FROM sqlite_sequence"))
    path = Path(output)
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        with connect() as pg, pg.transaction(), closing(sqlite3.connect(path)) as out:
            pg.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if pg.execute("SELECT 1 FROM task_queue WHERE status IN ('pending','running') LIMIT 1").fetchone():
                raise RuntimeError("Queue is not drained")
            out.execute("PRAGMA foreign_keys=ON")
            with out:
                for kind, name, ddl in objects:
                    if kind == "table":
                        out.execute(ddl)
                from .departments import ensure_department
                ensure_department(out)
                for table in TABLES:
                    cols = [r[1] for r in out.execute(f'PRAGMA table_info("{table}")')]
                    placeholders = ",".join("?" for _ in cols)
                    query = sql.SQL("SELECT {} FROM {} ORDER BY _plan_order").format(
                        identifiers(cols), sql.Identifier(table))
                    with pg.cursor(name="reverse_copy") as cur:
                        cur.execute(query)
                        out.executemany(f'INSERT INTO "{table}" VALUES ({placeholders})', cur)
                    with pg.cursor(name="reverse_check") as cur:
                        cur.execute(query)
                        cur.itersize = 256
                        for row, expected in zip_longest(out.execute(f'SELECT * FROM "{table}" ORDER BY rowid'), cur):
                            if row != expected:
                                raise ValueError(f"Readback mismatch: {table}")
                    sequence = pg.execute("SELECT pg_get_serial_sequence(%s,'id')",
                                          (table,)).fetchone()[0] if "id" in cols else None
                    if sequence and any("AUTOINCREMENT" in ddl for kind, name, ddl in objects if name == table):
                        value = pg.execute("SELECT pg_sequence_last_value(%s::regclass)", (sequence,)).fetchone()[0]
                        high[table] = max(high.get(table, 0), value or 0)
                    if table in high:
                        out.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name=?", (high[table], table))
                        out.execute("""INSERT INTO sqlite_sequence(name,seq) SELECT ?,?
                            WHERE NOT EXISTS(SELECT 1 FROM sqlite_sequence WHERE name=?)""", (table, high[table], table))
                for kind, name, ddl in objects:
                    if kind != "table":
                        out.execute(ddl)
                if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or out.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Export integrity failed")
        print("verified rollback:", len(TABLES), "tables")
    except BaseException:
        path.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("template")
    parser.add_argument("output")
    args = parser.parse_args()
    export(args.template, args.output)
