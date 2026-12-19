from contextlib import closing
import http.client
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote

from knowledgeql import initialize, load_vec, upgrade
from knowledgeql.browse import ASSETS, DemoPreview, open_browser_server
from knowledgeql.service import KnowledgeQL
from test_upgrade import V010, digest, legacy_database

ROOT = Path(__file__).resolve().parents[1]


class HttpClient:
    def request(self, path, *, method="GET", cookie=True, headers=None):
        port = self.server.port
        all_headers = {"Host": f"127.0.0.1:{port}"}
        if cookie:
            all_headers["Cookie"] = f"kql_session_{port}={self.server.token}"
        all_headers.update(headers or {})
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
            conn.request(method, path, headers=all_headers)
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()

    def api(self, path, status=200):
        code, headers, body = self.request(path)
        self.assertEqual(code, status, body)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        return json.loads(body)


class PreviewTests(HttpClient, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.preview = DemoPreview()
        cls.server = cls.preview.server
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join(5)
        folder = cls.preview.folder
        cls.preview.close()
        assert not folder.exists()

    def test_listens_on_loopback_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertTrue(self.server.url.startswith(f"http://127.0.0.1:{self.server.port}/?token="))

    def test_session_token(self):
        status, _, body = self.request("/api/overview", cookie=False)
        self.assertEqual(status, 401)
        status, _, body = self.request("/", cookie=False)
        self.assertEqual(status, 403)
        self.assertIn("終端機".encode(), body)
        self.assertNotIn(b"SQLite", body)
        status, _, _ = self.request("/?token=wrong", cookie=False)
        self.assertEqual(status, 403)
        status, headers, _ = self.request(f"/?token={self.server.token}", cookie=False)
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/")
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        status, _, _ = self.request("/api/overview", cookie=False,
                                    headers={"Cookie": f"kql_session_{self.server.port}=nope"})
        self.assertEqual(status, 401)

    def test_host_origin_and_methods(self):
        port = self.server.port
        for host in ("evil.example", f"evil.example:{port}", f"127.0.0.1:{port + 1}", ""):
            status, _, _ = self.request("/api/overview", headers={"Host": host})
            self.assertEqual(status, 421, host)
        status, _, _ = self.request("/api/overview", headers={"Host": f"localhost:{port}"})
        self.assertEqual(status, 200)
        status, _, _ = self.request("/api/overview", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403)
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            status, _, _ = self.request("/api/overview", method=method)
            self.assertEqual(status, 405)
        status, headers, body = self.request("/api/overview", method="HEAD")
        self.assertEqual((status, body), (200, b""))

    def test_static_assets_and_headers(self):
        for path, (_, content_type) in ASSETS.items():
            status, headers, body = self.request(path)
            self.assertEqual(status, 200, path)
            self.assertEqual(headers["Content-Type"], content_type)
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertTrue(body)
        status, _, _ = self.request("/static/../browse.py")
        self.assertEqual(status, 404)
        status, _, _ = self.request("/demo.sql")
        self.assertEqual(status, 404)

    def test_no_sql_path_or_raw_log_endpoints(self):
        for path in ("/api/query?sql=SELECT%201", "/api/evidence/2", "/api/raw_logs/1",
                     "/api/memories/2/evidence", "/api/schema", "/api/db?path=C:/x.db"):
            status, _, _ = self.request(path)
            self.assertEqual(status, 404, path)
        self.api("/api/memories/abc", 400)
        self.api("/api/memories/999", 404)
        self.api("/api/memories/999/excerpt", 404)
        self.api("/api/themes/99", 404)
        self.api("/api/search?type=ALL", 400)
        self.api("/api/search?q=a&q=b", 400)

    def test_source_navigation_without_raw_text(self):
        index = self.api("/api/sources")
        self.assertEqual(len(index["sources"]), 29)
        self.assertNotIn("出席：", str(index))
        details = self.api("/api/sources/2")
        self.assertNotIn("遷移腳本", str(details))
        self.assertEqual([m["id"] for m in details["items"]], [2, 3, 4])
        info = self.api("/api/memories/29/excerpt")["excerpts"][0]
        self.assertEqual(info["metadata"]["title"], "介面討論")
        self.assertEqual(info["metadata"]["date"], "2026-04-08")
        self.api("/api/sources/0", 404)
        self.api("/api/sources/9/raw", 404)
        self.api("/api/sources/abc", 400)

    def test_api_answers_acceptance_questions(self):
        current = self.api("/api/search?type=DECISION&status=CURRENT&q=" + quote("資料庫"))
        self.assertIn(2, [i["id"] for i in current["items"]])
        history = self.api("/api/memories/2/history")
        self.assertEqual([v["content"] for v in history["versions"]],
                         ["本機資料庫採用 PostgreSQL", "本機資料庫改用 SQLite"])
        duck = self.api("/api/search?type=ANY&status=ANY&q=DuckDB")["items"]
        self.assertEqual([(d["type"], d["state"]) for d in duck], [("PROPOSAL", "current")])
        self.assertEqual(self.api("/api/memories/5/excerpt")["status"], "no_source")
        changes = self.api("/api/changes?limit=5")["changes"]
        self.assertEqual(len(changes), 5)
        self.assertEqual(len(self.api("/api/themes")["themes"]), 8)

    def test_responses_never_carry_whole_records(self):
        status, _, body = self.request("/api/memories/2/excerpt")
        self.assertEqual(status, 200)
        text = body.decode()
        self.assertIn("本機資料庫改用 SQLite，取代 PostgreSQL。", text)
        for other in ("DuckDB", "離線", "出席", "遷移腳本"):
            self.assertNotIn(other, text)
        paths = ["/api/overview", "/api/themes", "/api/changes?limit=200",
                 "/api/search?type=ANY&status=ANY&limit=200"]
        paths += [f"/api/themes/{i}" for i in range(1, 9)]
        for memory_id in range(1, 42):
            paths += [f"/api/memories/{memory_id}", f"/api/memories/{memory_id}/history",
                      f"/api/memories/{memory_id}/excerpt"]
        # Lines that exist only in raw logs, never in a memory or a linked quote.
        private = ["出席：", "柏翰負責建立開發用資料庫", "柏翰下週提供遷移腳本", "佩珊負責設定排程",
                   "需要再觀察兩週", "並更新 CHANGELOG", "忘記密碼流程下次再談"]
        for path in paths:
            status, _, body = self.request(path)
            self.assertEqual(status, 200, path)
            text = body.decode()
            for line in private:
                self.assertNotIn(line, text, path)


class LocalBrowserTests(HttpClient, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.old = legacy_database(self.folder / "old.db", (V010 / "sample.sql").read_text("utf8"))

    def start(self, path, model=None):
        self.server = self.enterContext(open_browser_server(path, model, 0))
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.shutdown)

    def test_legacy_read_only_without_verbatim(self):
        before = digest(self.old)
        self.start(self.old, self.folder / "missing")
        source = self.api("/api/overview")["source"]
        self.assertEqual(source, {"name": "old.db", "format": "v0.1", "retention": "full",
                                  "demo": False, "semantic": False, "fallback": True})
        self.assertEqual(self.api("/api/search?q=SQLite&mode=semantic")["mode"], "keyword")
        self.api("/api/search?mode=sql", 400)
        result = self.api("/api/memories/2/excerpt")
        self.assertEqual(result["status"], "no_excerpt")
        self.assertNotIn("Run offline.", str(result))
        self.assertEqual(digest(self.old), before)

    def test_episode_cannot_return_the_entire_stored_record(self):
        private = "Switch to SQLite. Consider DuckDB. Run offline."
        with closing(sqlite3.connect(self.old)) as db, db:
            db.execute("UPDATE episodes SET content = ? WHERE id = 2", (private,))
        plan = upgrade.plan(self.old)
        plan["retention"] = "full"
        new = self.folder / "full.db"
        upgrade.convert(self.old, plan, new)
        for path in (self.old, new):
            self.start(path)
            data = self.api("/api/memories/2/excerpt")
            self.assertEqual(data["status"], "no_excerpt")
            self.assertEqual(data["excerpts"][0]["kind"], "whole_record")
            self.assertNotIn(private, str(data))

    def test_local_full_and_excerpts(self):
        old = legacy_database(self.folder / "demo.db", (ROOT / "knowledgeql/demo.sql").read_text("utf8"))
        for policy in ("full", "excerpts"):
            plan = upgrade.plan(old)
            plan["retention"] = policy
            path = self.folder / f"{policy}.db"
            upgrade.convert(old, plan, path)
            self.start(path)
            self.assertEqual(self.api("/api/overview")["source"]["retention"], policy)
            for word, key in (("備", 8), ("備份", 8), ("登入", 25)):
                data = self.api("/api/search?type=DECISION&q=" + quote(word))
                self.assertEqual(data["mode"], "keyword")
                self.assertIn(key, [m["id"] for m in data["items"]])
            result = self.api("/api/memories/2/excerpt")
            self.assertIn("取代 PostgreSQL。", str(result))
            self.assertNotIn("DuckDB", str(result))
            self.assertNotIn("遷移腳本", str(result))

    def test_semantic_filters_before_limit_and_falls_back(self):
        encoder = Mock(dimensions=2)
        encoder.query.return_value = [1, 0]
        with patch("knowledgeql.browse.LocalE5", dimensions=2, return_value=encoder):
            self.start(self.old, self.folder)
        self.assertTrue(self.api("/api/overview")["source"]["semantic"])
        self.assertEqual(self.api("/api/search?q=storage")["items"], [])
        self.api("/api/search?q=SQ&mode=semantic")
        encoder.query.assert_not_called()
        url = "/api/search?q=storage&mode=semantic&limit=1"
        for filters, key in (("", 3), ("&type=DECISION", 2), ("&status=HISTORY", 1), ("&theme=8", 4)):
            data = self.api(url + filters)
            self.assertEqual(data["mode"], "semantic")
            self.assertEqual([m["id"] for m in data["items"]], [key])
        encoder.query.side_effect = RuntimeError("private model error")
        data = self.api("/api/search?mode=semantic&q=SQLite")
        self.assertEqual(data["mode"], "keyword")
        self.assertEqual(data["items"][0]["id"], 2)

    def test_partial_index_does_not_hide_keyword_hits(self):
        with closing(sqlite3.connect(self.old)) as db, db:
            load_vec(db)
            db.execute("DELETE FROM memories_vec WHERE rowid = 2")
        encoder = Mock(dimensions=2)
        encoder.query.return_value = [1, 0]
        data = KnowledgeQL(self.old, encoder).search_memories("SQLite", memory_type="ANY",
                                                             limit=1, semantic=True)
        self.assertEqual(data["mode"], "keyword")
        self.assertEqual(data["items"][0]["id"], 2)

    def test_missing_model_files(self):
        path = self.folder / "index.db"
        with closing(sqlite3.connect(path)) as db, db:
            initialize(db, 384)
            db.execute("INSERT INTO memories_vec(rowid, embedding) VALUES (1, ?)", (bytes(384 * 4),))
        self.start(path, self.folder / "missing")
        self.assertTrue(self.api("/api/overview")["source"]["fallback"])


class CommandTests(unittest.TestCase):
    def run_cli(self, *args):
        env = os.environ.copy()
        env.pop("KNOWLEDGEQL_DB", None)
        env["PYTHONUTF8"] = "1"
        # CI sets GITHUB_ACTIONS, which makes Typer colour its errors; compare plain text.
        for name in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS"):
            env.pop(name, None)
        env["_TYPER_FORCE_DISABLE_TERMINAL"] = env["NO_COLOR"] = "1"
        result = subprocess.run([sys.executable, "-m", "knowledgeql", *args], capture_output=True,
                                encoding="utf8", cwd=ROOT, env=env, timeout=30)
        result.stderr = re.sub(r"\x1b\[[0-9;]*m", "", result.stderr)
        return result

    def test_browse_requires_source(self):
        result = self.run_cli("browse", "--no-open")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--demo", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_other_commands_still_require_db(self):
        result = self.run_cli("query", "SELECT 1")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--db", result.stderr)
