"""SQLite storage for FactQL."""

import sqlite3
from pathlib import Path

import sqlite_vec


def initialize(db: sqlite3.Connection, dimensions: int) -> None:
    """Initialize a fresh database using the local encoder's output dimension."""
    if type(dimensions) is not int or dimensions <= 0:
        raise ValueError("Expected a positive integer dimension")
    if db.in_transaction:
        raise ValueError("Initialize outside a transaction")
    db.execute("PRAGMA foreign_keys = ON")
    db.enable_load_extension(True)
    try:
        sqlite_vec.load(db)
    finally:
        db.enable_load_extension(False)
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    try:
        db.executescript("BEGIN;\n" + schema.replace("__DIM__", str(dimensions)) + "\nCOMMIT;")
    except sqlite3.Error:
        db.rollback()
        raise
