from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from knowledgeql import catalog, initialize, load_vec, upgrade, write
from knowledgeql.extraction import Claim
from knowledgeql.service import KnowledgeQL
from test_upgrade import V010, legacy_database

ROOT = Path(__file__).resolve().parents[1]
QUOTE = "我們決定改用 SQLite。"
# Only in the source, never in a quote or a memory.
PRIVATE = "會後柏翰會把遷移腳本寄給志明。"
SOURCE = f"{QUOTE}\n{PRIVATE}"
CLAIM_TEXT = "改用 SQLite 作為本機資料庫"


class Fixed:
    dimensions = 2

    def passage(self, text):
        return [1, 0]


class RetentionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.file = self.dir / "meeting.txt"
        self.file.write_bytes(SOURCE.encode("utf8"))  # keep \n on Windows

    def database(self, retention="excerpts"):
        path = self.dir / f"{retention}.db"
        with closing(sqlite3.connect(path)) as db:
            initialize(db, 2, retention)
            db.execute("INSERT INTO themes VALUES (1, '資料儲存')")
            db.execute(write.REVIEWS)
            db.commit()
        return path

    def stage(self, path, content=CLAIM_TEXT):
        claim = Claim(type="DECISION", content=content, quote=QUOTE, action="ADD", target_id=0)
        confirm = write.preview(path, self.file, 1, "qwen", 8080)["confirm"]
        with patch("knowledgeql.write.extract", return_value=[claim]):
            return write.stage(path, self.file, 1, "qwen", 8080, confirm)["review_id"]

    def approve(self, path):
        draft = write.review(path, self.stage(path))
        return write.approve(path, draft["id"], draft["digest"], Fixed())

    def file_bytes(self, path):
        return b"".join(p.read_bytes() for p in self.dir.iterdir() if p.name.startswith(path.name))

    def test_default_keeps_the_checked_quote_and_a_reference(self):
        path = self.database()
        result = self.approve(path)
        self.assertEqual(result["retention"], "excerpts")
        memory = result["memory_ids"][0]
        service = KnowledgeQL(path)
        source = service.get_evidence(memory)["sources"][0]
        self.assertEqual((source["episode"], source["raw_log"], source["kept"]), (QUOTE, None, "excerpt"))
        self.assertEqual(source["reference"], "meeting.txt")
        self.assertEqual(source["sha256"], hashlib.sha256(self.file.read_bytes()).hexdigest())
        excerpt = catalog.get_excerpt(path, memory)
        self.assertEqual(excerpt["status"], "available")
        self.assertEqual([(e["kind"], e["kept"], e["text"]) for e in excerpt["excerpts"]],
                         [("verbatim", "excerpt", QUOTE)])
        # No read path brings the rest of the source back.
        answers = [service.get_evidence(memory), excerpt, catalog.get_memory(path, memory),
                   service.query_memory("SELECT * FROM raw_logs"),
                   service.query_memory("SELECT * FROM episodes")]
        self.assertNotIn(PRIVATE, json.dumps(answers, ensure_ascii=False))
        self.assertEqual(service.query_memory("SELECT content FROM raw_logs")["rows"], [[None]])
        self.assertNotIn(PRIVATE.encode("utf8"), self.file_bytes(path))
        self.assertEqual(upgrade.check(path)["counts"]["raw_logs_with_text"], 0)

    def test_full_policy_keeps_the_masked_source(self):
        path = self.database("full")
        memory = self.approve(path)["memory_ids"][0]
        source = KnowledgeQL(path).get_evidence(memory)["sources"][0]
        self.assertEqual((source["raw_log"], source["kept"]), (SOURCE, "full"))
        self.assertEqual(upgrade.check(path)["retention"], "full")

    def test_decided_drafts_keep_only_the_outcome(self):
        path = self.database()
        rejected = self.stage(path, "這筆主張被退回")
        pending = write.review(path, rejected)
        self.assertEqual(pending["source"], SOURCE)  # needed while someone is still reviewing
        result = write.reject(path, rejected)
        self.assertEqual(result, {"review_id": rejected, "state": "REJECTED", "cleared": True})
        after = write.review(path, rejected)
        self.assertEqual((after["state"], after["cleared"], after["changes"]), ("REJECTED", True, 1))
        self.assertIsInstance(after["decided_at"], int)
        self.assertNotIn("source", after)
        text = json.dumps(after, ensure_ascii=False)
        self.assertNotIn(QUOTE, text)
        self.assertNotIn("這筆主張被退回", text)
        stored = self.file_bytes(path)
        for value in (PRIVATE, QUOTE, "這筆主張被退回"):
            self.assertNotIn(value.encode("utf8"), stored, value)
        approved = self.approve(path)["review_id"]
        summary = write.review(path, approved)
        self.assertEqual((summary["state"], summary["cleared"]), ("APPROVED", True))
        self.assertNotIn(PRIVATE, json.dumps(summary, ensure_ascii=False))
        self.assertNotIn(PRIVATE.encode("utf8"), self.file_bytes(path))
        with self.assertRaises(ValueError):
            KnowledgeQL(path).query_memory("SELECT payload FROM memory_reviews")

    def test_legacy_labels_become_references_not_quotes(self):
        old = legacy_database(self.dir / "old.db", V010.joinpath("sample.sql").read_text("utf8"))
        new = self.dir / "new.db"
        upgrade.convert(old, upgrade.plan(old), new)
        self.assertEqual(upgrade.check(new)["retention"], "excerpts")
        excerpt = catalog.get_excerpt(new, 2)
        self.assertEqual(excerpt["status"], "no_excerpt")
        self.assertEqual([(e["kept"], e["label"], e["reference"]) for e in excerpt["excerpts"]],
                         [("reference", "Revision", "old.db raw log 2")])
        source = KnowledgeQL(new).get_evidence(2)["sources"][0]
        self.assertEqual((source["raw_log"], source["kept"]), (None, "reference"))
        full = "Switch to SQLite. Consider DuckDB. Run offline."
        self.assertEqual(source["sha256"], hashlib.sha256(full.encode()).hexdigest())
        self.assertNotIn(b"Consider DuckDB", new.read_bytes())
        self.assertIn(b"Consider DuckDB", old.read_bytes())  # the original is left as it was

    def test_verbatim_legacy_quotes_stay_quotable(self):
        old = legacy_database(self.dir / "demo-old.db", (ROOT / "knowledgeql/demo.sql").read_text("utf8"))
        new = self.dir / "demo-new.db"
        upgrade.convert(old, upgrade.plan(old), new)
        excerpt = catalog.get_excerpt(new, 2)
        self.assertEqual([(e["kind"], e["kept"], e["text"]) for e in excerpt["excerpts"]],
                         [("verbatim", "excerpt", "本機資料庫改用 SQLite，取代 PostgreSQL。")])
        # #41 only has the label 舊版匯入, which never appeared in its record.
        self.assertEqual(catalog.get_excerpt(new, 41)["status"], "no_excerpt")
        self.assertNotIn("柏翰下週提供遷移腳本".encode("utf8"), new.read_bytes())
        self.assertEqual(upgrade.check(new)["counts"]["raw_logs_with_text"], 0)

    def test_v01_files_still_report_full_sources(self):
        old = legacy_database(self.dir / "old.db", V010.joinpath("sample.sql").read_text("utf8"))
        source = KnowledgeQL(old).get_evidence(2)["sources"][0]
        self.assertEqual((source["raw_log"], source["kept"], source["reference"]),
                         ("Switch to SQLite. Consider DuckDB. Run offline.", "full", None))
        self.assertEqual(catalog.get_excerpt(old, 2)["excerpts"][0]["kept"], "full")

    def test_reference_only_rows_need_a_hash(self):
        path = self.database()
        with closing(sqlite3.connect(path)) as db:
            load_vec(db)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO raw_logs(content, recorded_at) VALUES (NULL, 0)")


if __name__ == "__main__":
    unittest.main()
