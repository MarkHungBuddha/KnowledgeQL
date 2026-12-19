from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from knowledgeql import catalog, load_vec, upgrade, write
from knowledgeql.service import KnowledgeQL
from test_write import local_chat

ROOT = Path(__file__).resolve().parents[1]
V010 = Path(__file__).with_name("fixtures") / "v0_1_0"  # frozen from the v0.1.0 tag


def legacy_database(path: Path, data: str, dimensions: int = 2) -> Path:
    """Build a file exactly as v0.1.0 laid it out: its schema, no format marker."""
    with closing(sqlite3.connect(path)) as db:
        load_vec(db)
        db.executescript(V010.joinpath("schema.sql").read_text("utf8")
                         .replace("__DIM__", str(dimensions)))
        db.executescript(data)
        db.commit()
    return path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path: Path, sql: str) -> list[tuple]:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        load_vec(db)
        return [tuple(row) for row in db.execute(sql)]


def choose(plan: dict, **actions) -> dict:
    for item in plan["memories"]:
        item["action"] = actions.get(f"m{item['id']}", actions.get("default", item["action"]))
    return plan


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.old = legacy_database(self.dir / "old.db", V010.joinpath("sample.sql").read_text("utf8"))
        self.new = self.dir / "new.db"

    def demo_legacy(self):
        return legacy_database(self.dir / "demo-old.db", (ROOT / "knowledgeql/demo.sql").read_text("utf8"))

    def test_check_reports_v01_as_read_only_plaintext(self):
        result = upgrade.check(self.old)
        self.assertEqual((result["format"], result["user_version"], result["writable"]),
                         ("v0.1", 0, False))
        self.assertEqual(result["counts"]["memories"], 4)
        self.assertEqual(result["counts"]["memory_episode_links"], 4)
        self.assertEqual(result["problems"], [])
        self.assertIn("plain text", result["notice"][0])
        self.assertIn("upgrade-plan", result["next"])

    def test_v01_file_refuses_writes_before_any_model_call(self):
        before = digest(self.old)
        source = self.dir / "note.txt"
        source.write_text("Use Redis.", encoding="utf8")
        with patch("knowledgeql.write.extract") as model:
            with self.assertRaisesRegex(ValueError, "read-only"):
                write.preview(self.old, source, 7, "test", 8080)
            model.assert_not_called()
        for change in (lambda: write.reject(self.old, 1),
                       lambda: upgrade.confirm_legacy(self.old, None)):
            with self.assertRaisesRegex(ValueError, "read-only"):
                change()
        # Reading keeps working on the old file, unchanged.
        self.assertEqual(KnowledgeQL(self.old).query_memory(
            "SELECT content FROM memories WHERE status = 'ACTIVE' ORDER BY id")["rows"],
            [["SQLite"], ["DuckDB"], ["Run offline"]])
        self.assertEqual(digest(self.old), before)

    def test_round_trip_keeps_versions_links_and_counts(self):
        before = digest(self.old)
        plan = upgrade.plan(self.old)
        self.assertEqual([m["action"] for m in plan["memories"]], ["pending"] * 4)
        self.assertEqual(plan["retention"], "excerpts")
        plan["retention"] = "full"
        result = upgrade.convert(self.old, plan, self.new)
        self.assertEqual(result["memories"], {"keep": 0, "pending": 4, "drop": 0})
        self.assertEqual(result["before"], result["after"])
        check = upgrade.check(self.new)
        self.assertEqual((check["format"], check["user_version"], check["writable"]),
                         ("v0.2", 2, True))
        self.assertEqual(check["legacy_pending"], 4)
        for sql in ("SELECT * FROM memories ORDER BY id",
                    "SELECT * FROM memory_episode_links ORDER BY 1, 2",
                    "SELECT id, raw_log_id, content, occurred_at FROM episodes ORDER BY id",
                    "SELECT id, content, recorded_at FROM raw_logs ORDER BY id",
                    "SELECT * FROM theme_edges ORDER BY 1, 2, 3",
                    "SELECT rowid, embedding FROM memories_vec ORDER BY rowid"):
            self.assertEqual(rows(self.new, sql), rows(self.old, sql), sql)
        old, new = KnowledgeQL(self.old), KnowledgeQL(self.new)
        sql = "SELECT id, content FROM memories WHERE content LIKE '%SQL%' ORDER BY id"
        self.assertEqual(new.query_memory(sql), old.query_memory(sql))
        fields = ("episode_id", "occurred_at", "episode", "raw_log_id", "recorded_at", "raw_log")
        self.assertEqual(*[[{k: s[k] for k in fields} for s in kb.get_evidence(2)["sources"]]
                           for kb in (new, old)])
        self.assertEqual(new.get_evidence(2)["sources"][0]["kept"], "full")
        self.assertEqual(rows(self.new, "SELECT reference FROM raw_logs ORDER BY id"),
                         [("old.db raw log 1",), ("old.db raw log 2",)])
        self.assertEqual([v["id"] for v in catalog.get_history(self.new, 2)["versions"]], [1, 2])
        self.assertEqual(digest(self.old), before)
        self.assertFalse([p for p in self.dir.iterdir() if p.name.endswith((".partial", "-journal"))])

    def test_choices_drop_unlinked_sources_and_protect_chains(self):
        old = self.demo_legacy()
        plan = upgrade.plan(old)
        self.assertEqual(len(plan["memories"]), 41)
        with self.assertRaisesRegex(ValueError, "Memory 2 replaces memory 1"):
            upgrade.convert(old, choose(json.loads(json.dumps(plan)), m1="drop"), self.new)
        self.assertFalse(self.new.exists())
        # #10 is an archived proposal whose meeting record no other memory cites.
        only = rows(old, "SELECT DISTINCT e.raw_log_id FROM memory_episode_links l "
                         "JOIN episodes e ON e.id = l.episode_id WHERE l.memory_id = 10 "
                         "AND e.raw_log_id NOT IN (SELECT e2.raw_log_id FROM memory_episode_links l2 "
                         "JOIN episodes e2 ON e2.id = l2.episode_id WHERE l2.memory_id <> 10)")
        self.assertTrue(only)
        result = upgrade.convert(old, choose(plan, default="keep", m10="drop", m3="pending"), self.new)
        self.assertEqual(result["memories"], {"keep": 39, "pending": 1, "drop": 1})
        after = result["after"]
        self.assertEqual(after["memories"], 40)
        self.assertEqual(after["raw_logs"], result["before"]["raw_logs"] - len(only))
        self.assertEqual(after["themes"], 8)
        self.assertEqual(rows(self.new, "SELECT memory_id FROM legacy_pending"), [(3,)])
        self.assertFalse(rows(self.new, "SELECT 1 FROM memories WHERE id = 10"))
        self.assertEqual([v["id"] for v in catalog.get_history(self.new, 25)["versions"]], [23, 24, 25])
        # Fixed views behave as on a fresh demo database.
        self.assertEqual(catalog.get_excerpt(self.new, 2)["excerpts"][0]["text"],
                         "本機資料庫改用 SQLite，取代 PostgreSQL。")

    def test_plan_must_match_the_file(self):
        plan = upgrade.plan(self.old)
        cases = {
            "exactly the memories": lambda p: p["memories"].pop(),
            "keep, pending or drop": lambda p: p["memories"][0].update(action="delete"),
            "distinct integer id": lambda p: p["memories"][1].update(id=1),
            "changed after the plan": lambda p: p["source"].update(fingerprint="0" * 64),
        }
        for message, edit in cases.items():
            broken = json.loads(json.dumps(plan))
            edit(broken)
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                upgrade.convert(self.old, broken, self.new)
        with self.assertRaisesRegex(ValueError, "upgrade-plan"):
            upgrade.convert(self.old, {"kind": "other"} | {"source": plan["source"]}, self.new)
        with closing(sqlite3.connect(self.old)) as db, db:
            load_vec(db)  # the update trigger touches the vector table
            db.execute("UPDATE memories SET content = 'SQLite 3' WHERE id = 2")
        with self.assertRaisesRegex(ValueError, "changed after the plan"):
            upgrade.convert(self.old, plan, self.new)
        self.new.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "already exists"):
            upgrade.convert(self.old, upgrade.plan(self.old), self.new)
        with self.assertRaisesRegex(ValueError, "new file"):
            upgrade.convert(self.old, upgrade.plan(self.old), self.old)
        self.new.unlink()
        upgrade.convert(self.old, upgrade.plan(self.old), self.new)
        with self.assertRaisesRegex(ValueError, "already uses the current format"):
            upgrade.plan(self.new)

    def test_failure_midway_leaves_original_usable_and_no_output(self):
        before = digest(self.old)
        real = upgrade._insert
        calls = []

        def fail_on_fourth(*args):
            calls.append(args[1])
            if len(calls) == 4:
                raise sqlite3.OperationalError("disk I/O error")
            return real(*args)

        with patch("knowledgeql.upgrade._insert", fail_on_fourth):
            with self.assertRaisesRegex(sqlite3.OperationalError, "disk I/O"):
                upgrade.convert(self.old, upgrade.plan(self.old), self.new)
        self.assertEqual(calls[-1], "episodes")
        self.assertFalse(self.new.exists())
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["old.db"])
        self.assertEqual(digest(self.old), before)
        self.assertEqual(upgrade.check(self.old)["counts"]["memories"], 4)
        # A failed check after copying also discards the copy.
        with patch("knowledgeql.upgrade._verify", side_effect=ValueError("copy mismatch")):
            with self.assertRaisesRegex(ValueError, "copy mismatch"):
                upgrade.convert(self.old, upgrade.plan(self.old), self.new)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["old.db"])
        upgrade.convert(self.old, upgrade.plan(self.old), self.new)
        self.assertEqual(upgrade.check(self.new)["counts"]["memories"], 4)

    def test_unconfirmed_memories_stay_out_of_model_requests(self):
        plan = choose(upgrade.plan(self.old), default="pending", m2="keep")
        upgrade.convert(self.old, plan, self.new)
        source = self.dir / "note.txt"
        source.write_text("Use Redis for caching.", encoding="utf8")

        def prompt():
            with local_chat('{"claims": []}') as (port, requests):
                confirm = write.preview(self.new, source, 7, "test", port)["confirm"]
                with self.assertRaises(ValueError):
                    write.stage(self.new, source, 7, "test", port, confirm)
            return json.dumps(requests, ensure_ascii=False)

        sent = prompt()
        self.assertIn("SQLite", sent)
        self.assertNotIn("DuckDB", sent)
        self.assertEqual(upgrade.confirm_legacy(self.new, [3]), {"confirmed": [3], "remaining": 2})
        self.assertIn("DuckDB", prompt())
        with self.assertRaisesRegex(ValueError, r"Not waiting for confirmation: \[2\]"):
            upgrade.confirm_legacy(self.new, [2])
        self.assertEqual(upgrade.confirm_legacy(self.new, None), {"confirmed": [1, 4], "remaining": 0})

    def test_reviews_are_not_carried(self):
        with closing(sqlite3.connect(self.old)) as db, db:
            db.execute(write.REVIEWS)
            db.execute("INSERT INTO memory_reviews(payload, digest, state) "
                       "VALUES ('{\"source\":\"secret draft\"}', 'x', 'PENDING')")
        plan = upgrade.plan(self.old)
        self.assertEqual(plan["not_carried"]["reviews"], {"PENDING": 1})
        result = upgrade.convert(self.old, plan, self.new)
        self.assertEqual(result["not_carried"]["reviews"], {"PENDING": 1})
        self.assertEqual(write.review(self.new), {"pending": []})
        self.assertNotIn(b"secret draft", self.new.read_bytes())

    def test_unknown_files_are_not_converted(self):
        other = self.dir / "other.db"
        with closing(sqlite3.connect(other)) as db:
            db.execute("CREATE TABLE notes (id INTEGER)")
        result = upgrade.check(other)
        self.assertEqual(result["format"], "unknown")
        self.assertFalse(result["writable"])
        with self.assertRaisesRegex(ValueError, "Expected a v0.1 database"):
            upgrade.plan(other)
        with closing(sqlite3.connect(self.old)) as db:
            db.execute("PRAGMA user_version = 9")
        self.assertEqual(upgrade.check(self.old)["format"], "newer")
        with self.assertRaisesRegex(ValueError, "Unsupported database format"):
            write.reject(self.old, 1)

    def test_new_databases_use_the_current_format(self):
        path = self.dir / "fresh.db"
        write.create_database(path, "General", True)
        self.assertEqual(upgrade.check(path)["format"], "v0.2")
        self.assertEqual(rows(path, "PRAGMA user_version"), [(2,)])


class UpgradeCommandTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "knowledgeql", *args], cwd=self.dir,
                              capture_output=True, text=True, encoding="utf8", timeout=60,
                              env={**os.environ, "PYTHONPATH": str(ROOT)})

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        legacy_database(self.dir / "old.db", V010.joinpath("sample.sql").read_text("utf8"))

    def test_check_plan_upgrade_and_confirm(self):
        check = self.run_cli("--db", "old.db", "check")
        self.assertEqual(json.loads(check.stdout)["format"], "v0.1", check.stderr)
        made = self.run_cli("--db", "old.db", "upgrade-plan", "plan.json")
        self.assertEqual(made.returncode, 0, made.stderr)
        self.assertIn("plain text", made.stderr)
        again = self.run_cli("--db", "old.db", "upgrade-plan", "plan.json")
        self.assertEqual(again.returncode, 1)
        plan = json.loads((self.dir / "plan.json").read_text("utf8"))
        (self.dir / "plan.json").write_text(json.dumps(choose(plan, m1="keep", m2="keep")), "utf8")
        done = self.run_cli("--db", "old.db", "upgrade", "--plan", "plan.json", "new.db")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["memories"], {"keep": 2, "pending": 2, "drop": 0})
        self.assertIn("still holds every raw log in plain text", done.stderr)
        refused = self.run_cli("--db", "old.db", "reject", "1")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("read-only", refused.stderr)
        self.assertEqual(self.run_cli("--db", "new.db", "confirm-legacy").returncode, 2)
        confirmed = self.run_cli("--db", "new.db", "confirm-legacy", "--all")
        self.assertEqual(json.loads(confirmed.stdout), {"confirmed": [3, 4], "remaining": 0})


@unittest.skipUnless(os.environ.get("KNOWLEDGEQL_V010_PYTHON"),
                     "set KNOWLEDGEQL_V010_PYTHON to a Python with knowledgeql 0.1.0 installed")
class ReleaseFileTests(unittest.TestCase):
    """Convert a file the released v0.1.0 package wrote, then read the copy back with it."""

    def test_released_demo_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "release.db", Path(tmp) / "new.db"
            released = [os.environ["KNOWLEDGEQL_V010_PYTHON"], "-I", "-m", "knowledgeql"]
            # The released package needs no encoder here; keep this run's E5 setting away.
            env = {k: v for k, v in os.environ.items() if not k.startswith("KNOWLEDGEQL_")}
            made = subprocess.run([*released, "--db", str(old), "demo"], capture_output=True,
                                  text=True, timeout=60, env=env)
            self.assertEqual(made.returncode, 0, made.stderr)
            self.assertEqual(upgrade.check(old)["format"], "v0.1")
            result = upgrade.convert(old, upgrade.plan(old), new)
            self.assertEqual(result["before"], result["after"])
            sql = "SELECT id, content, status FROM memories ORDER BY id"
            back = subprocess.run([*released, "--db", str(new), "query", sql],
                                  capture_output=True, text=True, timeout=60, env=env)
            self.assertEqual(back.returncode, 0, back.stderr)
            self.assertEqual(json.loads(back.stdout), KnowledgeQL(new).query_memory(sql))


if __name__ == "__main__":
    unittest.main()
