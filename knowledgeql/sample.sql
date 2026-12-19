INSERT INTO themes VALUES (7,'Storage'),(8,'Deployment'),(9,'Privacy');
INSERT INTO theme_edges VALUES
    (7,8,'HARD_CONSTRAINT'),(8,7,'HARD_CONSTRAINT'),(8,9,'HARD_CONSTRAINT');
INSERT INTO raw_logs(id, content, recorded_at) VALUES
    (1,'Choose PostgreSQL.',unixepoch('2026-01-01')),
    (2,'Switch to SQLite. Consider DuckDB. Run offline.',unixepoch('2026-06-01'));
INSERT INTO episodes(id, raw_log_id, content, occurred_at) VALUES
    (1,1,'Initial decision',unixepoch('2026-01-01')),
    (2,2,'Revision',unixepoch('2026-06-01'));
INSERT INTO memories VALUES
    (1,'PostgreSQL','DECISION','SUPERSEDED',NULL,unixepoch('2026-01-01'),unixepoch('2026-06-01'),7),
    (2,'SQLite','DECISION','ACTIVE',1,unixepoch('2026-06-01'),NULL,7),
    (3,'DuckDB','PROPOSAL','ACTIVE',NULL,unixepoch('2026-06-01'),NULL,7),
    (4,'Run offline','RULE','ACTIVE',NULL,unixepoch('2026-06-01'),NULL,8);
INSERT INTO memory_episode_links VALUES (1,1),(2,2),(3,2),(4,2);
INSERT INTO memories_vec(rowid,embedding) VALUES
    (1,'[0,1]'),(2,'[1,0.1]'),(3,'[1,0]'),(4,'[-1,0]');
