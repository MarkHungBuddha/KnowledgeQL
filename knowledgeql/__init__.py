"""SQLite storage for KnowledgeQL."""

import sqlite3
from pathlib import Path

import sqlite_vec

# PRAGMA user_version of files this release creates. v0.1.0 files carry 0.
FORMAT = 2


def load_vec(db: sqlite3.Connection) -> None:
    if not hasattr(db, "enable_load_extension"):
        raise ValueError("SQLite extension loading is unavailable. Use a Python build with "
                         "--enable-loadable-sqlite-extensions, e.g. uv-managed CPython.")
    db.enable_load_extension(True)
    try:
        sqlite_vec.load(db)
    finally:
        db.enable_load_extension(False)


def initialize(db: sqlite3.Connection, dimensions: int) -> None:
    """Initialize a fresh database using the local encoder's output dimension."""
    if type(dimensions) is not int or dimensions <= 0:
        raise ValueError("Expected a positive integer dimension")
    if db.in_transaction:
        raise ValueError("Initialize outside a transaction")
    db.execute("PRAGMA foreign_keys = ON")
    load_vec(db)
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    try:
        db.executescript("BEGIN;\n" + schema.replace("__DIM__", str(dimensions))
                        + f"\nPRAGMA user_version = {FORMAT};\nCOMMIT;")
    except sqlite3.Error:
        db.rollback()
        raise
