from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from knowledgeql import initialize
from knowledgeql.embedding import LocalE5, rebuild_index
from knowledgeql.reader import authorize, query_memory
from knowledgeql.transpiler import transpile


class Fixed:
    dimensions = 2

    def __init__(self):
        self.calls = []

    def query(self, text):
        self.calls.append(text)
        return [1, 0]

    def passage(self, text):
        return [1, 0] if text == "SQLite" else [0, 1]


class QueryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "space # db.sqlite"
        self.encoder = Fixed()
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        initialize(self.db, 2)
        self.db.executescript((Path(__file__).resolve().parents[1] / "knowledgeql/sample.sql").read_text("utf8"))

    def read(self, sql, **kwargs):
        return query_memory(self.path, sql, self.encoder, **kwargs)

    def test_combined_cte(self):
        rows = self.read("""
            WITH decisions AS (SELECT id FROM memories WHERE type = 'DECISION')
            SELECT m.id FROM memories m JOIN decisions d ON d.id=m.id
            WHERE SEMANTIC_MATCH(m.content, '資料庫') > 0.8
              AND VALID_AT(m.valid_from, m.valid_to, '2026-06-01')
              AND IN_RELATED_GROUPS(m.group_id, 7, 'HARD_CONSTRAINT', 2)
        """)
        self.assertEqual(rows, [(2,)])
        self.assertEqual(self.encoder.calls, ["資料庫"])

    def test_version_boundary(self):
        for day, key in [("2026-05-31", 1), ("2026-06-01", 2)]:
            rows = self.read(f"""SELECT m.id FROM memories m WHERE type='DECISION'
                AND VALID_AT(m.valid_from,m.valid_to,'{day}')""")
            self.assertEqual(rows, [(key,)])

    def test_cycles_and_depth(self):
        for hops, ids in [(0, [1, 2, 3]), (1, [1, 2, 3, 4]), (4, [1, 2, 3, 4])]:
            rows = self.read(f"""SELECT m.id FROM memories m
                WHERE IN_RELATED_GROUPS(m.group_id,7,'HARD_CONSTRAINT',{hops}) ORDER BY m.id""")
            self.assertEqual(rows, [(i,) for i in ids])

    def test_global_knn_and_strict_threshold(self):
        prefix = "SELECT m.id FROM current_memories m WHERE m.type='DECISION' AND "
        self.assertEqual(self.read(prefix + "SEMANTIC_MATCH(m.content,'db') > 0.8"), [(2,)])
        self.assertEqual(self.read(prefix + "SEMANTIC_MATCH(m.content,'db',1) > 0.8"), [])
        self.assertEqual(self.read(prefix + "SEMANTIC_MATCH(m.content,'db',2) > 0.8"), [(2,)])
        self.assertEqual(self.read(prefix + "SEMANTIC_MATCH(m.content,'db') > 1"), [])

    def test_rank_eligible_decisions(self):
        with self.db:
            self.db.execute("INSERT INTO memories VALUES (5,'missing','DECISION','ACTIVE',NULL,0,NULL,7)")
        sql = """SELECT m.id FROM current_memories m WHERE m.type='DECISION'
                 ORDER BY SEMANTIC_MATCH(m.content,'db') DESC, m.id LIMIT 5"""
        self.assertEqual(self.read(sql), [(2,)])
        self.assertEqual(self.encoder.calls, ["db"])
        for invalid in [sql.replace("DESC", "ASC"), sql.replace("m.content", "m.id"),
                        sql.replace("SELECT", "SELECT DISTINCT")]:
            with self.assertRaises(ValueError):
                self.read(invalid)

    def test_bound_values_and_embedding_reuse(self):
        plan = transpile("""SELECT m.id FROM memories AS m
          WHERE SEMANTIC_MATCH(m.content,'don''t') > -0.1
            AND SEMANTIC_MATCH(m.content,'don''t',2) > 0.2
            AND IN_RELATED_GROUPS(m.group_id,7,'edge''s',1)""", self.encoder)
        self.assertEqual(self.encoder.calls, ["don't"])
        self.assertNotIn("don", plan.sql)
        self.assertIn("edge's", plan.params.values())
        self.assertCountEqual(self.db.execute(plan.sql, plan.params).fetchall(), [(2,), (3,)])

    def test_keyword_and_aggregation(self):
        self.assertEqual(self.read("SELECT rowid FROM memories_fts WHERE memories_fts MATCH 'SQLite'"), [(2,)])
        self.assertEqual(self.read("SELECT count(*) FROM current_memories"), [(3,)])

    def test_forbidden(self):
        for sql in [
            "", "DELETE FROM memories", "SELECT 1; SELECT 2", "SELECT 1; DROP TABLE themes",
            "WITH a AS (SELECT 1) UPDATE memories SET content='x'",
            "ATTACH 'bad' AS other", "PRAGMA table_info(memories)", "SELECT load_extension('bad')",
            "SELECT * FROM (SELECT readfile('bad'))", "SELECT * FROM sqlite_schema",
            "WITH memories AS (SELECT 1) SELECT * FROM memories",
            "SELECT * FROM pragma_table_info('memories')", "SELECT * FROM memories_vec_chunks",
            "SELECT * FROM memories WHERE id=:id", "SELECT 1 AS fq_0_seed",
            "SELECT VALID_AT(m.valid_from,m.valid_to,'2026-01-01') FROM memories m",
        ]:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                transpile(sql)

    def test_bad_predicates(self):
        for condition in [
            "SEMANTIC_MATCH(m.content,'x') > 1.1", "SEMANTIC_MATCH(m.content,'x',0) > 0",
            "SEMANTIC_MATCH(m.content,'x',101) > 0", "SEMANTIC_MATCH(m.content,'x') >= 0",
            "SEMANTIC_MATCH(m.content,'x') > 0 OR 1=1", "SEMANTIC_MATCH(content,'x') > 0",
            "SEMANTIC_MATCH(m.id,'x') > 0", "SEMANTIC_MATCH(m.content,m.content) > 0",
            "VALID_AT(m.valid_from,m.valid_to,'2026-02-29')",
            "VALID_AT(m.valid_from,n.valid_to,'2026-01-01')",
            "IN_RELATED_GROUPS(m.group_id,7,'edge',5)", "IN_RELATED_GROUPS(m.group_id,7,'edge',1.5)",
        ]:
            with self.subTest(condition=condition), self.assertRaises(ValueError):
                self.read("SELECT m.id FROM memories m JOIN memories n ON n.id=m.id WHERE " + condition)
        self.assertFalse(self.encoder.calls)

    def test_limits_and_authorizer(self):
        with self.assertRaises(ValueError):
            self.read("SELECT id FROM memories", max_rows=1)
        with self.assertRaises(sqlite3.OperationalError):
            self.read("""WITH RECURSIVE loop(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM loop)
                         SELECT sum(n) FROM loop""", timeout=0.01)
        self.db.set_authorizer(authorize)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("DELETE FROM memories")
        self.assertEqual(self.read("SELECT count(*) FROM memories"), [(4,)])

    def test_result_byte_budget(self):
        with self.db:
            self.db.execute("INSERT INTO raw_logs(id, content, recorded_at) VALUES(9,?,0)", ("資" * 200000,))
        with self.assertRaisesRegex(ValueError, "4 MiB"):
            self.read("SELECT r.content FROM raw_logs r CROSS JOIN memories m "
                      "CROSS JOIN themes t WHERE r.id=9")
        self.assertEqual(self.read("SELECT length(content) FROM raw_logs WHERE id=9"), [(200000,)])

    def test_index_rollback(self):
        rebuild_index(self.db, self.encoder)
        self.encoder.passage = lambda _: [0, 0]
        with self.assertRaises(ValueError):
            rebuild_index(self.db, self.encoder)
        self.assertEqual(self.read("SELECT m.id FROM memories m WHERE SEMANTIC_MATCH(m.content,'db')>0"), [(2,)])

    def test_missing_or_invalid_encoder(self):
        sql = "SELECT m.id FROM memories m WHERE SEMANTIC_MATCH(m.content,'x') > 0"
        with self.assertRaises(ValueError):
            transpile(sql)
        for values in ([0, 0], [1], [float('nan'), 0], [float('inf'), 1]):
            self.encoder.query = lambda _: values
            with self.assertRaises(ValueError):
                self.read(sql)


@unittest.skipUnless(os.getenv("KNOWLEDGEQL_E5_DIR"), "Set KNOWLEDGEQL_E5_DIR for offline E5 integration")
class LocalModelTests(unittest.TestCase):
    def test_multilingual_search(self):
        model = LocalE5(os.environ["KNOWLEDGEQL_E5_DIR"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "local.db"
            with closing(sqlite3.connect(path)) as db:
                initialize(db, model.dimensions)
                db.executescript("""
                    INSERT INTO themes VALUES (1,'demo');
                    INSERT INTO memories VALUES
                      (1,'專案決定使用 SQLite 作為本機資料庫','DECISION','ACTIVE',NULL,0,NULL,1),
                      (2,'晚餐要吃牛肉麵','DECISION','ACTIVE',NULL,0,NULL,1);
                """)
                rebuild_index(db, model)
            for question in ("我們選了哪個資料庫？", "Which database did we choose?"):
                sql = f"""SELECT m.id FROM current_memories m
                          WHERE SEMANTIC_MATCH(m.content,'{question}',1) > -1"""
                self.assertEqual(query_memory(path, sql, model), [(1,)])
