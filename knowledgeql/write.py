"""Human-reviewed changes. No write operations are registered as MCP tools."""

from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from difflib import unified_diff
import hashlib
import json
from pathlib import Path
from secrets import token_hex
import sqlite3
import time
import re
from typing import Literal
from unicodedata import normalize

from . import cloud, sources, RETENTION, initialize, load_vec
from .embedding import Encoder, LocalE5, vector
from pydantic import Field

from .extraction import MAX_CHANGES, Claim, extract
from .meetings import outline
from .redact import LABELS, Rules, Table, find
from .upgrade import index_dimensions, require_writable
from .catalog import index_status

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


# Optional on existing format-2 databases. Created in the approval transaction.
EVENTS = """
CREATE TABLE IF NOT EXISTS memory_events (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('corrected', 'accepted')),
    memory_id INTEGER NOT NULL REFERENCES memories,
    proposal_id INTEGER UNIQUE REFERENCES memories,
    episode_id INTEGER NOT NULL UNIQUE REFERENCES episodes,
    at INTEGER NOT NULL,
    old_content TEXT NOT NULL,
    new_content TEXT NOT NULL,
    reason TEXT,
    old_from INTEGER,
    new_from INTEGER,
    CHECK ((kind='corrected' AND reason IS NOT NULL AND proposal_id IS NULL)
        OR (kind='accepted' AND reason IS NULL AND proposal_id IS NOT NULL))
) STRICT
"""


# Optional. One row per memory approved from v0.3 on; a memory without one is older data
# whose valid_from was taken from the time it was written.
TIMES = """
CREATE TABLE IF NOT EXISTS memory_times (
    memory_id INTEGER PRIMARY KEY REFERENCES memories,
    basis TEXT NOT NULL CHECK(basis IN ('approved','stated','unknown')),
    stated TEXT,
    timezone TEXT,
    approved_at INTEGER,
    CHECK ((basis='stated') = (stated IS NOT NULL AND timezone IS NOT NULL))
) STRICT
"""


class ManualClaim(Claim):
    """Only a human can choose correction, proposal acceptance or an effective date."""
    action: Literal["ADD", "DUPLICATE", "SUPERSEDE", "CORRECT", "ACCEPT"]
    reason: str = ""
    # "" takes effect on approval, "unknown" is marked for confirmation, or YYYY-MM-DD.
    effective: str = Field(default="", max_length=32)
    timezone: str = Field(default="", max_length=32)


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
    # A correction followed by its reversal must still invalidate older drafts.
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='memory_events'").fetchone():
        revisions = dict(db.execute("""
            SELECT e.memory_id, max(e.id) FROM memory_events e
            JOIN memories m ON e.memory_id=m.id WHERE m.group_id=? AND e.kind='corrected'
            GROUP BY e.memory_id
        """, (group,)))
        for item in current:
            if item["id"] in revisions:
                item["revision"] = revisions[item["id"]]
    return current, _hash(_json([theme[0], current]))


def _key(kind, text):
    return kind, " ".join(normalize("NFC", text).split())


class InvalidChange(ValueError):
    """A change that fails a check. index and reason never repeat the submitted text."""

    def __init__(self, message: str, index: int | None = None, reason: str = "invalid"):
        super().__init__(message if index is None else f"{message} (change {index + 1})")
        self.index = index
        self.reason = reason


class QuoteMismatch(InvalidChange):
    def __init__(self, message: str, index: int | None = None):
        super().__init__(message, index, "quote")


class SensitiveText(InvalidChange):
    def __init__(self, message: str, index: int | None = None):
        super().__init__(message, index, "sensitive")


class OverlapUnconfirmed(ValueError):
    """Approval would change past validity periods that the reviewer has not confirmed."""

    def __init__(self, affected):
        self.affected = affected
        super().__init__("This draft changes the validity period of memories "
                         + ", ".join(f"#{i}" for i in affected)
                         + "; check them and approve again with the overlap confirmation")


class StaleReview(ValueError):
    def __init__(self, delta):
        self.delta = delta
        super().__init__(f"Stale review; reject it and import again. Changes: {delta}")


def _check_group(db, draft, now):
    current, snapshot = _snapshot(db, draft["group_id"], now)
    if snapshot != draft["snapshot"]:
        delta = {}
        if "candidates" in draft:
            old = {m["id"]: m for m in draft["candidates"]}
            new = {m["id"]: m for m in current}
            delta = dict(added=sorted(new.keys() - old.keys()), ended=sorted(old.keys() - new.keys()),
                         corrected=sorted(k for k in old.keys() & new.keys()
                                          if old[k].get("revision") != new[k].get("revision")))
        raise StaleReview(delta)
    return {m["id"]: m for m in current}


ZONE = re.compile(r"([+-])(0\d|1[0-4]):(00|30|45)")


def _start(item, index, now):
    """Turn a stated effective date into the instant it began in the given UTC offset."""
    effective = item.pop("effective", "") or ""
    zone = item.pop("timezone", "") or ""
    if not effective:
        if zone:
            raise InvalidChange("A time zone needs an effective date", index, "date")
        return
    if effective == "unknown":
        if zone or item["action"] in ("CORRECT", "DUPLICATE"):
            raise InvalidChange("Only new memories can have an unknown effective date", index, "date")
        item["effective"] = effective
        return
    match = ZONE.fullmatch(zone)
    try:
        day = date.fromisoformat(effective)
        valid = day.isoformat() == effective and day.year >= 1971
    except ValueError:
        valid = False
    if not valid or not match or item["action"] == "DUPLICATE":
        raise InvalidChange("Expected an effective date YYYY-MM-DD with a UTC offset such as +08:00",
                            index, "date")
    offset = timedelta(hours=int(match[2]), minutes=int(match[3]))
    start = datetime(day.year, day.month, day.day,
                     tzinfo=timezone(-offset if match[1] == "-" else offset))
    if int(start.timestamp()) > now:
        raise InvalidChange("The effective date cannot be later than today", index, "date")
    item.update(effective=effective, timezone=zone, valid_from=int(start.timestamp()))


def changes(source: str, current: list[dict], claims: list[Claim], now: int | None = None) -> list[dict]:
    now = int(time.time()) if now is None else now
    active = {m["id"]: m for m in current}
    existing = {}
    for m in current:
        existing.setdefault(_key(m["type"], m["content"]), []).append(m["id"])
    seen, targets, result = set(), set(), []
    for index, claim in enumerate(claims):
        item = claim.model_dump()
        if item.get("reason"):
            item["reason"] = item["reason"].strip()
        else:
            item.pop("reason", None)
        text = item["content"] = claim.content.strip()
        _start(item, index, now)
        quote = claim.quote
        if quote not in source and quote.endswith((".", "。")):
            # Only repair a single added period at the end of a complete line.
            candidate = quote[:-1]
            if source.splitlines().count(candidate) == 1 and source.count(candidate) == 1:
                item["quote"] = quote = candidate
        if not text or "\x00" in text or not quote.strip() or quote not in source:
            raise QuoteMismatch("Every claim needs text and an exact source quote", index)
        key = _key(claim.type, text)
        if key[1] in seen:
            raise InvalidChange("Repeated or inconsistently classified claim within extraction",
                                index, "repeated")
        seen.add(key[1])
        if claim.action == "ADD" and claim.target_id != 0:
            raise InvalidChange("ADD cannot target an existing memory", index, "target")
        # A correction may keep the wording and only fix when the memory took effect.
        redate = (claim.action == "CORRECT" and "valid_from" in item
                  and existing.get(key) == [claim.target_id])
        if key in existing and not redate:
            if (len(existing[key]) != 1 or claim.action in ("SUPERSEDE", "CORRECT", "ACCEPT") or
                    (claim.action == "DUPLICATE" and claim.target_id != existing[key][0])):
                raise InvalidChange("Ambiguous duplicate or conflicting replacement", index,
                                    "duplicate")
            item.update(action="DUPLICATE", target_id=existing[key][0])
        target = item["target_id"]
        before = None
        if item["action"] != "ADD":
            before = active.get(target)
            required = "PROPOSAL" if claim.action == "ACCEPT" else claim.type
            if (not before or before["type"] != required or target in targets
                    or (claim.action == "ACCEPT" and claim.type != "DECISION")):
                raise InvalidChange("Unknown, mismatched or repeated target", index, "target")
            targets.add(target)
            start = item.get("valid_from")
            if start is not None and (
                    (claim.action != "CORRECT" and start <= before["valid_from"])
                    or (before.get("valid_to") is not None and start >= before["valid_to"])):
                raise InvalidChange("The effective date must fall after the start of the version "
                                    "it replaces", index, "overlap")
        item["before"] = before
        # A duplicate adds evidence only, so its stored content stays unchanged.
        old = before["content"] if before else ""
        new = old if item["action"] == "DUPLICATE" else text
        item["diff"] = list(unified_diff(old.splitlines(), new.splitlines(),
                                          fromfile="before", tofile="after", lineterm=""))
        result.append(item)
    if not result:
        raise InvalidChange("No claims to review", None, "empty")
    return result


def _predecessor(db, memory_id):
    """The version this memory ended, if any: a replaced version or an accepted proposal."""
    row = db.execute("SELECT supersedes_id FROM memories WHERE id=?", (memory_id,)).fetchone()
    if row and row[0] is not None:
        return row[0]
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='memory_events'").fetchone():
        row = db.execute("SELECT proposal_id FROM memory_events WHERE memory_id=? AND kind='accepted'",
                         (memory_id,)).fetchone()
        if row:
            return row[0]
    return None


def _affects(db, items):
    """List each version whose past validity period an approval would change. Only ids and
    times, so masked drafts never carry unmasked text from the database."""
    for index, item in enumerate(items):
        start = item.get("valid_from")
        affects = []
        if start is not None and item["action"] in ("SUPERSEDE", "ACCEPT"):
            affects.append(dict(id=item["target_id"], field="valid_to", before=None, after=start))
        elif start is not None and item["action"] == "CORRECT":
            old = item["before"]["valid_from"]
            if old != start:
                affects.append(dict(id=item["target_id"], field="valid_from", before=old, after=start))
                previous = _predecessor(db, item["target_id"])
                if previous is not None:
                    row = db.execute("SELECT valid_from, valid_to FROM memories WHERE id=?",
                                     (previous,)).fetchone()
                    if row and row[1] == old:
                        if start <= row[0]:
                            raise InvalidChange("The effective date must fall after the start of "
                                                "the previous version", index, "overlap")
                        affects.append(dict(id=previous, field="valid_to", before=old, after=start))
        item["affects"] = affects
    return items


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


def _prepare(path, file, group, model, port, rules, metadata, provider=None):
    """Mask the source and candidates in memory. Nothing is sent or stored here."""
    if provider is not None and model is not None:
        raise ValueError("Choose a local model or one external provider")
    if model is not None and (not model.strip() or not 1 <= port <= 65535):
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
        destination=None if model is None else dict(
            url=f"http://127.0.0.1:{port}/v1/chat/completions", model=model),
    )
    if provider is not None:
        preview["destination"] = cloud.destination(provider)
    elif model is not None and (points := outline(masked)):
        preview["meeting"] = dict(points=len(points), classify=sum(p.kind is None for p in points))
    return preview, _hash(_json([preview, {k: v for k, v in fields.items() if v}])), table


def preview(path: Path, file: Path | bytes, group: int, model: str | None, port: int,
            rules: Rules | None = None, *, metadata: dict | None = None,
            provider: str | None = None) -> dict:
    """Show what an import would send and to where, without sending or saving anything."""
    shown, confirm, _ = _prepare(path, file, group, model, port, rules, metadata, provider)
    if provider is not None:
        step = ("Check the masked source and existing memories. Repeat with --provider " + provider +
                " --confirm DIGEST to send them externally. API charges may apply.")
    elif model is None:
        step = "Use --manual --changes FILE --confirm DIGEST after checking the preview."
    elif "meeting" in shown:
        step = ("Check the masked minutes. Repeat with --confirm DIGEST to classify individual notes "
                "locally without sending existing memories.")
    else:
        step = ("Check the masked source and the candidates. To send them, run the same "
                "import again with --confirm and this digest.")
    return {**shown, "sent": False, "saved": False, "confirm": confirm, "next": step}


def stage(path: Path, file: Path | bytes, group: int, model: str | None, port: int, confirm: str,
          rules: Rules | None = None, *, metadata: dict | None = None,
          items: list | None = None, provider: str | None = None) -> dict:
    shown, digest, table = _prepare(path, file, group, model, port, rules, metadata, provider)
    if confirm != digest:
        raise ValueError("The preview no longer matches; run import without --confirm and "
                         "check it again. Nothing was sent.")
    masked, candidates = shown["source"], shown["candidates"]
    if model is None and provider is None:
        claims = _manual_claims(items, rules)
    else:
        if items is not None:
            raise ValueError("Manual changes require a manual preview")
        if provider is not None:
            target = shown["destination"]
            claims = cloud.extract(masked, candidates, target)
            model = provider + "/" + target["model"]
        else:
            claims = extract(masked, candidates, model, port)
        for claim in claims:
            found = table.leaks(claim.content) or table.leaks(claim.quote)
            if found:
                raise ValueError("The model output contains text that looks like "
                                 + ", ".join(LABELS[k] for k in found) + "; nothing was saved")
    now = int(time.time())
    staged = changes(masked, candidates, claims, now)
    with _connect(path, write=True) as db:
        db.execute(REVIEWS)
        if _snapshot(db, group, int(time.time()))[1] != shown["snapshot"]:
            raise ValueError("Group changed during extraction; import again")
        payload = _json(dict(source=masked, group_id=group, model=model, recorded_at=now,
                             nonce=token_hex(16), masked=shown["masked"],
                             source_file=shown["source_file"], metadata=shown["metadata"],
                             snapshot=shown["snapshot"], candidates=candidates,
                             changes=_affects(db, staged)))
        digest = _hash(payload)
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
                      source_file=draft.get("source_file"), revisions=draft.get("revisions", 0),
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


def candidates(draft: dict) -> list[dict]:
    """The masked memories this draft was compared with. Never read back from the database,
    whose copies are not masked. Drafts staged before candidates were stored offer only the
    memories their changes already name."""
    if "candidates" in draft:
        return draft["candidates"]
    return list({c["before"]["id"]: c["before"] for c in draft["changes"] if c.get("before")}.values())


def _manual_claims(items: list, rules: Rules | None) -> list[Claim]:
    if not isinstance(items, list) or len(items) > MAX_CHANGES:
        raise InvalidChange(f"Expected a list of at most {MAX_CHANGES} changes")
    claims = []
    for index, item in enumerate(items):
        try:
            claims.append(ManualClaim.model_validate(item))
        except ValueError:
            raise InvalidChange("Each change needs quote, type, content, action and target_id",
                                index, "shape") from None
    rules = rules or Rules()
    for index, claim in enumerate(claims):
        # Placeholders are fine; new text that looks like a secret is not.
        if claim.action == "CORRECT":
            if not claim.reason.strip() or len(claim.reason) > 500 or "\x00" in claim.reason:
                raise InvalidChange("Correction requires a reason of 1–500 characters", index, "reason")
        elif "reason" in claim.model_fields_set:
            raise InvalidChange("Only corrections can have a reason", index, "shape")
        if find(claim.content, rules) or find(claim.reason, rules):
            raise SensitiveText("Content looks like a key, IP, internal URL, customer code or "
                                "masked text; use the placeholder instead", index)
    return claims


def revise(path: Path, review_id: int, digest: str, items: list, rules: Rules | None = None) -> dict:
    """Replace a pending draft's changes after a person edits them. Every change is checked
    again against the masked source, and the old digest stops working."""
    claims = _manual_claims(items, rules)
    with _connect(path, write=True) as db:
        draft = _pending(db, review_id, digest)
        _check_group(db, draft, int(time.time()))
        draft.update(changes=_affects(db, changes(draft["source"], candidates(draft), claims)),
                     nonce=token_hex(16), revisions=draft.get("revisions", 0) + 1,
                     revised_at=int(time.time()))
        payload = _json(draft)
        new = _hash(payload)
        db.execute("UPDATE memory_reviews SET payload=?, digest=? WHERE id=? AND state='PENDING'",
                   (payload, new, review_id))
        return {"review_id": review_id, "state": "PENDING", "digest": new,
                "revisions": draft["revisions"], "changes": draft["changes"]}


def _pending(db, review_id, digest):
    row = _review(db, review_id)
    if row["state"] != "PENDING" or digest != row["digest"]:
        raise ValueError("Expected a pending review with the reviewed digest")
    return json.loads(row["payload"])


def _affected(draft):
    return sorted({a["id"] for item in draft["changes"] for a in item.get("affects", [])})


def _events_table(db):
    db.execute(EVENTS)
    db.execute("CREATE INDEX IF NOT EXISTS events_by_memory ON memory_events(memory_id,kind)")
    # Tables made by earlier development builds lack the effective-date columns.
    columns = {row[1] for row in db.execute("PRAGMA table_info(memory_events)")}
    for name in ("old_from", "new_from"):
        if name not in columns:
            db.execute(f"ALTER TABLE memory_events ADD COLUMN {name} INTEGER")


def approve(path: Path, review_id: int, digest: str, encoder: Encoder | None = None,
            *, overlap: bool = False) -> dict:
    """overlap confirms that the listed past validity periods may change."""
    with _connect(path) as db:
        draft = _pending(db, review_id, digest)
    if _affected(draft) and not overlap:
        raise OverlapUnconfirmed(_affected(draft))
    # Inference must not hold a SQLite write lock.
    vectors = []
    pending = 0
    for item in draft["changes"]:
        # A duplicate or a date-only correction keeps the text, so its vector stays valid.
        unchanged = item["action"] == "DUPLICATE" or (
            item["action"] == "CORRECT" and item["content"] == item["before"]["content"])
        if unchanged or encoder is None:
            vectors.append(None)
            if not unchanged:
                pending += 1
        else:
            vectors.append(vector(encoder.passage(item["content"]), encoder.dimensions))

    with _connect(path, write=True) as db:
        _pending(db, review_id, digest)
        now = int(time.time())
        group = draft["group_id"]
        active = _check_group(db, draft, now)
        for item in draft["changes"]:
            if item["action"] == "ADD":
                continue
            target = active.get(item["target_id"])
            required = "PROPOSAL" if item["action"] == "ACCEPT" else item["type"]
            if not target or target["type"] != required:
                raise StaleReview({})
        # Earlier versions can only change through an approval that also changes the snapshot.
        expected = [item.get("affects", []) for item in draft["changes"]]
        recheck = _affects(db, deepcopy(draft["changes"]))
        if [item["affects"] for item in recheck] != expected:
            raise StaleReview({})
        timed = any(item["action"] != "DUPLICATE" for item in draft["changes"])
        if timed:
            db.execute(TIMES)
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
            target = key = item["target_id"]
            action = item["action"]
            stated = item.get("valid_from")
            begin = now if stated is None else stated
            old_from = new_from = None
            if action in ("SUPERSEDE", "ACCEPT"):
                status = "ARCHIVED" if action == "ACCEPT" else "SUPERSEDED"
                cursor = db.execute("""
                    UPDATE memories SET status=?, valid_to=?
                    WHERE id=? AND group_id=? AND status='ACTIVE' AND valid_from<?
                """, (status, begin, key, group, begin))
                if not cursor.rowcount:
                    raise ValueError("The new decision or version must start after the previous one")
            if action == "CORRECT":
                if item["content"] != item["before"]["content"]:
                    # The update trigger replaces the FTS entry and removes the old vector.
                    db.execute("UPDATE memories SET content=? WHERE id=?", (item["content"], key))
                if stated is not None:
                    old_from, new_from = item["before"]["valid_from"], stated
                    for affected in item["affects"]:
                        if affected["field"] == "valid_to":
                            cursor = db.execute("""
                                UPDATE memories SET valid_to=? WHERE id=? AND valid_to=? AND valid_from<?
                            """, (stated, affected["id"], affected["before"], stated))
                            if not cursor.rowcount:
                                raise StaleReview({})
                    cursor = db.execute("""
                        UPDATE memories SET valid_from=? WHERE id=? AND valid_from=?
                          AND (valid_to IS NULL OR valid_to>?)
                    """, (stated, key, old_from, stated))
                    if not cursor.rowcount:
                        raise StaleReview({})
                    db.execute("""
                        INSERT INTO memory_times(memory_id,basis,stated,timezone,approved_at)
                        VALUES (?,'stated',?,?,NULL)
                        ON CONFLICT(memory_id) DO UPDATE
                        SET basis='stated', stated=excluded.stated, timezone=excluded.timezone
                    """, (key, item["effective"], item["timezone"]))
            elif action != "DUPLICATE":
                predecessor = key if action == "SUPERSEDE" else None
                key = db.execute("""
                    INSERT INTO memories(content,type,status,supersedes_id,valid_from,group_id)
                    VALUES (?,?,'ACTIVE',?,?,?)
                """, (item["content"], item["type"], predecessor, begin, group)).lastrowid
                basis = ("stated" if stated is not None
                         else "unknown" if item.get("effective") == "unknown" else "approved")
                db.execute("INSERT INTO memory_times VALUES (?,?,?,?,?)",
                           (key, basis, item.get("effective") if stated is not None else None,
                            item.get("timezone") if stated is not None else None, now))
            if blob is not None:
                db.execute("INSERT INTO memories_vec(rowid,embedding) VALUES (?,?)", (key, blob))
            if action in ("CORRECT", "ACCEPT"):
                _events_table(db)
                db.execute("""
                    INSERT INTO memory_events(kind,memory_id,proposal_id,episode_id,at,
                                              old_content,new_content,reason,old_from,new_from)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                """, ("corrected" if action == "CORRECT" else "accepted", key,
                      target if action == "ACCEPT" else None, episode, now,
                      item["before"]["content"], item["content"], item.get("reason"),
                      old_from, new_from))
            db.execute("INSERT INTO memory_episode_links VALUES (?,?)", (key, episode))
            ids.append(key)
        db.execute("""
            UPDATE memory_reviews SET state='APPROVED', decided_at=?, raw_log_id=?, payload=?
            WHERE id=?
        """, (now, raw, _cleared(draft), review_id))
        return {"review_id": review_id, "state": "APPROVED", "raw_log_id": raw,
                "memory_ids": ids, "retention": policy, "pending": pending}


def rebuild_index(path: Path, encoder: Encoder | None) -> dict:
    """Fill missing vectors only. Keep completed work if a later inference fails."""
    if encoder is None:
        raise ValueError("Use --model with the same E5 model as the vector index")
    with _connect(path) as db:
        require_writable(db)
        if index_dimensions(db) != encoder.dimensions:
            raise ValueError("Encoder dimensions do not match the vector index")
        # Bound this run. New approvals can be picked up on the next pass.
        last = db.execute("SELECT max(id) FROM memories").fetchone()[0]

    indexed = skipped = 0
    after = None
    while last is not None:
        with _connect(path) as db:
            batch = db.execute("""
                SELECT m.id, m.content FROM memories m
                WHERE m.id BETWEEN ? AND ?
                  AND NOT EXISTS (SELECT 1 FROM memories_vec v WHERE v.rowid=m.id)
                  AND NOT EXISTS (SELECT 1 FROM legacy_pending p WHERE p.memory_id=m.id)
                ORDER BY m.id LIMIT 64
            """, (after + 1 if after is not None else -(2**63), last)).fetchall()
        if not batch:
            break
        for key, content in batch:
            # No database transaction during inference. A correction or another
            # worker may win the race before we reacquire the writer lock.
            try:
                blob = vector(encoder.passage(content), encoder.dimensions)
            except Exception:
                raise ValueError(f"Vector encoding failed for memory #{key} after {indexed} writes. "
                                 "Check the model and retry rebuild-index.") from None
            with _connect(path, write=True) as db:
                eligible = db.execute("""
                    SELECT 1 FROM memories m WHERE m.id=? AND m.content=?
                      AND NOT EXISTS (SELECT 1 FROM memories_vec v WHERE v.rowid=m.id)
                      AND NOT EXISTS (SELECT 1 FROM legacy_pending p WHERE p.memory_id=m.id)
                """, (key, content)).fetchone()
                if eligible:
                    db.execute("INSERT INTO memories_vec(rowid,embedding) VALUES (?,?)", (key, blob))
                    indexed += 1
                else:
                    skipped += 1
        after = batch[-1]["id"]
        if after == last:
            break

    with _connect(path) as db:
        pending, blocked = db.execute("""
            SELECT count(*), count(p.memory_id) FROM memories m
            LEFT JOIN legacy_pending p ON p.memory_id=m.id
            WHERE NOT EXISTS (SELECT 1 FROM memories_vec v WHERE v.rowid=m.id)
        """).fetchone()
    return {"indexed": indexed, "skipped": skipped, "pending": pending, "blocked": blocked}
