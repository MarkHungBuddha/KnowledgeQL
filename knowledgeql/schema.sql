-- content is NULL when only a reference was kept (the default retention policy).
-- sha256 identifies the original file, so a copy kept elsewhere can be matched.
CREATE TABLE raw_logs (
    id INTEGER PRIMARY KEY,
    content TEXT,
    recorded_at INTEGER NOT NULL,
    reference TEXT,
    sha256 TEXT CHECK (sha256 IS NULL OR length(sha256) = 64),
    CHECK (content IS NOT NULL OR sha256 IS NOT NULL)
) STRICT;

CREATE TRIGGER raw_no_update BEFORE UPDATE ON raw_logs
BEGIN SELECT RAISE(ABORT, 'immutable log'); END;
CREATE TRIGGER raw_no_delete BEFORE DELETE ON raw_logs
BEGIN SELECT RAISE(ABORT, 'immutable log'); END;
CREATE TRIGGER raw_no_replace BEFORE INSERT ON raw_logs
WHEN EXISTS (SELECT 1 FROM raw_logs WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'immutable log'); END;

-- verbatim = 1 when content was checked word for word against its source on storage.
CREATE TABLE episodes (
    id INTEGER PRIMARY KEY,
    raw_log_id INTEGER NOT NULL REFERENCES raw_logs,
    content TEXT NOT NULL,
    occurred_at INTEGER NOT NULL,
    verbatim INTEGER NOT NULL DEFAULT 0 CHECK (verbatim IN (0, 1))
) STRICT;

CREATE TABLE themes (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE theme_edges (
    from_group_id INTEGER NOT NULL REFERENCES themes,
    to_group_id INTEGER NOT NULL REFERENCES themes,
    edge_type TEXT NOT NULL,
    PRIMARY KEY (from_group_id, edge_type, to_group_id)
) STRICT;

CREATE TABLE memories (
    id INTEGER PRIMARY KEY,
    content TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN
        ('DECISION','FACT','RULE','PROPOSAL','GAP','HYPOTHESIS')),
    status TEXT NOT NULL CHECK (status IN ('ACTIVE','SUPERSEDED','ARCHIVED')),
    supersedes_id INTEGER REFERENCES memories CHECK (supersedes_id <> id),
    valid_from INTEGER NOT NULL,
    valid_to INTEGER CHECK (valid_to > valid_from),
    group_id INTEGER NOT NULL REFERENCES themes,
    CHECK (status = 'ACTIVE' OR valid_to IS NOT NULL)
) STRICT;

CREATE INDEX memories_by_group ON memories(group_id, type, valid_from);

CREATE VIEW current_memories AS
SELECT * FROM memories
WHERE status = 'ACTIVE' AND valid_from <= unixepoch()
  AND (valid_to IS NULL OR unixepoch() < valid_to);

CREATE TABLE memory_episode_links (
    memory_id INTEGER NOT NULL REFERENCES memories,
    episode_id INTEGER NOT NULL REFERENCES episodes,
    PRIMARY KEY (memory_id, episode_id)
) STRICT;

CREATE VIRTUAL TABLE memories_vec USING vec0(
    embedding float[__DIM__] distance_metric=cosine
);

CREATE VIRTUAL TABLE memories_fts USING fts5(
    content, content='memories', content_rowid='id', tokenize='trigram'
);

CREATE TRIGGER memory_insert AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER memory_delete AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.id, old.content);
    DELETE FROM memories_vec WHERE rowid = old.id;
END;
CREATE TRIGGER memory_update AFTER UPDATE OF content, id ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.id, old.content);
    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
    DELETE FROM memories_vec WHERE rowid = old.id;
END;

-- Format 2. Memories copied from a v0.1 file stay here until someone confirms them,
-- and are left out of what an import sends to the model.
CREATE TABLE legacy_pending (
    memory_id INTEGER PRIMARY KEY REFERENCES memories,
    conversion_id INTEGER NOT NULL REFERENCES conversions
) STRICT;

CREATE TABLE conversions (
    id INTEGER PRIMARY KEY,
    source_name TEXT NOT NULL,
    source_format INTEGER NOT NULL,
    source_fingerprint TEXT NOT NULL,
    kept INTEGER NOT NULL,
    pending INTEGER NOT NULL,
    dropped INTEGER NOT NULL,
    converted_at INTEGER NOT NULL
) STRICT;

-- What an import keeps: 'excerpts' stores checked quotes and a source reference only,
-- 'full' also stores the whole masked source.
CREATE TABLE retention (
    only INTEGER PRIMARY KEY CHECK (only = 1),
    policy TEXT NOT NULL CHECK (policy IN ('excerpts', 'full'))
) STRICT;
