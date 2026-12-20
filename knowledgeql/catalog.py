"""Fixed-parameter, read-only views of a knowledge base.

Every function here runs SQL written in this module with bound parameters, so callers
such as the local browser never forward SQL, file paths or raw-log text. Excerpts are
the linked episode quotes only; full raw logs stay inside this process.
"""

from pathlib import Path
import sqlite3
import time

from . import sources
from .embedding import Encoder, vector
from .reader import _execute, kept, source_fields
from .transpiler import Plan

TYPES = ("DECISION", "PROPOSAL", "RULE", "FACT", "GAP", "HYPOTHESIS")
STATUSES = ("CURRENT", "HISTORY", "ANY")
MAX_QUERY_CHARS = 100
MAX_TERMS = 5
MAX_DEPTH = 64

_CURRENT = "(m.status = 'ACTIVE' AND m.valid_from <= :now AND (m.valid_to IS NULL OR :now < m.valid_to))"
_HISTORY = "(m.status <> 'ACTIVE' OR (m.valid_to IS NOT NULL AND m.valid_to <= :now))"
_TYPE_ORDER = ("CASE m.type WHEN 'DECISION' THEN 0 WHEN 'PROPOSAL' THEN 1 WHEN 'RULE' THEN 2 "
               "WHEN 'FACT' THEN 3 WHEN 'GAP' THEN 4 ELSE 5 END")
_ITEM = f"""
    SELECT m.id, m.content, m.type, m.status, m.supersedes_id, m.valid_from, m.valid_to,
           m.group_id, t.name AS theme,
           (SELECT n.id FROM memories n WHERE n.supersedes_id = m.id
            ORDER BY n.valid_from, n.id LIMIT 1) AS superseded_by_id,
           (SELECT count(*) FROM memory_episode_links l WHERE l.memory_id = m.id) AS source_count,
           {_CURRENT} AS is_current,
           mt.basis, mt.stated, mt.timezone AS zone, mt.approved_at
    FROM memories m JOIN themes t ON t.id = m.group_id
    LEFT JOIN __TIMES__ mt ON mt.memory_id = m.id
"""
_NO_TIMES = """(SELECT NULL AS memory_id, NULL AS basis, NULL AS stated, NULL AS timezone,
                   NULL AS approved_at WHERE 0)"""


def _rows(path, sql, params=None):
    columns, rows = _execute(path, Plan(sql, params or {}), max_rows=10000)
    return [dict(zip(columns, row, strict=True)) for row in rows]


def _id(value, name="memory_id"):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError(f"Expected a non-negative integer {name}")
    return value


def _state(row, now):
    if row["status"] == "SUPERSEDED":
        return "superseded"
    if row["status"] == "ARCHIVED":
        return "archived"
    if row["valid_from"] > now:
        return "scheduled"
    if row["valid_to"] is not None and row["valid_to"] <= now:
        return "expired"
    return "current"


def _item(row, now):
    return {
        "id": row["id"],
        "content": row["content"],
        "type": row["type"],
        "status": row["status"],
        "state": _state(row, now),
        "theme": {"id": row["group_id"], "name": row["theme"]},
        "valid_from": row["valid_from"],
        "valid_to": row["valid_to"],
        "supersedes_id": row["supersedes_id"],
        "superseded_by_id": row["superseded_by_id"],
        "source_count": row["source_count"],
        # legacy: written before effective dates were recorded, so valid_from is when it was saved.
        "effective_basis": row["basis"] or "legacy",
        "effective_date": row["stated"],
        "effective_timezone": row["zone"],
        "approved_at": row["approved_at"],
    }


def _terms(query):
    if not isinstance(query, str):
        raise ValueError("Expected a text query")
    query = " ".join(query.split())
    if len(query) > MAX_QUERY_CHARS or "\x00" in query:
        raise ValueError(f"Keep the query under {MAX_QUERY_CHARS} characters")
    terms = list(dict.fromkeys(query.split(" "))) if query else []
    if len(terms) > MAX_TERMS:
        raise ValueError(f"Use at most {MAX_TERMS} keywords")
    return query, terms


def _keyword_clauses(terms, params):
    clauses = []
    for i, term in enumerate(terms):
        key = f"k{i}"
        if len(term) >= 3:
            # The trigram index matches substrings of three or more characters.
            params[key] = '"' + term.replace('"', '""') + '"'
            clauses.append(f"m.id IN (SELECT rowid FROM memories_fts WHERE memories_fts MATCH :{key})")
        else:
            # Shorter Chinese words such as 備份 need a literal substring match.
            escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            params[key] = f"%{escaped}%"
            clauses.append(f"m.content LIKE :{key} ESCAPE '\\'")
    return clauses


def _check_filters(theme_id, memory_type, status):
    if theme_id is not None:
        _id(theme_id, "theme_id")
    if memory_type != "ANY" and memory_type not in TYPES:
        raise ValueError("Unknown memory type")
    if status not in STATUSES:
        raise ValueError("Unknown status filter")


def index_status(path: Path) -> dict:
    """The vector row itself is the completion marker, including on pre-existing files."""
    counts = _rows(path, """
        SELECT count(*) AS total,
               count((SELECT v.rowid FROM memories_vec v WHERE v.rowid=m.id)) AS indexed
        FROM memories m
    """)[0]
    return counts | {"pending": counts["total"] - counts["indexed"]}


def search_memories(path: Path, query: str = "", theme_id: int | None = None,
                    memory_type: str = "DECISION", status: str = "CURRENT",
                    limit: int = 50, *, encoder: Encoder | None = None) -> dict:
    """Find memories by keywords, theme, type and current or historical status."""
    query, terms = _terms(query)
    _check_filters(theme_id, memory_type, status)
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Expected a limit from 1 to 200")
    now = int(time.time())
    params = {"now": now}
    base = []
    if theme_id is not None:
        params["theme"] = theme_id
        base.append("m.group_id = :theme")
    status_clause = {"CURRENT": _CURRENT, "HISTORY": _HISTORY, "ANY": None}[status]
    type_clause = None
    if memory_type != "ANY":
        params["type"] = memory_type
        type_clause = "m.type = :type"

    def where(*extra):
        clauses = base + [c for c in extra if c]
        return ("WHERE " + " AND ".join(clauses)) if clauses else ""

    params["limit"] = limit + 1
    ranked = None
    fallback = "short" if encoder is not None and query else None
    if encoder is not None and len(query) > 2:
        fallback = "encoder"
        # Score only eligible memories. A missing vector sorts first so even a
        # small LIMIT detects incomplete coverage and preserves keyword search.
        try:
            blob = vector(encoder.query(query), encoder.dimensions)
        except Exception:
            blob = None  # Optional local inference failed.
        if blob is not None:
            try:
                ranked = _rows(path, f"""
                    SELECT m.id, (SELECT vec_distance_cosine(v.embedding, :query)
                                  FROM memories_vec v WHERE v.rowid = m.id) AS distance
                    FROM memories m {where(status_clause, type_clause)}
                    ORDER BY distance ASC NULLS FIRST, m.id DESC LIMIT :limit
                """, params | {"query": blob})
            except sqlite3.OperationalError:
                ranked = None
    if ranked is not None and (not ranked or ranked[0]["distance"] is not None):
        items = _load(path, {r["id"] for r in ranked}, now)
        results = [items[r["id"]] for r in ranked]
        terms = []
        mode = "semantic"
        fallback = None
    else:
        if ranked:
            fallback = "pending"
        base.extend(_keyword_clauses(terms, params))
        rows = _rows(path, f"""{_item_sql(path)} {where(status_clause, type_clause)}
            ORDER BY is_current DESC, {_TYPE_ORDER}, m.valid_from DESC, m.id DESC LIMIT :limit""", params)
        results = [_item(r, now) for r in rows]
        mode = "keyword"
    facet_params = {k: v for k, v in params.items() if k != "limit"}
    by_type = {r["type"]: r["n"] for r in _rows(path, f"""
        SELECT m.type, count(*) AS n FROM memories m {where(status_clause)} GROUP BY m.type
    """, facet_params)}
    by_status = _rows(path, f"""
        SELECT sum({_CURRENT}) AS current, sum({_HISTORY}) AS history, count(*) AS total
        FROM memories m {where(type_clause)}
    """, facet_params)[0]
    return {
        "query": query,
        "terms": terms,
        "filters": {"theme_id": theme_id, "type": memory_type, "status": status},
        "mode": mode, "fallback": fallback, "index": index_status(path),
        "items": results[:limit],
        "truncated": len(results) > limit,
        "facets": {
            "type": {t: by_type.get(t, 0) for t in TYPES},
            "status": {"CURRENT": by_status["current"] or 0, "HISTORY": by_status["history"] or 0,
                       "ANY": by_status["total"] or 0},
        },
    }


def search_current(path: Path, query: str = "", theme_id: int | None = None,
                   memory_type: str = "DECISION", limit: int = 50) -> dict:
    """Find memories in effect now. Defaults to decisions, so proposals stay out."""
    return search_memories(path, query, theme_id, memory_type, "CURRENT", limit)


def _event_source(path):
    # Never migrate a database on a read. Older files have no event table.
    try:
        _rows(path, "SELECT id FROM memory_events LIMIT 0")
    except sqlite3.OperationalError as exc:
        if str(exc) != "no such table: memory_events":
            raise
        return """(SELECT NULL AS id, NULL AS memory_id, NULL AS proposal_id,
                          NULL AS at, NULL AS kind, NULL AS old_content, NULL AS new_content,
                          NULL AS reason, NULL AS episode_id, NULL AS old_from,
                          NULL AS new_from WHERE 0)"""
    try:
        _rows(path, "SELECT old_from FROM memory_events LIMIT 0")
    except sqlite3.OperationalError as exc:
        if str(exc) != "no such column: old_from":
            raise
        # Development builds made the table before effective dates could be corrected.
        return "(SELECT *, NULL AS old_from, NULL AS new_from FROM memory_events)"
    return "memory_events"


def _times_source(path):
    try:
        _rows(path, "SELECT memory_id FROM memory_times LIMIT 0")
    except sqlite3.OperationalError as exc:
        if str(exc) != "no such table: memory_times":
            raise
        return _NO_TIMES
    return "memory_times"


def _item_sql(path):
    return _ITEM.replace("__TIMES__", _times_source(path))


def _events(path, ids):
    params = {f"v{i}": key for i, key in enumerate(ids)}
    keys = ",".join(":" + name for name in params)
    return _rows(path, f"""
        SELECT kind,memory_id,proposal_id,at,old_content,new_content,reason,episode_id,
               old_from,new_from
        FROM {_event_source(path)}
        WHERE memory_id IN ({keys}) OR proposal_id IN ({keys})
        ORDER BY at,id
    """, params)


def get_memory(path: Path, memory_id: int) -> dict:
    """Return one memory with its theme and up to six current neighbours in that theme."""
    _id(memory_id)
    now = int(time.time())
    rows = _rows(path, f"{_item_sql(path)} WHERE m.id = :id", {"id": memory_id, "now": now})
    if not rows:
        return {"memory_id": memory_id, "found": False}
    item = _item(rows[0], now)
    item["events"] = _events(path, [memory_id])
    neighbours = _rows(path, f"""{_item_sql(path)} WHERE m.group_id = :theme AND m.id <> :id AND {_CURRENT}
        ORDER BY {_TYPE_ORDER}, m.valid_from DESC, m.id DESC LIMIT 6""",
                       {"id": memory_id, "theme": item["theme"]["id"], "now": now})
    return {"memory_id": memory_id, "found": True, "memory": item,
            "same_theme": [_item(r, now) for r in neighbours]}


def get_history(path: Path, memory_id: int) -> dict:
    """Follow supersedes_id back to the first version, then list every later version."""
    _id(memory_id)
    now = int(time.time())
    params = {"id": memory_id, "now": now, "depth": MAX_DEPTH}
    exists = _rows(path, "SELECT 1 AS ok FROM memories WHERE id = :id", {"id": memory_id})
    if not exists:
        return {"memory_id": memory_id, "found": False, "versions": []}
    rows = _rows(path, f"""
        WITH RECURSIVE back(id, depth) AS (
            SELECT :id, 0
            UNION
            SELECT m.supersedes_id, b.depth + 1 FROM memories m JOIN back b ON m.id = b.id
            WHERE m.supersedes_id IS NOT NULL AND b.depth < :depth
        ),
        root(id) AS (SELECT id FROM back ORDER BY depth DESC LIMIT 1),
        chain(id, depth) AS (
            SELECT id, 0 FROM root
            UNION
            SELECT m.id, c.depth + 1 FROM memories m JOIN chain c ON m.supersedes_id = c.id
            WHERE c.depth < :depth
        )
        {_item_sql(path)} WHERE m.id IN (SELECT id FROM chain)
        ORDER BY m.valid_from, m.id
    """, params)
    versions = [_item(r, now) | {"selected": r["id"] == memory_id} for r in rows]
    current = [v["id"] for v in versions if v["state"] == "current"]
    return {"memory_id": memory_id, "found": True,
            "current_id": current[-1] if current else None, "versions": versions,
            "events": _events(path, [v["id"] for v in versions])}


def get_excerpt(path: Path, memory_id: int) -> dict:
    """Return the linked quotes for one memory, never the surrounding raw log.

    A quote counts as an excerpt only when it appears verbatim in its raw log, or, when only
    a reference to the source was kept, when it was checked word for word on storage. Older
    imports may hold a label such as "Revision" instead; those are reported as
    not verbatim so a reader does not mistake them for the original words.
    Withhold episodes that would reproduce the full stored record.
    """
    _id(memory_id)
    if not _rows(path, "SELECT 1 AS ok FROM memories WHERE id = :id", {"id": memory_id}):
        return {"memory_id": memory_id, "found": False, "status": "not_found", "excerpts": []}
    rows = _rows(path, f"""
        SELECT l.episode_id, e.id IS NOT NULL AS has_episode, e.content AS quote, e.occurred_at,
               e.raw_log_id, r.id IS NOT NULL AS has_log, r.recorded_at, r.content AS log,
               {source_fields(path)}
        FROM memory_episode_links l
        LEFT JOIN episodes e ON e.id = l.episode_id
        LEFT JOIN raw_logs r ON r.id = e.raw_log_id
        WHERE l.memory_id = :id ORDER BY e.occurred_at, l.episode_id
    """, {"id": memory_id})
    excerpts = []
    for row in rows:
        quote = row["quote"] or ""
        if not row["has_episode"] or not row["has_log"]:
            kind = "unavailable"
        elif row["log"] is None:
            kind = "verbatim" if row["verbatim"] == 1 and quote.strip() else "not_verbatim"
        elif row["log"].strip() and row["log"].strip() in quote:
            # A legacy episode can contain the entire record, even as a label.
            kind = "whole_record"
        elif quote.strip() and quote in row["log"]:
            kind = "verbatim"
        else:
            kind = "not_verbatim"
        excerpts.append({
            "episode_id": row["episode_id"],
            "raw_log_id": row["raw_log_id"] if row["has_log"] else None,
            "occurred_at": row["occurred_at"],
            "recorded_at": row["recorded_at"],
            "kind": kind,
            "kept": kept(row["raw_log_id"] if row["has_log"] else None, row["log"],
                         1 if kind == "verbatim" else 0),
            "reference": row["reference"],
            "metadata": sources.read(row["details"]),
            # Only a verbatim quote is offered as cited text. Other labels stay separate.
            "text": quote if kind == "verbatim" else None,
            "label": quote if kind == "not_verbatim" and quote.strip() else None,
        })
    kinds = {e["kind"] for e in excerpts}
    if not excerpts:
        status = "no_source"
    elif "verbatim" in kinds:
        status = "available"
    elif kinds == {"unavailable"}:
        status = "unavailable"
    else:
        status = "no_excerpt"
    return {"memory_id": memory_id, "found": True, "status": status, "excerpts": excerpts}


def _linked_sources(path, source_id=None):
    # Only sources cited by a memory are visible. Never select raw or episode text.
    params = {} if source_id is None else {"id": source_id}
    condition = "" if source_id is None else "WHERE r.id = :id"
    rows = _rows(path, f"""
        SELECT r.id, r.recorded_at, {source_fields(path)},
               count(DISTINCT m.id) AS memory_count
        FROM raw_logs r JOIN episodes e ON e.raw_log_id = r.id
        JOIN memory_episode_links l ON l.episode_id = e.id
        JOIN memories m ON m.id = l.memory_id
        {condition} GROUP BY r.id ORDER BY r.recorded_at DESC, r.id DESC
    """, params)
    for row in rows:
        row.pop("verbatim")
        if source_id is None:
            row.pop("sha256")
        row["metadata"] = sources.read(row.pop("details"))
    return rows


def list_sources(path: Path) -> dict:
    return {"sources": _linked_sources(path)}


def get_source(path: Path, source_id: int) -> dict:
    _id(source_id, "source_id")
    rows = _linked_sources(path, source_id)
    if not rows:
        return {"source_id": source_id, "found": False}
    now = int(time.time())
    linked = _rows(path, f"""{_item_sql(path)} WHERE m.id IN (
        SELECT l.memory_id FROM memory_episode_links l
        JOIN episodes e ON e.id = l.episode_id WHERE e.raw_log_id = :id
    ) ORDER BY is_current DESC, {_TYPE_ORDER}, m.valid_from DESC, m.id DESC""",
                   {"id": source_id, "now": now})
    return {"found": True, "source": rows[0], "items": [_item(r, now) for r in linked]}


def list_themes(path: Path) -> dict:
    """List themes with counts of current decisions, proposals, other entries and history."""
    now = int(time.time())
    themes = _rows(path, f"""
        SELECT t.id, t.name,
               coalesce(sum(m.type = 'DECISION' AND {_CURRENT}), 0) AS decisions,
               coalesce(sum(m.type = 'PROPOSAL' AND {_CURRENT}), 0) AS proposals,
               coalesce(sum(m.type NOT IN ('DECISION', 'PROPOSAL') AND {_CURRENT}), 0) AS others,
               coalesce(sum(m.id IS NOT NULL AND {_HISTORY}), 0) AS history
        FROM themes t LEFT JOIN memories m ON m.group_id = t.id
        GROUP BY t.id, t.name ORDER BY t.id
    """, {"now": now})
    return {"themes": themes}


def get_theme(path: Path, theme_id: int) -> dict:
    """Return one theme, its related themes, current memories and earlier versions."""
    _id(theme_id, "theme_id")
    now = int(time.time())
    rows = _rows(path, "SELECT id, name FROM themes WHERE id = :id", {"id": theme_id})
    if not rows:
        return {"theme_id": theme_id, "found": False}
    edges = _rows(path, """
        SELECT 'out' AS direction, e.edge_type, t.id, t.name FROM theme_edges e
        JOIN themes t ON t.id = e.to_group_id WHERE e.from_group_id = :id AND t.id <> :id
        UNION
        SELECT 'in', e.edge_type, t.id, t.name FROM theme_edges e
        JOIN themes t ON t.id = e.from_group_id WHERE e.to_group_id = :id AND t.id <> :id
        ORDER BY 3, 2, 1
    """, {"id": theme_id})
    related = {}
    for edge in edges:
        key = (edge["id"], edge["edge_type"])
        if key in related:
            related[key]["direction"] = "both"
        else:
            related[key] = edge
    params = {"theme": theme_id, "now": now}
    current = _rows(path, f"""{_item_sql(path)} WHERE m.group_id = :theme AND {_CURRENT}
        ORDER BY {_TYPE_ORDER}, m.valid_from DESC, m.id DESC""", params)
    history = _rows(path, f"""{_item_sql(path)} WHERE m.group_id = :theme AND NOT {_CURRENT}
        ORDER BY m.valid_from DESC, m.id DESC""", params)
    return {"theme_id": theme_id, "found": True, "theme": rows[0],
            "related": list(related.values()),
            "current": [_item(r, now) for r in current],
            "history": [_item(r, now) for r in history]}


def recent_changes(path: Path, limit: int = 30) -> dict:
    """List additions, replacements and closures, newest first.

    A replaced version shows up once, as part of its successor's "replaced" event.
    """
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Expected a limit from 1 to 200")
    now = int(time.time())
    events = _rows(path, f"""
        WITH log AS (SELECT * FROM {_event_source(path)}),
             times AS (SELECT * FROM {_times_source(path)})
        SELECT m.id,
               -- A backdated memory is listed when it was approved, not when it took effect.
               coalesce((SELECT approved_at FROM times WHERE memory_id=m.id), m.valid_from) AS at,
               CASE WHEN m.supersedes_id IS NULL THEN 'added' ELSE 'replaced' END AS kind,
               NULL AS proposal_id, NULL AS reason, NULL AS old_content,
               (SELECT old_content FROM log WHERE memory_id=m.id AND kind='corrected'
                ORDER BY id LIMIT 1) AS new_content, 0 AS seq,
               NULL AS old_from, NULL AS new_from
        FROM memories m WHERE m.valid_from <= :now
          AND NOT EXISTS (SELECT 1 FROM log WHERE memory_id=m.id AND kind='accepted')
        UNION ALL
        SELECT m.id, m.valid_to,
               CASE m.status WHEN 'ARCHIVED' THEN 'archived'
                             WHEN 'SUPERSEDED' THEN 'superseded' ELSE 'expired' END,
               NULL,NULL,NULL,NULL,0,NULL,NULL
        FROM memories m
        WHERE m.valid_to IS NOT NULL AND m.valid_to <= :now
          AND NOT EXISTS (SELECT 1 FROM memories n WHERE n.supersedes_id = m.id)
          AND NOT EXISTS (SELECT 1 FROM log WHERE proposal_id=m.id)
        UNION ALL
        SELECT memory_id, at, kind, proposal_id, reason, old_content, new_content, id,
               old_from, new_from
        FROM log WHERE at <= :now
        ORDER BY at DESC, seq DESC, id DESC LIMIT :limit
    """, {"now": now, "limit": limit})
    ids = {e["id"] for e in events}
    items = _load(path, ids, now)
    previous = {items[i]["supersedes_id"] for i in ids if items[i]["supersedes_id"] is not None}
    items |= _load(path, previous - ids, now)
    result = []
    for event in events:
        memory = items[event["id"]]
        previous = items.get(memory["supersedes_id"]) if event["kind"] == "replaced" else None
        if event["new_content"] is not None:
            memory = memory | {"content": event["new_content"]}
        result.append({"at": event["at"], "kind": event["kind"], "memory": memory,
                       "effective_at": memory["valid_from"],
                       "previous": previous, "proposal_id": event["proposal_id"],
                       "reason": event["reason"], "old_content": event["old_content"],
                       "old_from": event["old_from"], "new_from": event["new_from"]})
    return {"changes": result}


def _load(path, ids, now):
    if not ids:
        return {}
    params = {f"i{n}": key for n, key in enumerate(sorted(ids))}
    params["now"] = now
    placeholders = ", ".join(":" + k for k in params if k != "now")
    rows = _rows(path, f"{_item_sql(path)} WHERE m.id IN ({placeholders})", params)
    return {r["id"]: _item(r, now) for r in rows}


def overview(path: Path) -> dict:
    """Summarise the knowledge base for a home page."""
    now = int(time.time())
    totals = _rows(path, f"""
        SELECT coalesce(sum(m.type = 'DECISION' AND {_CURRENT}), 0) AS decisions,
               coalesce(sum(m.type = 'PROPOSAL' AND {_CURRENT}), 0) AS proposals,
               coalesce(sum(m.type NOT IN ('DECISION', 'PROPOSAL') AND {_CURRENT}), 0) AS others,
               coalesce(sum({_HISTORY}), 0) AS history,
               max(max(m.valid_from), coalesce(max(m.valid_to), 0)) AS updated_at
        FROM memories m WHERE m.valid_from <= :now
    """, {"now": now})[0]
    decisions = _rows(path, f"""{_item_sql(path)} WHERE m.type = 'DECISION' AND {_CURRENT}
        ORDER BY m.group_id, m.valid_from DESC, m.id DESC""", {"now": now})
    by_theme = {}
    for row in decisions:
        by_theme.setdefault(row["group_id"], []).append(_item(row, now))
    themes = list_themes(path)["themes"]
    for theme in themes:
        theme["current_decisions"] = by_theme.get(theme["id"], [])
    recent = recent_changes(path, 8)["changes"]
    if recent:
        totals["updated_at"] = max(totals["updated_at"] or 0, recent[0]["at"])
    return {"totals": totals | {"themes": len(themes)}, "themes": themes,
            "recent": recent, "index": index_status(path)}
