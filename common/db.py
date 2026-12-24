import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(ROOT, "data", "mediatheque.db")
SCHEMA = os.path.join(ROOT, "db", "schema.sql")

DB_PATH = DEFAULT_DB


def connect(path=None):
    conn = sqlite3.connect(path or DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def transaction(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def rows(cursor):
    return [dict(row) for row in cursor]
