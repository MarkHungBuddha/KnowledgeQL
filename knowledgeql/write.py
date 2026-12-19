"""Human-reviewed changes. No write operations are registered as MCP tools."""

from contextlib import closing, contextmanager
from difflib import unified_diff
import hashlib
import json
from pathlib import Path
from secrets import token_hex
import sqlite3
import time
from unicodedata import normalize

from . import sources, RETENTION, initialize, load_vec
from .embedding import Encoder, LocalE5, vector
from .extraction import Claim, extract
from .redact import LABELS, Rules, Table
from .upgrade import require_writable

REVIEWS = """
CREATE TABLE IF NOT EXISTS memory_reviews (
    id INTEGER PRIMARY KEY,
    payload TEXT NOT NULL,
    digest TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK(state IN ('PENDING','APPROVED','REJECTED')),
    decided_at INTEGER,
    raw_log_id INTEGER REFERENCES raw_logs
) STRICT
"""


def create_database(path: Path, theme: str, demo: bool = False,
                    retention: str = "excerpts") -> dict:
    if not theme.strip():
        raise ValueError("Expected a theme")
    if retention not in RETENTION:
        raise ValueError("Retention must be 'excerpts' or 'full'")
    with closing(sqlite3.connect(":memory:")) as probe:
        load_vec(probe)
        probe.execute("CREATE VIRTUAL TABLE probe USING fts5(content, tokenize='trigram')")
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as db, db:
        # The sample ships whole synthetic raw logs, so its policy says so.
        initialize(db, 2 if demo else LocalE5.dimensions, "full" if demo else retention)
        if demo:
            db.executescript(Path(__file__).with_name("sample.sql").read_text("utf8"))
            return {"group_id": 7, "dimensions": 2, "retention": "full"}
        db.execute("INSERT INTO themes VALUES (1, ?)", (theme.strip(),))
        db.execute(REVIEWS)
    return {"group_id": 1, "dimensions": LocalE5.dimensions, "retention": retention}


def create_preview_database(path: Path) -> dict:
    """Create the synthetic Traditional Chinese knowledge base used by browse --demo."""
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as db, db:
        initialize(db, 2, "full")
        db.executescript(Path(__file__).with_name("demo.sql").read_text("utf8"))
        sources.seed_demo(db)
    return {"path": str(path)}


@contextmanager
def _connect(path: Path, *, write=False):
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        # Zero freed pages so cleared drafts do not linger inside the file.
        db.execute("PRAGMA secure_delete=ON")
        load_vec(db)
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if write:
                require_writable(db)
            yield db


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _snapshot(db, group, now):
    theme = db.execute("SELECT name FROM themes WHERE id=?", (group,)).fetchone()
    if not theme:
        raise ValueError("Unknown group")
    rows = db.execute("""
        SELECT id, type, content, valid_from, valid_to FROM memories
        WHERE group_id=? AND status='ACTIVE' AND valid_from<=?
          AND (valid_to IS NULL OR valid_to>?)
          AND id NOT IN (SELECT memory_id FROM legacy_pending) ORDER BY id
    """, (group, now, now))
    current = [dict(row) for row in rows]
    return current, _hash(_json([theme[0], current]))


def _key(kind, text):
    return kind, " ".join(normalize("NFC", text).split())


class QuoteMismatch(ValueError):
    pass


class StaleReview(ValueError):
    pass


def changes(source: str, current: list[dict], claims: list[Claim]) -> list[dict]:
    active = {m["id"]: m for m in current}
    existing = {}
    for m in current:
        existing.setdefault(_key(m["type"], m["content"]), []).append(m["id"])
    seen, targets, result = set(), set(), []
    for claim in claims:
        item = claim.model_dump()
        text = item["content"] = claim.content.strip()
        quote = claim.quote
        if quote not in source and quote.endswith((".", "。")):
            # Only repair a single added period at the end of a complete line.
            candidate = quote[:-1]
            if source.splitlines().count(candidate) == 1 and source.count(candidate) == 1:
                item["quote"] = quote = candidate
        if not text or "\x00" in text or not quote.strip() or quote not in source:
            raise QuoteMismatch("Every claim needs text and an exact source quote")
        key = _key(claim.type, text)
        if key[1] in seen:
            raise ValueError("Repeated or inconsistently classified claim within extraction")
        seen.add(key[1])
        if claim.action == "ADD" and claim.target_id != 0:
            raise ValueError("ADD cannot target an existing memory")
        if key in existing:
            if (len(existing[key]) != 1 or claim.action == "SUPERSEDE" or
                    (claim.action == "DUPLICATE" and claim.target_id != existing[key][0])):
                raise ValueError("Ambiguous duplicate or conflicting replacement")
            item.update(action="DUPLICATE", target_id=existing[key][0])
        target = item["target_id"]
        before = None
        if item["action"] != "ADD":
            before = active.get(target)
            if not before or before["type"] != claim.type or target in targets:
                raise ValueError("Unknown, mismatched or repeated target")
            targets.add(target)
        item["before"] = before
        # A duplicate adds evidence only, so its stored content stays unchanged.
        old = before["content"] if before else ""
        new = old if item["action"] == "DUPLICATE" else text
        item["diff"] = list(unified_diff(old.splitlines(), new.splitlines(),
                                          fromfile="before", tofile="after", lineterm=""))
        result.append(item)
    if not result:
        raise ValueError("No claims to review")
    return result


def _read(file: Path | bytes) -> tuple[str, str]:
    """Return the text and the SHA-256 of the file's bytes."""
    if isinstance(file, bytes):
        data = file  # Browser input is never resolved as a path or written to a temp file.
    else:
        with file.open("rb") as stream:
            data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError("Source exceeds 64 KiB including any UTF-8 BOM")
    try:
        source = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("Expected nonempty UTF-8 text up to 64 KiB") from None
    if not source.strip() or "\x00" in source:
        raise ValueError("Expected nonempty UTF-8 text up to 64 KiB")
    return source, hashlib.sha256(data).hexdigest()


def _prepare(path, file, group, model, port, rules, metadata):
    """Mask the source and candidates in memory. Nothing is sent or stored here."""
    if not model.strip() or not 1 <= port <= 65535:
        raise ValueError("Expected a local model name and TCP port")
    source, sha256 = _read(file)
    with _connect(path) as db:
        require_writable(db)  # before anything reaches the model
        current, snapshot = _snapshot(db, group, int(time.time()))
        retention = db.execute("SELECT policy FROM retention").fetchone()[0]
    table = Table(rules or Rules())
    masked = table.apply(source)
    candidates = [{**m, "content": table.apply(m["content"], f"memory {m['id']}")}
                  for m in current]
    fields = {} if metadata is None else metadata
    details = sources.prepare(fields, table)
    preview = dict(
        metadata=details, group_id=group, snapshot=snapshot, source=masked, masked=table.summary(),
        findings=table.findings, candidates=candidates,
        retention=retention,
        source_file=dict(name="web-import.txt" if isinstance(file, bytes) else file.name,
                         sha256=sha256),
        destination=dict(url=f"http://127.0.0.1:{port}/v1/chat/completions", model=model),
    )
    return preview, _hash(_json([preview, {k: v for k, v in fields.items() if v}])), table


def preview(path: Path, file: Path | bytes, group: int, model: str, port: int,
            rules: Rules | None = None, *, metadata: dict | None = None) -> dict:
    """Show what an import would send and to where, without sending or saving anything."""
    shown, confirm, _ = _prepare(path, file, group, model, port, rules, metadata)
    return {**shown, "sent": False, "saved": False, "confirm": confirm,
            "next": "Check the masked source and the candidates. To send them, run the same "
                    "import again with --confirm and this digest."}


def stage(path: Path, file: Path | bytes, group: int, model: str, port: int, confirm: str,
          rules: Rules | None = None, *, metadata: dict | None = None) -> dict:
    shown, digest, table = _prepare(path, file, group, model, port, rules, metadata)
    if confirm != digest:
        raise ValueError("The preview no longer matches; run import without --confirm and "
                         "check it again. Nothing was sent.")
    masked, candidates = shown["source"], shown["candidates"]
    claims = extract(masked, candidates, model, port)
    for claim in claims:
        found = table.leaks(claim.content) or table.leaks(claim.quote)
        if found:
            raise ValueError("The model output contains text that looks like "
                             + ", ".join(LABELS[k] for k in found) + "; nothing was saved")
    now = int(time.time())
    payload = _json(dict(source=masked, group_id=group, model=model, recorded_at=now,
                         nonce=token_hex(16), masked=shown["masked"],
                         source_file=shown["source_file"], metadata=shown["metadata"],
                         snapshot=shown["snapshot"], changes=changes(masked, candidates, claims)))
    digest = _hash(payload)
    with _connect(path, write=True) as db:
        db.execute(REVIEWS)
        if _snapshot(db, group, int(time.time()))[1] != shown["snapshot"]:
            raise ValueError("Group changed during extraction; import again")
        cursor = db.execute("INSERT INTO memory_reviews(payload,digest,state) VALUES (?,?,'PENDING')",
                            (payload, digest))
        return {"review_id": cursor.lastrowid, "state": "PENDING", "masked": shown["masked"]}


def _review(db, review_id):
    row = db.execute("SELECT * FROM memory_reviews WHERE id=?", (review_id,)).fetchone()
    # A decided review keeps only a summary, so its digest no longer matches the payload.
    if not row or (row["state"] == "PENDING" and _hash(row["payload"]) != row["digest"]):
        raise ValueError("Missing or invalid review")
    return dict(row)


def _cleared(draft: dict) -> str:
    """The part of a decided draft that stays: no source text and no claim text."""
    return _json(dict(cleared=True, group_id=draft.get("group_id"), model=draft.get("model"),
                      recorded_at=draft.get("recorded_at"), masked=draft.get("masked", {}),
                      source_file=draft.get("source_file"),
                      changes=len(draft.get("changes", []))))


def review(path: Path, review_id: int | None = None) -> dict:
    with _connect(path) as db:
        if review_id is None:
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='memory_reviews'").fetchone():
                return {"pending": []}
            return {"pending": [r[0] for r in db.execute(
                "SELECT id FROM memory_reviews WHERE state='PENDING' ORDER BY id")]}
        row = _review(db, review_id)
        return {**json.loads(row.pop("payload")), **row}


def reject(path: Path, review_id: int, *, digest: str | None = None) -> dict:
    with _connect(path, write=True) as db:
        if digest is not None:
            _pending(db, review_id, digest)
        row = db.execute("SELECT payload FROM memory_reviews WHERE id=? AND state='PENDING'",
                         (review_id,)).fetchone()
        if not row:
            raise ValueError("Expected a pending review")
        db.execute("""
            UPDATE memory_reviews SET state='REJECTED', decided_at=unixepoch(), payload=?
            WHERE id=? AND state='PENDING'
        """, (_cleared(json.loads(row["payload"])), review_id))
        return {"review_id": review_id, "state": "REJECTED", "cleared": True}


def _pending(db, review_id, digest):
    row = _review(db, review_id)
    if row["state"] != "PENDING" or digest != row["digest"]:
        raise ValueError("Expected a pending review with the reviewed digest")
    return json.loads(row["payload"])


def approve(path: Path, review_id: int, digest: str, encoder: Encoder | None) -> dict:
    with _connect(path) as db:
        draft = _pending(db, review_id, digest)
    # Inference must not hold a SQLite write lock.
    vectors = []
    for item in draft["changes"]:
        if item["action"] == "DUPLICATE":
            vectors.append(None)
        elif encoder is None:
            raise ValueError("Use --model with the same E5 model as the vector index")
        else:
            vectors.append(vector(encoder.passage(item["content"]), encoder.dimensions))

    with _connect(path, write=True) as db:
        _pending(db, review_id, digest)
        now = int(time.time())
        group = draft["group_id"]
        if _snapshot(db, group, now)[1] != draft["snapshot"]:
            raise StaleReview("Stale review; reject it and import again")
        policy = db.execute("SELECT policy FROM retention").fetchone()[0]
        source_file = draft.get("source_file") or {}
        raw = db.execute(
            "INSERT INTO raw_logs(content, recorded_at, reference, sha256) VALUES (?, ?, ?, ?)",
            (draft["source"] if policy == "full" else None, draft["recorded_at"],
             source_file.get("name"), source_file.get("sha256") or _hash(draft["source"]))
        ).lastrowid
        sources.save(db, raw, draft.get("metadata"))
        ids = []
        for item, blob in zip(draft["changes"], vectors, strict=True):
            episode = db.execute(
                # changes() already checked each quote against the source.
                "INSERT INTO episodes(raw_log_id, content, occurred_at, verbatim) VALUES (?, ?, ?, 1)",
                (raw, item["quote"], draft["recorded_at"])).lastrowid
            key = item["target_id"]
            if item["action"] == "SUPERSEDE":
                cursor = db.execute("""
                    UPDATE memories SET status='SUPERSEDED', valid_to=?
                    WHERE id=? AND status='ACTIVE' AND valid_from<?
                """, (now, key, now))
                if not cursor.rowcount:
                    raise ValueError("Replacement must start after the previous version")
            if blob is not None:
                predecessor = key if item["action"] == "SUPERSEDE" else None
                key = db.execute("""
                    INSERT INTO memories(content,type,status,supersedes_id,valid_from,group_id)
                    VALUES (?,?,'ACTIVE',?,?,?)
                """, (item["content"], item["type"], predecessor, now, group)).lastrowid
                db.execute("INSERT INTO memories_vec(rowid,embedding) VALUES (?,?)", (key, blob))
            db.execute("INSERT INTO memory_episode_links VALUES (?,?)", (key, episode))
            ids.append(key)
        db.execute("""
            UPDATE memory_reviews SET state='APPROVED', decided_at=?, raw_log_id=?, payload=?
            WHERE id=?
        """, (now, raw, _cleared(draft), review_id))
        return {"review_id": review_id, "state": "APPROVED", "raw_log_id": raw,
                "memory_ids": ids, "retention": policy}
