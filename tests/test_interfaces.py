import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from knowledgeql import initialize
from knowledgeql.embedding import LocalE5, rebuild_index
from knowledgeql.server import FIXED_TOOLS, SQL_TOOLS
from knowledgeql.service import KnowledgeQL
from knowledgeql.write import create_preview_database

ROOT = Path(__file__).resolve().parents[1]
QUERY = "SELECT id, content FROM current_memories WHERE type = 'DECISION'"
SEMANTIC = "SELECT m.id FROM memories m WHERE SEMANTIC_MATCH(m.content, 'database', 1) > -1"


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fact # 1.db"
        with closing(sqlite3.connect(self.path)) as db:
            initialize(db, 2)
            db.executescript((ROOT / "knowledgeql/sample.sql").read_text("utf8"))
        self.service = KnowledgeQL(self.path)

    def test_schema_and_results(self):
        schema = self.service.describe_schema()
        self.assertIn("valid_from", schema["tables"]["current_memories"])
        self.assertNotIn("sqlite_schema", schema["tables"])
        self.assertFalse(schema["encoder_configured"])
        result = self.service.query_memory("SELECT id, id FROM memories WHERE id = 9")
        self.assertEqual(result, {"columns": ["id", "id"], "rows": []})
        result = self.service.query_memory("SELECT embedding FROM memories_vec WHERE rowid=1")
        self.assertEqual(result["rows"], [[{"blob_bytes": 8}]])

    def test_explain_skips_execution_and_inference(self):
        plan = KnowledgeQL(self.path.with_name("missing.db")).explain_query(SEMANTIC)
        self.assertIn("MATCH", plan["sql"])
        self.assertNotIn("database", plan["sql"])
        self.assertIn("vector", plan["parameters"].values())
        with self.assertRaises(ValueError):
            self.service.explain_query("DROP TABLE memories")
        with self.assertRaises(ValueError):
            self.service.query_memory(SEMANTIC)

    def test_evidence_history_missing_and_unlinked(self):
        self.assertFalse(self.service.get_evidence(900)["found"])
        with self.assertRaises(ValueError):
            self.service.get_evidence(True)
        self.assertEqual(self.service.get_evidence(1)["sources"][0]["raw_log"], "Choose PostgreSQL.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM memory_episode_links WHERE memory_id=4")
            db.execute("INSERT INTO memory_episode_links VALUES (2,1)")
        self.assertEqual(self.service.get_evidence(4), {"memory_id": 4, "found": True, "sources": []})
        self.assertEqual([s["episode_id"] for s in self.service.get_evidence(2)["sources"]], [1, 2])

    def cli(self, *args, stdin="", success=True):
        env = os.environ.copy()
        env.pop("KNOWLEDGEQL_E5_DIR", None)
        env["PYTHONUTF8"] = "1"
        result = subprocess.run([sys.executable, "-m", "knowledgeql", "--db", str(self.path), *args],
                                input=stdin, capture_output=True, encoding="utf8",
                                cwd=ROOT, env=env, timeout=30)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)
        self.assertTrue(result.stderr)

    def test_cli_subprocess(self):
        self.assertEqual(self.cli("schema"), self.service.describe_schema())
        self.assertEqual(self.cli("query", QUERY)["rows"], [[2, "SQLite"]])
        self.assertEqual(self.cli("query", "-", stdin="SELECT '繁體中文'")["rows"], [["繁體中文"]])
        self.assertEqual(self.cli("explain", SEMANTIC), self.service.explain_query(SEMANTIC))
        self.assertEqual(self.cli("evidence", "2"), self.service.get_evidence(2))
        self.cli("query", "DELETE FROM memories", success=False)
        self.cli("query", SEMANTIC, success=False)

    def client(self, *options, serve=()):
        transport = StdioTransport(command=sys.executable,
                                   args=["-m", "knowledgeql", "--db", str(self.path), *options,
                                         "serve", *serve],
                                   cwd=str(ROOT), env={"KNOWLEDGEQL_E5_DIR": "", "PYTHONUTF8": "1"})
        return Client(transport)

    def test_mcp_stdio(self):
        async def run():
            async with self.client() as client:
                tools = await client.list_tools()
                self.assertEqual({t.name for t in tools}, {
                    "describe_schema", "query_memory", "explain_query", "get_evidence",
                    "search_current", "get_memory", "get_history", "get_excerpt"})
                for tool in tools:
                    self.assertTrue(tool.annotations.read_only_hint)
                calls = [("describe_schema", {}), ("query_memory", {"sql": QUERY}),
                         ("explain_query", {"sql": SEMANTIC}), ("get_evidence", {"memory_id": 1})]
                for name, args in calls:
                    result = await client.call_tool(name, args)
                    self.assertEqual(result.structured_content, getattr(self.service, name)(**args))
                denied = await client.call_tool("query_memory", {"sql": "DELETE FROM memories"},
                                                raise_on_error=False)
                self.assertTrue(denied.is_error)
                invalid = await client.call_tool("get_evidence", {"memory_id": True},
                                                 raise_on_error=False)
                self.assertTrue(invalid.is_error)
                result = await client.call_tool("query_memory", {"sql": QUERY})
                self.assertEqual(result.structured_content["rows"], [[2, "SQLite"]])

        asyncio.run(asyncio.wait_for(run(), timeout=45))

    def test_mcp_rejects_unknown_tool_set(self):
        result = subprocess.run([sys.executable, "-m", "knowledgeql", "--db", str(self.path),
                                 "serve", "--tools", "sql"], capture_output=True, encoding="utf8",
                                cwd=ROOT, env=os.environ | {"PYTHONUTF8": "1"}, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)

    @unittest.skipUnless(os.getenv("KNOWLEDGEQL_E5_DIR"), "Set KNOWLEDGEQL_E5_DIR for local semantic search")
    def test_local_model_over_both_transports(self):
        directory = str(Path(os.environ["KNOWLEDGEQL_E5_DIR"]).resolve())
        model = LocalE5(directory)
        self.path = self.path.with_name("semantic.db")
        with closing(sqlite3.connect(self.path)) as db:
            initialize(db, model.dimensions)
            db.executescript("""
                INSERT INTO themes VALUES (1, 'Storage');
                INSERT INTO memories VALUES
                    (1,'資料庫採用 SQLite','DECISION','ACTIVE',NULL,0,NULL,1),
                    (2,'週末去爬山','FACT','ACTIVE',NULL,0,NULL,1);
            """)
            rebuild_index(db, model)
        expected = {"columns": ["id"], "rows": [[1]]}
        self.assertEqual(self.cli("--model", directory, "query", SEMANTIC), expected)

        async def run():
            async with self.client("--model", directory) as client:
                result = await client.call_tool("query_memory", {"sql": SEMANTIC})
                self.assertEqual(result.structured_content, expected)

        asyncio.run(asyncio.wait_for(run(), timeout=60))


class FixedViewMcpTests(unittest.TestCase):
    """Agents get the same answers as the local browser, on the browser's demo database."""

    # Raw log #2 also records these; get_excerpt(2) must quote only the SQLite sentence.
    OTHER_SENTENCES = ("DuckDB", "離線")
    CALLS = [
        ("search_current", {}),
        ("search_current", {"query": "資料庫"}),
        ("search_current", {"query": "DuckDB", "memory_type": "PROPOSAL"}),
        ("search_current", {"theme_id": 1, "memory_type": "ANY", "limit": 5}),
        ("get_memory", {"memory_id": 2}),
        ("get_memory", {"memory_id": 999}),
        ("get_history", {"memory_id": 2}),
        ("get_history", {"memory_id": 1}),
        ("get_excerpt", {"memory_id": 2}),
        ("get_excerpt", {"memory_id": 41}),
        ("get_excerpt", {"memory_id": 5}),
    ]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "demo.db"
        create_preview_database(self.path)
        self.service = KnowledgeQL(self.path)

    client = InterfaceTests.client

    def test_fixed_views_match_python(self):
        async def run():
            async with self.client() as client:
                for name, args in self.CALLS:
                    with self.subTest(tool=name, args=args):
                        result = await client.call_tool(name, args)
                        self.assertEqual(result.structured_content,
                                         getattr(self.service, name)(**args))
                for name, args in [("search_current", {"memory_type": "SECRET"}),
                                   ("search_current", {"limit": 0}),
                                   ("get_history", {"memory_id": -1}),
                                   ("get_excerpt", {"memory_id": True})]:
                    with self.subTest(tool=name, args=args):
                        denied = await client.call_tool(name, args, raise_on_error=False)
                        self.assertTrue(denied.is_error)

        asyncio.run(asyncio.wait_for(run(), timeout=45))

    def test_excerpt_over_mcp_omits_rest_of_raw_log(self):
        with closing(sqlite3.connect(self.path)) as db:
            raw_log = db.execute("SELECT content FROM raw_logs WHERE id = 2").fetchone()[0]
        for other in self.OTHER_SENTENCES:
            self.assertIn(other, raw_log)

        async def run():
            async with self.client(serve=("--tools", "fixed")) as client:
                result = await client.call_tool("get_excerpt", {"memory_id": 2})
                payload = json.dumps(result.structured_content, ensure_ascii=False)
                texts = [c.text for c in result.content if hasattr(c, "text")]
                self.assertEqual([e["text"] for e in result.structured_content["excerpts"]],
                                 ["本機資料庫改用 SQLite，取代 PostgreSQL。"])
                for other in self.OTHER_SENTENCES:
                    self.assertNotIn(other, payload)
                    for text in texts:
                        self.assertNotIn(other, text)

        asyncio.run(asyncio.wait_for(run(), timeout=45))

    def test_fixed_tool_set_hides_sql_and_raw_logs(self):
        async def run():
            async with self.client(serve=("--tools", "fixed")) as client:
                tools = await client.list_tools()
                self.assertEqual([t.name for t in tools], list(FIXED_TOOLS))
                for tool in tools:
                    self.assertTrue(tool.annotations.read_only_hint)
                    self.assertFalse(tool.annotations.destructive_hint)
                    self.assertFalse(tool.annotations.open_world_hint)
                for name in SQL_TOOLS:
                    with self.subTest(tool=name):
                        args = {"memory_id": 2} if name == "get_evidence" else {"sql": "SELECT 1"}
                        if name == "describe_schema":
                            args = {}
                        hidden = await client.call_tool(name, args, raise_on_error=False)
                        self.assertTrue(hidden.is_error)
                        self.assertNotIn("DuckDB", str(hidden.content))
                result = await client.call_tool("search_current", {"query": "資料庫"})
                self.assertEqual(result.structured_content, self.service.search_current("資料庫"))

        asyncio.run(asyncio.wait_for(run(), timeout=45))
