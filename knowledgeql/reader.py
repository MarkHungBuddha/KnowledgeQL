"""Read-only execution for trusted KnowledgeQL database files and untrusted queries."""

from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import time

from . import load_vec
from .embedding import Encoder
from .transpiler import FUNCTIONS, TABLES, Plan, transpile

RESULT_BYTES = 4 * 1024 * 1024


def authorize(action, first, second, database, source):
    allowed = action in {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE}
    if action == sqlite3.SQLITE_READ:
        # vec0 and FTS5 read their own shadow tables. The AST disallows direct access.
        allowed = first in TABLES or first.startswith(("memories_vec_", "memories_fts_"))
    elif action == sqlite3.SQLITE_FUNCTION:
        allowed = second.lower() in FUNCTIONS
    elif action == sqlite3.SQLITE_PRAGMA:
        allowed = first == "data_version" and second is None  # internal FTS5 read
    return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY


@contextmanager
def read_connection(path: str | Path, timeout: float = 2.0):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=timeout)) as db:
        db.execute("PRAGMA query_only=ON")
        load_vec(db)
        # Connect trusted virtual tables before restricting schema access.
        db.execute("SELECT rowid FROM memories_vec LIMIT 0")
        db.execute("SELECT rowid FROM memories_fts LIMIT 0")
        db.set_authorizer(authorize)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, RESULT_BYTES)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 128)
        deadline = time.monotonic() + timeout
        db.set_progress_handler(lambda: time.monotonic() >= deadline, 1000)
        yield db


def _execute(path: str | Path, plan: Plan, *, max_rows: int = 1000, timeout: float = 2.0):
    if not 1 <= max_rows <= 10000 or not 0 < timeout <= 60:
        raise ValueError("Invalid query budget")
    with read_connection(path, timeout) as db:
        cursor = db.execute(plan.sql, plan.params)
        rows = []
        remaining = RESULT_BYTES
        for row in cursor:
            if len(rows) >= max_rows:
                raise ValueError("Too many results; narrow the query or add LIMIT")
            for value in row:
                if isinstance(value, str):
                    remaining -= len(value.encode("utf-8"))
                else:
                    remaining -= len(value) if isinstance(value, bytes) else 8
            if remaining < 0:
                raise ValueError("Result exceeds 4 MiB; narrow the query")
            rows.append(row)
        return [col[0] for col in cursor.description], rows


def query_memory(path: str | Path, sql: str, encoder: Encoder | None = None,
                 *, max_rows: int = 1000, timeout: float = 2.0) -> list[tuple]:
    plan = transpile(sql, encoder)
    return _execute(path, plan, max_rows=max_rows, timeout=timeout)[1]
