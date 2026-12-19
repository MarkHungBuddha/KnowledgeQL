import re
import sqlite3
import unittest
from pathlib import Path

from unittest.mock import Mock

from knowledgeql import initialize
from knowledgeql.transpiler import transpile

ROOT = Path(__file__).resolve().parents[1]


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        initialize(self.db, 2)
        self.db.executescript((ROOT / "knowledgeql/sample.sql").read_text("utf-8"))

    def test_current_window(self):
        self.db.executescript("""
            INSERT INTO memories VALUES
              (5,'future','RULE','ACTIVE',NULL,unixepoch()+3600,NULL,8),
              (6,'expired','RULE','ACTIVE',NULL,0,unixepoch(),8),
              (7,'retired','RULE','ARCHIVED',NULL,0,unixepoch()+3600,8);
        """)
        self.assertEqual(self.db.execute("SELECT id FROM current_memories ORDER BY id").fetchall(),
                         [(2,), (3,), (4,)])
        self.assertEqual(self.db.execute("SELECT count(*) FROM memories").fetchone(), (7,))

    def test_source(self):
        row = self.db.execute("""
            SELECT r.content FROM memory_episode_links l
            JOIN episodes e ON e.id=l.episode_id JOIN raw_logs r ON r.id=e.raw_log_id
            WHERE l.memory_id=2
        """).fetchone()
        self.assertIn("Switch to SQLite", row[0])
        for sql in ("DELETE FROM raw_logs", "UPDATE raw_logs SET content='x'",
                    "REPLACE INTO raw_logs(id, content, recorded_at) VALUES(1,'x',0)"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(sql)

    def test_indexes(self):
        lookup = "SELECT rowid FROM memories_fts WHERE memories_fts MATCH 'SQLite'"
        self.assertEqual(self.db.execute(lookup).fetchall(), [(2,)])
        self.db.execute("UPDATE memories SET content='Changed' WHERE id=2")
        self.assertEqual(self.db.execute(lookup).fetchall(), [])
        self.assertEqual(self.db.execute("SELECT rowid FROM memories_vec WHERE rowid=2").fetchall(), [])

    def test_readmes(self):
        # Fill the first 20 neighbors with proposals, ahead of the decision.
        for i in range(5, 24):
            self.db.execute("INSERT INTO memories VALUES (?,'x','PROPOSAL','ACTIVE',NULL,0,NULL,7)", (i,))
            self.db.execute("INSERT INTO memories_vec(rowid,embedding) VALUES (?,'[1,0]')", (i,))
        params = dict(q="[1,0]", threshold=0.8, k=20, t=1780272000,
                      seed=7, edge="HARD_CONSTRAINT", hops=2)
        self.db.execute("PRAGMA query_only=ON")
        for name in ("README.md", "README.zh-TW.md"):
            with self.subTest(name=name):
                blocks = dict(re.findall(r"<!-- example:([\w-]+) -->\n```sql\n(.*?)```",
                                         (ROOT / name).read_text("utf-8"), re.S))
                current, history, _ = blocks["entries"].split(";")
                self.assertEqual(self.db.execute(current).fetchall(), [(2, "SQLite")])
                self.assertEqual(len(self.db.execute(history).fetchall()), 23)
                encoder = Mock(dimensions=2)
                encoder.query.return_value = [1, 0]
                results = {"exact": [2], "knn": [], "valid": list(range(2, 24)),
                           "groups": list(range(1, 24))}
                for label, expected in results.items():
                    plan = transpile(blocks[label], encoder)
                    query = blocks[label + "-sql"]
                    self.assertEqual(sorted(r[0] for r in self.db.execute(plan.sql, plan.params)), expected)
                    self.assertEqual(sorted(r[0] for r in self.db.execute(query, params)), expected)
                plan = transpile(blocks["rank"], encoder)
                self.assertEqual(self.db.execute(plan.sql, plan.params).fetchall(), [(2,)])
                before = self.db.execute(blocks["valid-sql"], dict(t=params["t"] - 1))
                self.assertIn((1,), before.fetchall())
