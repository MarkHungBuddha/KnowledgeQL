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
from knowledgeql.service import KnowledgeQL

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

    def client(self, *options):
        transport = StdioTransport(command=sys.executable,
                                   args=["-m", "knowledgeql", "--db", str(self.path), *options, "serve"],
                                   cwd=str(ROOT), env={"KNOWLEDGEQL_E5_DIR": "", "PYTHONUTF8": "1"})
        return Client(transport)

    def test_mcp_stdio(self):
        async def run():
            async with self.client() as client:
                tools = await client.list_tools()
                self.assertEqual({t.name for t in tools}, {
                    "describe_schema", "query_memory", "explain_query", "get_evidence"})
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
