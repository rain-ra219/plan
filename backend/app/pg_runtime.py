"""PostgreSQL business store. Keep Plan's qmark API while porting query modules."""
import os
from decimal import Decimal
from functools import lru_cache
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus

DDL = Path(__file__).with_name("postgres_v1.sql").read_text("utf8")
TABLES = tuple(re.findall(r"^CREATE TABLE (\w+) ", DDL.split("CREATE FUNCTION")[0], re.M))
SCHEMA = "plan_business"


def connect():
    return psycopg.connect(host=os.environ["PLAN_PG_HOST"], dbname=os.getenv("PLAN_BUSINESS_DB","plan"), user="plan",
                           password=os.environ["PLAN_PG_PASSWORD"], autocommit=True,
                           options="-c search_path=plan_business,public -c lock_timeout=10000 "
                                   "-c statement_timeout=30000 -c idle_in_transaction_session_timeout=120000")


class Row(dict):
    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return tuple(self.values())[key]
        return super().__getitem__(key)

    def __iter__(self):
        return iter(self.values())


def rows(cursor):
    names = [c.name for c in cursor.description or ()]
    def build(values):
        return Row((k, int(v) if isinstance(v, Decimal) and v == int(v) else v) for k, v in zip(names, values) if k != "_plan_order")
    return build


def parameters(values):
    # Existing Plan flags are 0/1 columns, including those in migrated tables.
    return tuple(int(v) if type(v) is bool else v for v in values)


@lru_cache(maxsize=512)
def translate(query):
    # Parameters are never interpolated into SQL. Ignore literal question marks.
    query = query.strip().rstrip(";")
    pragma = re.fullmatch(r'PRAGMA table_info\([\'"]?(\w+)[\'"]?\)', query, re.I)
    if pragma:
        return ("SELECT ordinal_position-1 AS cid, column_name AS name, data_type AS type "
                "FROM information_schema.columns WHERE table_schema='plan_business' "
                f"AND table_name='{pragma[1]}' AND column_name <> '_plan_order' ORDER BY ordinal_position")
    query = query.replace("sqlite_master", "(SELECT 'table' AS type, tablename AS name FROM pg_tables "
                          "WHERE schemaname='plan_business') AS catalog")
    ignore = bool(re.match("INSERT OR IGNORE ", query, re.I))
    if ignore:
        query = re.sub("^INSERT OR IGNORE ", "INSERT ", query, flags=re.I) + " ON CONFLICT DO NOTHING"
    query = query.replace(" COLLATE NOCASE", "").replace("unixepoch()", "extract(epoch FROM now())")
    query = re.sub(r"\browid\b", "_plan_order", query, flags=re.I)
    query = re.sub(r"\binstr\(", "strpos(", query, flags=re.I)
    query = re.sub(r"\bLIKE\b", "ILIKE", query, flags=re.I)
    parts = re.split(r"('(?:''|[^'])*')", query.replace("%", "%%"))
    for i in range(0, len(parts), 2):
        parts[i] = parts[i].replace("?", "%s")
    return "".join(parts)


class Session:
    postgres = True
    driver_error = psycopg.Error

    def __init__(self, raw):
        self.raw = raw

    @property
    def in_transaction(self):
        return self.raw.info.transaction_status != TransactionStatus.IDLE

    def execute(self, query, params=()):
        normalized = query.strip().upper()
        if normalized == "BEGIN IMMEDIATE":
            if not self.in_transaction:
                self.raw.execute("BEGIN")
            # Serialize legacy read-modify-write transactions only, not reads or model calls.
            return self.raw.execute("SELECT pg_advisory_xact_lock(4930021)")
        if normalized.split()[0] in {"INSERT", "DELETE", "UPDATE", "WITH"} and not self.in_transaction:
            self.raw.execute("BEGIN")
        try:
            return self.raw.cursor(row_factory=rows).execute(translate(query), parameters(params))
        except psycopg.IntegrityError as exc:
            self.rollback()
            raise sqlite3.IntegrityError("constraint violation") from exc

    def executemany(self, query, values):
        if not self.in_transaction:
            self.raw.execute("BEGIN")
        try:
            cursor = self.raw.cursor(row_factory=rows)
            cursor.executemany(translate(query), map(parameters, values))
            return cursor
        except psycopg.IntegrityError as exc:
            self.rollback()
            raise sqlite3.IntegrityError("constraint violation") from exc

    def executescript(self, script):
        # Schema is installed transactionally by the offline importer.
        for statement in script.split(";"):
            if statement.strip() and not re.match(r"CREATE (?:UNIQUE )?(?:TABLE|INDEX) IF NOT EXISTS ", statement.strip(), re.I):
                raise ValueError("Unsupported schema operation")

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def __enter__(self):
        return self

    def __exit__(self, kind, value, trace):
        self.rollback() if kind else self.commit()


@contextmanager
def pg_session():
    with connect() as raw:
        yield Session(raw)


def verify_schema(conn):
    if not conn.execute("SELECT 1 FROM plan_business.schema_release WHERE version=1").fetchone():
        raise RuntimeError("PostgreSQL business schema missing or outdated")
    count = conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname='plan_business' AND tablename=ANY(?)",
                         (list(TABLES),)).fetchone()[0]
    if count != len(TABLES):
        raise RuntimeError("Incomplete PostgreSQL business schema")


def install(pg):
    pg.execute("CREATE EXTENSION IF NOT EXISTS citext WITH SCHEMA public")
    pg.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(SCHEMA)))
    pg.execute(DDL)
