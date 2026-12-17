"""Read-only execution for trusted FactQL database files and untrusted queries."""

from contextlib import closing
from pathlib import Path
import sqlite3
import time

from . import load_vec
from .embedding import Encoder
from .transpiler import FUNCTIONS, TABLES, transpile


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


def query_memory(path: str | Path, sql: str, encoder: Encoder | None = None,
                 *, max_rows: int = 1000, timeout: float = 2.0) -> list[tuple]:
    if not 1 <= max_rows <= 10000 or not 0 < timeout <= 60:
        raise ValueError("Invalid query budget")
    plan = transpile(sql, encoder)
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=timeout)) as db:
        db.execute("PRAGMA query_only=ON")
        load_vec(db)
        # Connect trusted virtual tables before restricting schema access.
        for table in ("memories_vec", "memories_fts"):
            db.execute(f"SELECT rowid FROM {table} LIMIT 0")
        db.set_authorizer(authorize)
        deadline = time.monotonic() + timeout
        db.set_progress_handler(lambda: time.monotonic() >= deadline, 1000)
        rows = db.execute(plan.sql, plan.params).fetchmany(max_rows + 1)
        if len(rows) > max_rows:
            raise ValueError("Too many results; narrow the query or add LIMIT")
        return rows
