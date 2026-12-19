from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from urllib.parse import quote

from knowledgeql.browse import ASSETS, DemoPreview

ROOT = Path(__file__).resolve().parents[1]


class PreviewTests(unittest.TestCase):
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


class CommandTests(unittest.TestCase):
    def run_cli(self, *args):
        env = os.environ.copy()
        env.pop("KNOWLEDGEQL_DB", None)
        env["PYTHONUTF8"] = "1"
        return subprocess.run([sys.executable, "-m", "knowledgeql", *args], capture_output=True,
                              encoding="utf8", cwd=ROOT, env=env, timeout=30)

    def test_browse_requires_demo(self):
        result = self.run_cli("browse", "--no-open")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--demo", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_other_commands_still_require_db(self):
        result = self.run_cli("query", "SELECT 1")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--db", result.stderr)
