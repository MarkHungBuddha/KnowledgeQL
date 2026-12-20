"""Database format checks and v0.1 to v0.2 conversion into a new file.

A v0.1 file is only read: conversion copies the chosen memories into a new file next to
the requested output, checks the copy, and renames it into place only after every check
passes. The original file stays usable whatever happens.
"""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
from secrets import token_hex
import sqlite3
import time

from . import FORMAT, RETENTION, initialize, load_vec

LEGACY = 0
CORE = ("raw_logs", "episodes", "themes", "theme_edges", "memories",
        "memory_episode_links", "memories_vec", "memories_fts")
ACTIONS = ("keep", "pending", "drop")
PLAN_KIND = "knowledgeql-upgrade-plan"
ORDER = {"theme_edges": "1, 2, 3", "memory_episode_links": "1, 2"}

OLD_TEXT = ("The v0.1 file still holds every raw log in plain text, and so does any backup or "
            "copy of it. Converting does not change or delete them.")
NEW_TEXT = {
    "excerpts": ("The new file keeps no raw log text: only quotes found word for word in their "
                 "raw log, plus a reference and SHA-256 for each raw log. Other labels are kept "
                 "as references, not as quotes."),
    "full": ("The new file keeps, in full, the raw logs linked to the memories it copies. "
             "Raw logs linked only to dropped memories are left out."),
}
READ_ONLY = ("This database uses the v0.1 format and opens read-only. Write a plan with "
             "'knowledgeql --db OLD upgrade-plan PLAN.json', then convert it into a new file with "
             "'knowledgeql --db OLD upgrade --plan PLAN.json NEW.db'.")


def _connect(path: Path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    load_vec(db)
    return closing(db)


def _format(db) -> tuple[str, int, list[str]]:
    names = {row[0] for row in db.execute("SELECT name FROM sqlite_schema")}
    version = db.execute("PRAGMA user_version").fetchone()[0]
    missing = [name for name in CORE if name not in names]
    if missing:
        return "unknown", version, missing
    if version == FORMAT and {"legacy_pending", "conversions", "retention"} <= names:
        return "v0.2", version, []
    if version == LEGACY:
        return "v0.1", version, []
    return ("newer" if version > FORMAT else "unknown"), version, []


def require_writable(db: sqlite3.Connection) -> None:
    """Refuse writes to anything but a current-format file."""
    label, version, _ = _format(db)
    if label == "v0.1":
        raise ValueError(READ_ONLY)
    if label != "v0.2":
        raise ValueError(f"Unsupported database format (user_version {version}); "
                         "this release writes only format 2")


def _scalar(db, sql):
    return db.execute(sql).fetchone()[0]


def index_dimensions(db) -> int | None:
    sql = _scalar(db, "SELECT sql FROM sqlite_schema WHERE name='memories_vec'") or ""
    match = re.search(r"float\[(\d+)\]", sql)
    return int(match[1]) if match else None


def _counts(db) -> dict:
    counts = {name: _scalar(db, f"SELECT count(*) FROM {name}")
              for name in ("raw_logs", "episodes", "themes", "theme_edges", "memories",
                           "memory_episode_links")}
    counts["vectors"] = _scalar(db, "SELECT count(*) FROM memories_vec")
    counts["by_status"] = {row[0]: row[1] for row in db.execute(
        "SELECT status, count(*) FROM memories GROUP BY status ORDER BY status")}
    return counts


def _reviews(db) -> dict:
    if not _scalar(db, "SELECT count(*) FROM sqlite_schema WHERE name='memory_reviews'"):
        return {}
    return {row[0]: row[1] for row in db.execute(
        "SELECT state, count(*) FROM memory_reviews GROUP BY state ORDER BY state")}


def _problems(db) -> list[str]:
    problems = [row[0] for row in db.execute("PRAGMA integrity_check(20)") if row[0] != "ok"]
    for table, rowid, parent, _ in db.execute("PRAGMA foreign_key_check"):
        problems.append(f"{table} row {rowid} points to a missing {parent} row")
    return problems


def check(path: Path) -> dict:
    """Describe a database file without changing it."""
    with _connect(path) as db:
        label, version, missing = _format(db)
        result = {"path": str(path), "format": label, "user_version": version,
                  "writable": label == "v0.2"}
        if missing:
            result.update(problems=[f"Missing table {name}" for name in missing],
                          next="This file is not a KnowledgeQL database.")
            return result
        result.update(dimensions=index_dimensions(db), counts=_counts(db), reviews=_reviews(db),
                      problems=_problems(db))
        result["counts"]["raw_logs_with_text"] = _scalar(
            db, "SELECT count(*) FROM raw_logs WHERE content IS NOT NULL")
        if label == "v0.2":
            result["retention"] = _scalar(db, "SELECT policy FROM retention")
        if label == "v0.1":
            result.update(next=READ_ONLY, notice=[OLD_TEXT])
        elif label == "v0.2":
            pending = _scalar(db, "SELECT count(*) FROM legacy_pending")
            result["legacy_pending"] = pending
            result["conversions"] = [dict(row) for row in db.execute(
                "SELECT source_name, source_format, kept, pending, dropped, converted_at "
                "FROM conversions ORDER BY id")]
            if pending:
                result["next"] = (f"{pending} converted memories are left out of model requests "
                                  "until confirmed with 'knowledgeql confirm-legacy'.")
        else:
            result["next"] = "This release cannot write this file. Use the release that created it."
        return result


def _rows(db, sql):
    return [tuple(row) for row in db.execute(sql)]


def _fingerprint(db) -> str:
    """Hash every row conversion reads, so a plan only applies to the file it lists."""
    digest = hashlib.sha256()
    for sql in ("SELECT * FROM themes ORDER BY id",
                "SELECT * FROM theme_edges ORDER BY 1, 2, 3",
                "SELECT * FROM raw_logs ORDER BY id",
                "SELECT * FROM episodes ORDER BY id",
                "SELECT * FROM memories ORDER BY id",
                "SELECT * FROM memory_episode_links ORDER BY 1, 2",
                "SELECT rowid, embedding FROM memories_vec ORDER BY rowid"):
        for row in _rows(db, sql):
            digest.update(repr(row).encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()


def _legacy(db) -> None:
    label, version, missing = _format(db)
    if label == "v0.2":
        raise ValueError("This database already uses the current format; nothing to convert")
    if label != "v0.1":
        raise ValueError(f"Expected a v0.1 database, found {label} (user_version {version})")
    problems = _problems(db)
    if problems:
        raise ValueError("Fix the database before converting: " + "; ".join(problems[:5]))


def plan(path: Path) -> dict:
    """List every memory of a v0.1 file with the action conversion would take."""
    with _connect(path) as db:
        _legacy(db)
        memories = [dict(row) for row in db.execute("""
            SELECT m.id, m.type, m.status, m.supersedes_id, t.name AS theme, m.content,
                   (SELECT count(*) FROM memory_episode_links l WHERE l.memory_id = m.id)
                       AS sources
            FROM memories m JOIN themes t ON t.id = m.group_id ORDER BY m.id
        """)]
        for item in memories:
            item["action"] = "pending"
        return {
            "kind": PLAN_KIND, "plan_version": 2,
            "retention": "excerpts",
            "retention_choices": {"excerpts": NEW_TEXT["excerpts"], "full": NEW_TEXT["full"]},
            "source": {"name": Path(path).name, "format": "v0.1",
                       "fingerprint": _fingerprint(db), "counts": _counts(db)},
            "actions": {"keep": "Copy it and use it as before.",
                        "pending": "Copy it, but leave it out of model requests until confirmed.",
                        "drop": "Do not copy it, or any raw log only it links to."},
            "not_carried": {"reviews": _reviews(db),
                            "why": "Reviews are not copied. Import pending sources again."},
            "notice": [OLD_TEXT, NEW_TEXT["excerpts"]],
            "memories": memories,
        }


def write_plan(path: Path, output: Path) -> dict:
    """Write the plan as private JSON. It contains memory text, so it is never overwritten."""
    data = plan(path)
    with open(output, "x", encoding="utf-8") as stream:
        os.chmod(output, 0o600)
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return {"plan": str(output), "memories": len(data["memories"]),
            "default_action": "pending", "retention": data["retention"], "notice": data["notice"]}


def _choices(data, memories) -> dict[int, str]:
    if not isinstance(data, dict) or data.get("kind") != PLAN_KIND or data.get("plan_version") != 2:
        raise ValueError("Expected a plan written by 'knowledgeql upgrade-plan'")
    if data.get("retention") not in RETENTION:
        raise ValueError("The plan must set retention to 'excerpts' or 'full'")
    entries = data.get("memories")
    if not isinstance(entries, list):
        raise ValueError("The plan has no memory list")
    choices = {}
    for entry in entries:
        key = entry.get("id") if isinstance(entry, dict) else None
        action = entry.get("action") if isinstance(entry, dict) else None
        if type(key) is not int or key in choices:
            raise ValueError("Every plan entry needs a distinct integer id")
        if action not in ACTIONS:
            raise ValueError(f"Memory {key}: action must be keep, pending or drop")
        choices[key] = action
    if set(choices) != set(memories):
        raise ValueError("The plan must list exactly the memories in the database")
    for key, action in choices.items():
        previous = memories[key]["supersedes_id"]
        if action != "drop" and previous is not None and choices.get(previous) == "drop":
            raise ValueError(f"Memory {key} replaces memory {previous}; keep both or drop both")
    return choices


def _insert(db, table, rows):
    if rows:
        marks = ",".join("?" * len(rows[0]))
        db.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)


def _sources(raw_logs, episodes, source_name, retention):
    """Rewrite v0.1 rows for the format 2 columns under the chosen retention policy."""
    text = {row[0]: row[1] for row in raw_logs}
    raw = [(key, content if retention == "full" else None, recorded,
            f"{source_name} raw log {key}", hashlib.sha256(content.encode("utf-8")).hexdigest())
           for key, content, recorded in raw_logs]
    checked = [(key, log, quote, occurred, int(bool(quote.strip()) and quote in text[log]))
               for key, log, quote, occurred in episodes]
    return raw, checked


def _copy(old, new, choices, source_name, fingerprint, retention) -> dict:
    keep = sorted(key for key, action in choices.items() if action != "drop")
    wanted = ",".join(map(str, keep)) or "NULL"  # integers from the database itself
    links = _rows(old, f"SELECT * FROM memory_episode_links WHERE memory_id IN ({wanted}) "
                       "ORDER BY 1, 2")
    episode_ids = ",".join(sorted({str(row[1]) for row in links})) or "NULL"
    episodes = _rows(old, f"SELECT * FROM episodes WHERE id IN ({episode_ids}) "
                          "ORDER BY id")
    raw_ids = ",".join(sorted({str(row[1]) for row in episodes})) or "NULL"
    raw_logs, episodes = _sources(
        _rows(old, f"SELECT * FROM raw_logs WHERE id IN ({raw_ids}) ORDER BY id"),
        episodes, source_name, retention)
    tables = {
        "themes": _rows(old, "SELECT * FROM themes ORDER BY id"),
        "theme_edges": _rows(old, "SELECT * FROM theme_edges ORDER BY 1, 2, 3"),
        "raw_logs": raw_logs,
        "episodes": episodes,
        "memories": _rows(old, f"SELECT * FROM memories WHERE id IN ({wanted}) "
                               "ORDER BY id"),
        "memory_episode_links": links,
    }
    vectors = _rows(old, f"SELECT rowid, embedding FROM memories_vec WHERE rowid IN ({wanted}) "
                         "ORDER BY rowid")
    pending = [key for key in keep if choices[key] == "pending"]
    now = int(time.time())
    new.execute("BEGIN IMMEDIATE")
    try:
        new.execute("PRAGMA defer_foreign_keys = ON")  # a memory may replace a later id
        for table, rows in tables.items():
            _insert(new, table, rows)
        new.executemany("INSERT INTO memories_vec(rowid, embedding) VALUES (?, ?)", vectors)
        conversion = new.execute(
            "INSERT INTO conversions(source_name, source_format, source_fingerprint, kept, "
            "pending, dropped, converted_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (source_name, LEGACY, fingerprint, len(keep) - len(pending), len(pending),
             len(choices) - len(keep), now)).lastrowid
        new.executemany("INSERT INTO legacy_pending VALUES (?, ?)",
                        [(key, conversion) for key in pending])
        new.execute("COMMIT")
    except BaseException:
        if new.in_transaction:
            new.execute("ROLLBACK")
        raise
    expected = {table: len(rows) for table, rows in tables.items()}
    expected["vectors"] = len(vectors)
    return {"expected": expected, "rows": tables, "vectors": vectors, "pending": pending}


def _verify(path, copied) -> dict:
    with _connect(path) as db:
        label, _, _ = _format(db)
        problems = _problems(db)
        counts = _counts(db)
        if label != "v0.2" or problems:
            raise ValueError("The converted copy failed its checks: " + "; ".join(problems))
        for table, rows in copied["rows"].items():
            order = ORDER.get(table, "id")
            if _rows(db, f"SELECT * FROM {table} ORDER BY {order}") != rows:
                raise ValueError(f"The converted copy of {table} does not match the original")
        if _rows(db, "SELECT rowid, embedding FROM memories_vec ORDER BY rowid") != copied["vectors"]:
            raise ValueError("The converted vectors do not match the original")
        pending = [row[0] for row in db.execute("SELECT memory_id FROM legacy_pending ORDER BY 1")]
        if pending != copied["pending"]:
            raise ValueError("The converted copy lost track of unconfirmed memories")
        fts = _scalar(db, "SELECT count(*) FROM memories_fts")
        if fts != counts["memories"]:
            raise ValueError("The converted keyword index is incomplete")
        return counts


def convert(path: Path, data: dict, output: Path) -> dict:
    """Copy a v0.1 file into a new v0.2 file by the plan. The original is only read."""
    output = Path(output)
    if output.exists():
        raise ValueError(f"{output} already exists; choose a new file name")
    if Path(path).resolve() == output.resolve():
        raise ValueError("Write the converted copy to a new file")
    with _connect(path) as old:
        _legacy(old)
        fingerprint = _fingerprint(old)
        if not isinstance(data, dict) or data.get("source", {}).get("fingerprint") != fingerprint:
            raise ValueError("The database changed after the plan was written; write a new plan")
        memories = {row["id"]: dict(row) for row in old.execute("SELECT * FROM memories")}
        choices = _choices(data, memories)
        before = _counts(old)
        dimensions = index_dimensions(old)
        if dimensions is None:
            raise ValueError("Cannot read the vector dimension of the v0.1 file")
        partial = output.with_name(f".{output.name}.{token_hex(4)}.partial")
        partial.touch(mode=0o600, exist_ok=False)
        try:
            with closing(sqlite3.connect(partial, isolation_level=None)) as new:
                initialize(new, dimensions, data["retention"])
                copied = _copy(old, new, choices, Path(path).name, fingerprint, data["retention"])
            after = _verify(partial, copied)
            if _fingerprint(old) != fingerprint:
                raise ValueError("The database changed during conversion; nothing was written")
            if output.exists():
                raise ValueError(f"{output} appeared during conversion; nothing was written")
            os.rename(partial, output)
        except BaseException:
            for leftover in (partial, partial.with_name(partial.name + "-journal")):
                leftover.unlink(missing_ok=True)
            raise
    actions = list(choices.values())
    return {"output": str(output), "format": "v0.2",
            "memories": {action: actions.count(action) for action in ACTIONS},
            "retention": data["retention"], "before": before, "after": after,
            "not_carried": {"reviews": data.get("not_carried", {}).get("reviews", {})},
            "notice": [OLD_TEXT, NEW_TEXT[data["retention"]]]}


def read_plan(file: Path) -> dict:
    try:
        return json.loads(Path(file).read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read the plan: {exc}") from exc


def confirm_legacy(path: Path, ids: list[int] | None) -> dict:
    """Mark converted memories as confirmed so imports may compare against them again."""
    uri = Path(path).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            require_writable(db)
            waiting = {row[0] for row in db.execute("SELECT memory_id FROM legacy_pending")}
            chosen = sorted(waiting) if ids is None else sorted(set(ids))
            unknown = [key for key in chosen if key not in waiting]
            if unknown:
                raise ValueError(f"Not waiting for confirmation: {unknown}")
            db.executemany("DELETE FROM legacy_pending WHERE memory_id = ?",
                           [(key,) for key in chosen])
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    return {"confirmed": chosen, "remaining": len(waiting) - len(chosen)}
