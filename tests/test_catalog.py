from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from knowledgeql import initialize
from knowledgeql.service import KnowledgeQL
from knowledgeql.write import create_preview_database

ROOT = Path(__file__).resolve().parents[1]
CURRENT_DECISIONS = {2, 8, 14, 21, 25, 29, 33, 36, 37, 38}


def ids(result):
    return [item["id"] for item in result["items"]]


class DemoCatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "demo.db"
        create_preview_database(self.path)
        self.kb = KnowledgeQL(self.path)

    def raw_logs(self):
        with closing(sqlite3.connect(self.path)) as db:
            return dict(db.execute("SELECT id, content FROM raw_logs"))

    def test_search_current_defaults_to_current_decisions(self):
        result = self.kb.search_current()
        self.assertEqual(set(ids(result)), CURRENT_DECISIONS)
        self.assertTrue(all(i["type"] == "DECISION" and i["state"] == "current" for i in result["items"]))
        self.assertNotIn(3, ids(self.kb.search_current("DuckDB")))
        self.assertEqual(ids(self.kb.search_current("DuckDB", memory_type="PROPOSAL")), [3])

    def test_acceptance_questions(self):
        # 目前決定使用哪個資料庫？
        hits = self.kb.search_current("資料庫")
        self.assertIn(2, ids(hits))
        self.assertNotIn(1, ids(hits))
        self.assertEqual(self.kb.get_memory(2)["memory"]["content"], "本機資料庫改用 SQLite")
        # 上一版使用什麼？
        history = self.kb.get_history(2)
        self.assertEqual([v["id"] for v in history["versions"]], [1, 2])
        self.assertEqual(history["versions"][0]["content"], "本機資料庫採用 PostgreSQL")
        self.assertEqual(history["versions"][0]["state"], "superseded")
        self.assertEqual(history["current_id"], 2)
        # DuckDB 是否已經通過？
        duck = self.kb.search_memories("DuckDB", memory_type="ANY", status="ANY")["items"]
        self.assertEqual([(d["id"], d["type"], d["state"]) for d in duck], [(3, "PROPOSAL", "current")])
        # 哪一段紀錄可以證明這項變更？
        excerpt = self.kb.get_excerpt(2)
        self.assertEqual(excerpt["status"], "available")
        self.assertEqual([e["text"] for e in excerpt["excerpts"]], ["本機資料庫改用 SQLite，取代 PostgreSQL。"])
        # 為什麼更換資料庫？只有標成資料缺口、沒有來源的 #5。
        reason = self.kb.search_memories("原因", memory_type="ANY", status="ANY")["items"]
        self.assertEqual([(r["id"], r["type"]) for r in reason], [(5, "GAP")])
        self.assertEqual(self.kb.get_excerpt(5)["status"], "no_source")
        self.assertEqual(self.kb.search_memories("為什麼", memory_type="ANY", status="ANY")["items"], [])

    def test_keywords_filters_and_facets(self):
        result = self.kb.search_memories("資料庫", memory_type="ANY")
        self.assertEqual(set(ids(result)), {2, 3, 8, 11})
        self.assertEqual(result["facets"]["status"], {"CURRENT": 4, "HISTORY": 3, "ANY": 7})
        self.assertEqual(result["facets"]["type"]["PROPOSAL"], 1)
        self.assertEqual(ids(self.kb.search_memories("PostgreSQL", memory_type="ANY", status="HISTORY")), [1])
        # Same words in two themes stay distinguishable.
        same = self.kb.search_memories("30 天", memory_type="ANY")["items"]
        self.assertEqual({(i["id"], i["theme"]["name"]) for i in same}, {(9, "資料儲存"), (19, "隱私與資料保存")})
        redis = self.kb.search_memories("Redis", memory_type="ANY")["items"]
        self.assertEqual({(i["id"], i["type"], i["theme"]["id"]) for i in redis},
                         {(33, "DECISION", 6), (35, "PROPOSAL", 7)})
        # Trigram index for three or more characters, literal match for shorter words.
        self.assertEqual(ids(self.kb.search_memories("sqlite", memory_type="ANY")),
                         ids(self.kb.search_memories("SQLite", memory_type="ANY")))
        self.assertEqual(set(ids(self.kb.search_memories("備份", memory_type="ANY", status="ANY"))), {6, 7, 8, 9})
        self.assertEqual(ids(self.kb.search_memories("登入", theme_id=4, memory_type="RULE")), [26])
        self.assertEqual(self.kb.search_memories("機票", memory_type="ANY", status="ANY")["items"], [])
        for literal in ("%", "_", '"', "\\", "a%b"):
            self.assertEqual(self.kb.search_memories(literal, memory_type="ANY", status="ANY")["items"], [])

    def test_invalid_parameters(self):
        for kwargs in ({"memory_type": "ALL"}, {"status": "ACTIVE"}, {"theme_id": "1"},
                       {"limit": 0}, {"query": "x" * 101}, {"query": "a b c d e f"}, {"query": 1}):
            with self.assertRaises(ValueError):
                self.kb.search_memories(**kwargs)
        for method in (self.kb.get_memory, self.kb.get_history, self.kb.get_excerpt, self.kb.get_theme):
            with self.assertRaises(ValueError):
                method(True)
            with self.assertRaises(ValueError):
                method(-1)

    def test_history_chains(self):
        for start in (23, 24, 25):
            history = self.kb.get_history(start)
            self.assertEqual([v["id"] for v in history["versions"]], [23, 24, 25])
            self.assertEqual([v["selected"] for v in history["versions"]], [v == start for v in (23, 24, 25)])
            self.assertEqual(history["current_id"], 25)
        self.assertEqual([v["id"] for v in self.kb.get_history(3)["versions"]], [3])
        archived = self.kb.get_history(10)
        self.assertEqual(archived["current_id"], None)
        self.assertEqual(archived["versions"][0]["state"], "archived")
        self.assertEqual(self.kb.get_history(999), {"memory_id": 999, "found": False, "versions": []})

    def test_excerpts_never_include_other_parts_of_a_record(self):
        excerpt = json.dumps(self.kb.get_excerpt(2), ensure_ascii=False)
        for other in ("DuckDB", "離線", "出席", "遷移腳本", "儲存架構週會"):
            self.assertNotIn(other, excerpt)
        logs = self.raw_logs()
        for memory_id in range(1, 42):
            payload = json.dumps(self.kb.get_excerpt(memory_id), ensure_ascii=False)
            quotes = {e["text"] for e in self.kb.get_excerpt(memory_id)["excerpts"] if e["text"]}
            for content in logs.values():
                for line in content.splitlines():
                    if line and line not in quotes and not any(q in line for q in quotes):
                        self.assertNotIn(line, payload, (memory_id, line))
        self.assertEqual(self.kb.get_excerpt(999)["status"], "not_found")

    def test_shared_record_splits_into_separate_citations(self):
        texts = {m: self.kb.get_excerpt(m)["excerpts"][0]["text"] for m in (2, 3, 4)}
        self.assertEqual(texts, {
            2: "本機資料庫改用 SQLite，取代 PostgreSQL。",
            3: "DuckDB 可作為分析用資料庫，下次再議。",
            4: "所有服務一律離線執行，不呼叫外部 API。",
        })
        self.assertEqual({self.kb.get_excerpt(m)["excerpts"][0]["raw_log_id"] for m in (2, 3, 4)}, {2})

    def test_legacy_label_is_not_cited(self):
        excerpt = self.kb.get_excerpt(41)
        self.assertEqual(excerpt["status"], "no_excerpt")
        self.assertEqual(excerpt["excerpts"][0]["text"], None)
        self.assertEqual(excerpt["excerpts"][0]["label"], "舊版匯入")
        self.assertNotIn("CHANGELOG", json.dumps(excerpt))
        self.assertEqual(len(self.kb.get_excerpt(28)["excerpts"]), 2)

    def test_unavailable_source(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO episodes(id, raw_log_id, content, occurred_at) VALUES (90, 999, '找不到的紀錄', 0)")
            db.execute("INSERT INTO memory_episode_links VALUES (5, 90)")
            db.execute("INSERT INTO memory_episode_links VALUES (11, 91)")
        excerpt = self.kb.get_excerpt(5)
        self.assertEqual(excerpt["status"], "unavailable")
        self.assertEqual(excerpt["excerpts"][0]["text"], None)
        mixed = self.kb.get_excerpt(11)
        self.assertEqual(mixed["status"], "available")
        self.assertEqual([e["kind"] for e in mixed["excerpts"]], ["unavailable", "verbatim"])

    def test_themes_overview_and_changes(self):
        theme = self.kb.get_theme(1)
        self.assertEqual(theme["theme"]["name"], "資料儲存")
        self.assertEqual(theme["related"], [{"direction": "both", "edge_type": "HARD_CONSTRAINT",
                                             "id": 2, "name": "部署與維運"}])
        self.assertEqual({m["id"] for m in theme["history"]}, {1, 6, 7, 10})
        self.assertFalse(self.kb.get_theme(99)["found"])
        totals = self.kb.overview()["totals"]
        self.assertEqual((totals["decisions"], totals["proposals"], totals["history"], totals["themes"]),
                         (10, 5, 8, 8))
        changes = self.kb.recent_changes(200)["changes"]
        self.assertEqual((changes[0]["kind"], changes[0]["memory"]["id"]), ("added", 30))
        replaced = [c for c in changes if c["kind"] == "replaced"]
        self.assertEqual({(c["memory"]["id"], c["previous"]["id"]) for c in replaced},
                         {(2, 1), (7, 6), (8, 7), (14, 13), (24, 23), (25, 24)})
        self.assertEqual({c["memory"]["id"] for c in changes if c["kind"] == "archived"}, {10, 28})
        self.assertFalse([c for c in changes if c["kind"] == "superseded"])
        self.assertEqual(len(changes), 41 + 2)
        neighbours = self.kb.get_memory(2)["same_theme"]
        self.assertIn(5, [n["id"] for n in neighbours])
        self.assertTrue(all(n["state"] == "current" for n in neighbours))


class OriginalSampleTests(unittest.TestCase):
    """The v0.1 sample keeps its one-line episode labels, which are not quotes."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "sample.db"
        with closing(sqlite3.connect(path)) as db:
            initialize(db, 2)
            db.executescript((ROOT / "knowledgeql/sample.sql").read_text("utf8"))
        self.kb = KnowledgeQL(path)

    def test_excerpt_does_not_fall_back_to_full_record(self):
        excerpt = self.kb.get_excerpt(2)
        self.assertEqual(excerpt["status"], "no_excerpt")
        self.assertEqual(excerpt["excerpts"][0]["label"], "Revision")
        payload = json.dumps(excerpt)
        for text in ("Run offline.", "Switch to SQLite.", "Consider DuckDB."):
            self.assertNotIn(text, payload)
        # The full-text tool keeps its v0.1 behaviour.
        self.assertIn("Run offline.", self.kb.get_evidence(2)["sources"][0]["raw_log"])

    def test_sample_views(self):
        self.assertEqual(ids(self.kb.search_current()), [2])
        self.assertEqual([v["id"] for v in self.kb.get_history(1)["versions"]], [1, 2])
        self.assertEqual(ids(self.kb.search_current("", 7, "PROPOSAL")), [3])
