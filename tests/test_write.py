from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from knowledgeql import initialize, load_vec, write
from knowledgeql.extraction import Claim, extract
from knowledgeql.service import KnowledgeQL


class Fixed:
    dimensions = 2

    def passage(self, text):
        return [1, 0]


def claim(text, action="ADD", target=0, kind="DECISION", quote=None):
    return Claim(type=kind, content=text, quote=quote or text, action=action, target_id=target)


@contextmanager
def local_chat(content, finish="stop"):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [
                {"finish_reason": finish, "message": {"content": content}}
            ]}).encode())

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, requests
        finally:
            server.shutdown()
            thread.join()


class WriteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "review #1.db"
        self.file = self.path.with_suffix(".txt")
        self.service = KnowledgeQL(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            initialize(db, 2)
            db.executescript((Path(__file__).resolve().parents[1] / "knowledgeql/sample.sql").read_text("utf8"))

    def stage(self, *items):
        self.file.write_text("\n".join(c.quote for c in items), encoding="utf8")
        confirm = write.preview(self.path, self.file, 7, "test", 8080)["confirm"]
        with patch("knowledgeql.write.extract", return_value=items):
            result = write.stage(self.path, self.file, 7, "test", 8080, confirm)
        return write.review(self.path, result["review_id"])

    def approve(self, draft, encoder=Fixed()):
        return write.approve(self.path, draft["id"], draft["digest"], encoder)

    def test_staging_rejection_and_no_mcp_access(self):
        self.assertEqual(write.review(self.path)["pending"], [])
        draft = self.stage(claim("new"))
        self.assertEqual(write.review(self.path)["pending"], [1])
        self.assertIn("+new", draft["changes"][0]["diff"])
        with self.assertRaises(ValueError):
            self.service.query_memory("SELECT * FROM memory_reviews")
        with self.assertRaises(ValueError):
            write.approve(self.path, 1, "wrong", Fixed())
        with self.assertRaises(ValueError):
            write.approve(self.path, 1, "wrong", None)
        write.reject(self.path, 1)
        with self.assertRaises(ValueError):
            self.approve(draft)
        self.assertEqual(self.service.query_memory("SELECT count(*) FROM raw_logs")["rows"], [[2]])

    def test_atomic_mixed_batch(self):
        draft = self.stage(claim("Postgres", "SUPERSEDE", 2),
                           claim("DuckDB", kind="PROPOSAL"), claim("離線執行", kind="RULE"))
        self.assertEqual([c["action"] for c in draft["changes"]], ["SUPERSEDE", "DUPLICATE", "ADD"])
        self.assertIn("-SQLite", draft["changes"][0]["diff"])
        self.assertEqual(self.approve(draft)["memory_ids"], [5, 3, 6])
        query = self.service.query_memory
        self.assertEqual(query("SELECT status FROM memories WHERE id=2")["rows"], [["SUPERSEDED"]])
        self.assertEqual(query("""SELECT m.id FROM memories m JOIN memories old
            ON m.supersedes_id=old.id WHERE old.valid_to=m.valid_from AND old.id=2""")["rows"], [[5]])
        self.assertEqual(query("SELECT rowid FROM memories_fts WHERE memories_fts MATCH '離線執行'")["rows"], [[6]])
        self.assertEqual(query("SELECT count(*) FROM memories_vec")["rows"], [[6]])
        self.assertEqual(len(self.service.get_evidence(3)["sources"]), 2)
        source = self.service.get_evidence(6)["sources"][0]
        # The default policy keeps the checked quote and a reference, not the source text.
        self.assertEqual((source["raw_log"], source["kept"], source["episode"]),
                         (None, "excerpt", "離線執行"))
        self.assertEqual(source["reference"], self.file.name)
        with self.assertRaises(ValueError):
            self.approve(draft)
        with self.assertRaises(ValueError):
            write.reject(self.path, draft["id"])

    def test_semantic_duplicate_adds_only_evidence(self):
        draft = self.stage(claim("We chose SQLite", "DUPLICATE", 2))
        self.assertEqual(self.approve(draft, None)["memory_ids"], [2])
        self.assertEqual(len(self.service.get_evidence(2)["sources"]), 2)

    def test_grounding_and_targets(self):
        for item in [claim("new", quote="invented"), claim("new", "SUPERSEDE", 4),
                     claim("new", "DUPLICATE", 3), claim("new", "ADD", 2)]:
            with self.assertRaises(ValueError):
                write.changes("new", [{"id": 3, "content": "x", "type": "PROPOSAL"}], [item])
        with self.assertRaises(ValueError):
            self.stage(claim("same"), claim("same", kind="PROPOSAL"))

    def test_normalized_duplicate_and_empty_file(self):
        old = [{"id": 9, "type": "DECISION", "content": "Café  table"}]
        text = "Cafe\u0301 table"
        item = write.changes(text, old, [claim(text)])[0]
        self.assertEqual((item["action"], item["target_id"]), ("DUPLICATE", 9))
        self.file.write_bytes(b" ")
        with self.assertRaises(ValueError):
            write.preview(self.path, self.file, 7, "test", 8080)

    def test_bom_counts_towards_size_limit(self):
        self.file.write_bytes(b"\xef\xbb\xbf" + b"x" * 65534)
        with patch("knowledgeql.write.extract") as llm, self.assertRaisesRegex(ValueError, "64 KiB"):
            write.stage(self.path, self.file, 7, "test", 8080, "x")
        llm.assert_not_called()

    def test_private_database_and_no_overwrite(self):
        new = self.path.with_name("private.db")
        write.create_database(new, "Test")
        if os.name == "posix":
            self.assertEqual(new.stat().st_mode & 0o077, 0)
        with self.assertRaises(FileExistsError):
            write.create_database(new, "Other")

    def test_zero_predecessor_id(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            load_vec(db)
            db.execute("INSERT INTO memories VALUES (0,'previous','RULE','ACTIVE',NULL,0,NULL,7)")
        result = self.approve(self.stage(claim("updated", "SUPERSEDE", 0, "RULE")))
        rows = self.service.query_memory("SELECT supersedes_id FROM memories WHERE content='updated'")
        self.assertEqual(rows["rows"], [[0]])
        self.assertEqual(result["state"], "APPROVED")

    def test_approval_rechecks_after_embedding(self):
        draft = self.stage(claim("new"))
        encoder = Fixed()

        def reject_during_inference(text):
            write.reject(self.path, draft["id"])
            return [1, 0]

        encoder.passage = reject_during_inference
        with self.assertRaises(ValueError):
            self.approve(draft, encoder)
        self.assertEqual(write.review(self.path, draft["id"])["state"], "REJECTED")
        self.assertEqual(self.service.query_memory("SELECT count(*) FROM raw_logs")["rows"], [[2]])

    def test_stale_and_tampered_review(self):
        first = self.stage(claim("A", "SUPERSEDE", 2))
        second = self.stage(claim("B", "SUPERSEDE", 2))
        self.approve(first)
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.approve(second)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE memory_reviews SET payload='{}' WHERE id=2")
        with self.assertRaisesRegex(ValueError, "invalid review"):
            self.approve(second)

    def test_late_failure_rolls_back_every_table(self):
        draft = self.stage(claim("replacement", "SUPERSEDE", 2), claim("second"))
        with closing(sqlite3.connect(self.path)) as db:
            load_vec(db)
            db.execute("""CREATE TRIGGER fail_last BEFORE INSERT ON memory_episode_links
                WHEN NEW.memory_id = 6 BEGIN SELECT RAISE(ABORT, 'late failure'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "late failure"):
                self.approve(draft)
            for table, expected in [("raw_logs", 2), ("episodes", 2), ("memories", 4),
                                    ("memory_episode_links", 4), ("memories_vec", 4)]:
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], expected)
            self.assertEqual(db.execute("SELECT status FROM memories WHERE id=2").fetchone()[0], "ACTIVE")
            self.assertFalse(db.execute("SELECT rowid FROM memories_fts WHERE memories_fts MATCH 'replacement'").fetchall())
        self.assertEqual(write.review(self.path)["pending"], [1])

    def test_invalid_llm_output(self):
        for text, reason in [("bad", "stop"), ('{"claims":[]}', "length"),
                             ('{"claims":[{"action":"DELETE"}]}', "stop")]:
            with local_chat(text, reason) as (port, _), self.assertRaises(ValueError):
                extract("data", [], "test", port)

    def cli(self, *args, path=None, model=None):
        env = dict(os.environ, KNOWLEDGEQL_E5_DIR="", PYTHONUTF8="1")
        options = ["--model", str(model)] if model else []
        result = subprocess.run([sys.executable, "-m", "knowledgeql", "--db", str(path or self.path),
                                 *options, *args], env=env, capture_output=True,
                                encoding="utf8", timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_cli_with_local_http(self):
        self.file.write_bytes("SQLite".encode())
        with local_chat(json.dumps({"claims": [claim("SQLite").model_dump()]})) as (port, requests):
            args = ("import", str(self.file), "--group", "7", "--llm", "test", "--port", str(port))
            shown = self.cli(*args)
            self.assertEqual((shown["sent"], requests), (False, []))
            self.cli(*args, "--confirm", shown["confirm"])
        endpoint, request = requests[0]
        self.assertEqual(endpoint, "/v1/chat/completions")
        self.assertEqual(request["response_format"]["type"], "json_schema")
        current = json.loads(request["messages"][-1]["content"])["current"]
        self.assertEqual([m["id"] for m in current], [2, 3])
        draft = self.cli("review", "1")
        result = self.cli("approve", "1", "--digest", draft["digest"])
        self.assertEqual(result["memory_ids"], [2])
        self.assertEqual(len(self.cli("evidence", "2")["sources"]), 2)

    @unittest.skipUnless(os.getenv("KNOWLEDGEQL_LLM_PORT"), "Set KNOWLEDGEQL_LLM_PORT for local detection")
    def test_real_local_relations(self):
        cases = [
            ("We decided to replace MySQL with SQLite.", "We chose MySQL.", "DECISION", 12, "SUPERSEDE"),
            ("Internet access is prohibited.", "Network access is forbidden.", "RULE", 17, "DUPLICATE"),
        ]
        for source, old, kind, key, expected in cases:
            with self.subTest(action=expected):
                current = [dict(id=key, type=kind, content=old)]
                items = extract(source, current, os.getenv("KNOWLEDGEQL_LLM", "qwen"),
                                int(os.environ["KNOWLEDGEQL_LLM_PORT"]))
                result = write.changes(source, current, items)
                self.assertEqual([(r["action"], r["target_id"]) for r in result], [(expected, key)])

    @unittest.skipUnless(os.getenv("KNOWLEDGEQL_LLM_PORT") and os.getenv("KNOWLEDGEQL_E5_DIR"),
                         "Set KNOWLEDGEQL_LLM_PORT and KNOWLEDGEQL_E5_DIR for local LLM + E5")
    def test_real_local_pipeline(self):
        path = self.path.with_name("local.db")
        self.cli("init", path=path)
        self.file.write_text("We chose SQLite. We might try DuckDB.", encoding="utf8")
        args = ("import", str(self.file), "--llm", os.getenv("KNOWLEDGEQL_LLM", "qwen"),
                "--port", os.environ["KNOWLEDGEQL_LLM_PORT"])
        self.cli(*args, "--confirm", self.cli(*args, path=path)["confirm"], path=path)
        draft = self.cli("review", "1", path=path)
        self.assertEqual([i["type"] for i in draft["changes"]], ["DECISION", "PROPOSAL"])
        model = os.environ["KNOWLEDGEQL_E5_DIR"]
        self.cli("approve", "1", "--digest", draft["digest"], path=path, model=model)
        sql = """SELECT m.id FROM current_memories m WHERE m.type='DECISION'
                 AND SEMANTIC_MATCH(m.content,'database',2)>-1"""
        self.assertEqual(self.cli("query", sql, path=path, model=model)["rows"], [[1]])
        self.assertEqual(self.cli("evidence", "1", path=path)["sources"][0]["episode"], "We chose SQLite.")
