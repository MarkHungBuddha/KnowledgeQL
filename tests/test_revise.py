from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest

from unittest.mock import patch

from knowledgeql import load_vec, write
from knowledgeql.redact import Rules
import test_write
from test_write import Fixed, claim

SOURCE = "決定使用 Redis 快取。可以考慮 Memcached。"
ROOT = Path(__file__).resolve().parents[1]


def item(content, quote, kind="DECISION", action="ADD", target=0):
    return dict(quote=quote, type=kind, content=content, action=action, target_id=target)


class ReviseTests(unittest.TestCase):
    """Reviewers edit a pending draft. Every edit is checked again before it can be approved."""

    setUp = test_write.WriteTests.setUp
    approve = test_write.WriteTests.approve

    def stage(self, source, *claims):
        self.file.write_text(source, encoding="utf8")
        confirm = write.preview(self.path, self.file, 7, "test", 8080)["confirm"]
        with patch("knowledgeql.write.extract", return_value=claims):
            result = write.stage(self.path, self.file, 7, "test", 8080, confirm)
        return write.review(self.path, result["review_id"])

    def staged(self):
        return self.stage(SOURCE, claim(SOURCE, kind="PROPOSAL", quote=SOURCE))

    def split(self):
        return [item("使用 Redis 快取", "決定使用 Redis 快取。"),
                item("考慮 Memcached", "可以考慮 Memcached。", "PROPOSAL")]

    def test_split_into_decision_and_proposal_invalidates_old_digest(self):
        draft = self.staged()
        result = write.revise(self.path, draft["id"], draft["digest"], self.split())
        self.assertNotEqual(result["digest"], draft["digest"])
        self.assertEqual(result["revisions"], 1)
        self.assertEqual([(c["type"], c["action"]) for c in result["changes"]],
                         [("DECISION", "ADD"), ("PROPOSAL", "ADD")])
        self.assertIn("+使用 Redis 快取", result["changes"][0]["diff"])
        for stale in (lambda: self.approve(draft),
                      lambda: write.revise(self.path, draft["id"], draft["digest"], self.split()),
                      lambda: write.reject(self.path, draft["id"], digest=draft["digest"])):
            with self.assertRaises(ValueError):
                stale()
        revised = write.review(self.path, draft["id"])
        self.assertEqual(revised["digest"], result["digest"])
        ids = self.approve(revised)["memory_ids"]
        query = self.service.query_memory
        self.assertEqual(query(f"SELECT type FROM memories WHERE id IN ({ids[0]},{ids[1]}) ORDER BY id")["rows"],
                         [["DECISION"], ["PROPOSAL"]])
        self.assertEqual(query("SELECT rowid FROM memories_fts WHERE memories_fts MATCH 'Memcached'")["rows"],
                         [[ids[1]]])
        self.assertEqual(self.service.get_excerpt(ids[0])["excerpts"][0]["text"], "決定使用 Redis 快取。")
        cleared = write.review(self.path, draft["id"])
        self.assertEqual((cleared["state"], cleared["revisions"], cleared["changes"]), ("APPROVED", 1, 2))
        self.assertNotIn("Redis", json.dumps(cleared, ensure_ascii=False))

    def test_each_change_is_checked_again_and_failures_change_nothing(self):
        draft = self.staged()
        cases = {
            "quote": [item("使用 Redis", "決定使用 Redis 快取"), item("考慮 Memcached", "可以考慮 memcached。")],
            "repeated": [item("Redis", "決定使用 Redis 快取。"), item("Redis", "可以考慮 Memcached。")],
            "target": [item("Redis", "決定使用 Redis 快取。", action="ADD", target=2)],
            "sensitive": [item("快取主機 10.42.7.19", "決定使用 Redis 快取。")],
            "shape": [item("Redis", "決定使用 Redis 快取。") | {"before": None}],
        }
        positions = {"quote": 1, "repeated": 1, "target": 0, "sensitive": 0, "shape": 0}
        for reason, items in cases.items():
            with self.subTest(reason), self.assertRaises(write.InvalidChange) as caught:
                write.revise(self.path, draft["id"], draft["digest"], items)
            self.assertEqual((caught.exception.reason, caught.exception.index), (reason, positions[reason]))
        for items in ([], [self.split()[0]] * 33, "x"):
            with self.assertRaises(write.InvalidChange):
                write.revise(self.path, draft["id"], draft["digest"], items)
        # A replacement must name a current memory of the same type.
        for kind, target in (("DECISION", 3), ("DECISION", 1), ("PROPOSAL", 99)):
            with self.subTest(target=target), self.assertRaises(write.InvalidChange) as caught:
                write.revise(self.path, draft["id"], draft["digest"],
                             [item("Redis", "決定使用 Redis 快取。", kind, "SUPERSEDE", target)])
            self.assertEqual(caught.exception.reason, "target")
        self.assertEqual(write.review(self.path, draft["id"])["digest"], draft["digest"])
        # Placeholders and custom codes: the server's rules decide what counts as sensitive.
        ok = write.revise(self.path, draft["id"], draft["digest"], [item("快取主機 [IP-1]", SOURCE)])
        with self.assertRaises(write.SensitiveText):
            write.revise(self.path, draft["id"], ok["digest"], [item("客戶 ACME-20931", SOURCE)],
                         Rules(codes=(r"ACME-\d{4,}",)))

    def test_replacement_duplicate_and_stale_group(self):
        draft = self.staged()
        result = write.revise(self.path, draft["id"], draft["digest"], [
            item("Redis", "決定使用 Redis 快取。", action="SUPERSEDE", target=2),
            item("DuckDB", "可以考慮 Memcached。", "PROPOSAL")])
        self.assertEqual([(c["action"], c["target_id"]) for c in result["changes"]],
                         [("SUPERSEDE", 2), ("DUPLICATE", 3)])
        self.assertEqual(result["changes"][0]["before"]["content"], "SQLite")
        with closing(sqlite3.connect(self.path)) as db, db:
            load_vec(db)
            db.execute("INSERT INTO memories VALUES (9,'Valkey','DECISION','ACTIVE',NULL,0,NULL,7)")
        with self.assertRaises(write.StaleReview):
            write.revise(self.path, draft["id"], result["digest"], self.split())
        write.reject(self.path, draft["id"], digest=result["digest"])

    def test_drafts_without_stored_candidates_offer_only_named_targets(self):
        draft = self.stage("Use Postgres.\nWe chose DuckDB.",
                           claim("Postgres", "SUPERSEDE", 2, quote="Use Postgres."))
        self.assertEqual([m["id"] for m in write.candidates(draft)], [2, 3])
        with closing(sqlite3.connect(self.path)) as db, db:
            payload = json.loads(db.execute("SELECT payload FROM memory_reviews").fetchone()[0])
            del payload["candidates"]
            text = write._json(payload)
            db.execute("UPDATE memory_reviews SET payload=?, digest=?", (text, write._hash(text)))
        legacy = write.review(self.path, draft["id"])
        self.assertEqual([m["id"] for m in write.candidates(legacy)], [2])
        with self.assertRaises(write.InvalidChange):
            write.revise(self.path, draft["id"], legacy["digest"],
                         [item("DuckDB", "We chose DuckDB.", "PROPOSAL", "DUPLICATE", 3)])
        result = write.revise(self.path, draft["id"], legacy["digest"],
                              [item("Postgres", "Use Postgres.", action="SUPERSEDE", target=2),
                               item("DuckDB", "We chose DuckDB.", "PROPOSAL")])
        self.assertEqual(self.approve(write.review(self.path, draft["id"]), Fixed())["state"], "APPROVED")
        self.assertEqual(len(result["changes"]), 2)

    def manual(self, *items):
        data = "\n".join(i["quote"] for i in items).encode()
        digest = write.preview(self.path, data, 7, None, 8080)["confirm"]
        staged = write.stage(self.path, data, 7, None, 8080, digest, items=list(items))
        return write.review(self.path, staged["review_id"])

    def correction(self, text="SQLite3"):
        return item(text, SOURCE, action="CORRECT", target=2) | {"reason": "誤植版本號"}

    def acceptance(self):
        return item("採用 DuckDB", "會議通過採用 DuckDB 的提案。", action="ACCEPT", target=3)

    def test_acceptance_preserves_proposal_and_links_both_ways(self):
        first = self.manual(self.acceptance())
        second = self.manual(self.acceptance())
        key, = self.approve(first)["memory_ids"]
        proposal = self.service.get_memory(3)["memory"]
        decision = self.service.get_memory(key)["memory"]
        self.assertEqual((proposal["type"], proposal["content"], proposal["status"]),
                         ("PROPOSAL", "DuckDB", "ARCHIVED"))
        self.assertEqual((decision["type"], decision["supersedes_id"]), ("DECISION", None))
        self.assertEqual(proposal["valid_to"], decision["valid_from"])
        self.assertEqual(proposal["events"], decision["events"])
        with self.assertRaises(ValueError):
            self.service.query_memory("SELECT * FROM memory_events")
        history = subprocess.run([sys.executable, "-m", "knowledgeql", "--db", str(self.path),
                                  "history", "3"], capture_output=True, encoding="utf8", timeout=30)
        self.assertEqual(history.returncode, 0, history.stderr)
        self.assertEqual(json.loads(history.stdout)["events"], decision["events"])
        self.assertEqual(proposal["events"][0]["memory_id"], key)
        self.assertEqual(self.service.get_history(key)["events"][0]["proposal_id"], 3)
        self.assertEqual(self.service.get_history(3)["current_id"], None)
        self.assertEqual(self.service.get_excerpt(key)["excerpts"][0]["text"], self.acceptance()["quote"])
        events = self.service.recent_changes()["changes"]
        self.assertEqual([e["kind"] for e in events if e["memory"]["id"] in (3, key)],
                         ["accepted", "added"])
        with self.assertRaises(write.StaleReview) as stale:
            self.approve(second)
        self.assertEqual(stale.exception.delta, dict(added=[key], ended=[3], corrected=[]))
        with self.assertRaises(write.InvalidChange):
            self.manual(self.acceptance())

    def test_correction_keeps_interval_and_indexes_and_rejects_stale_drafts(self):
        original = self.service.get_memory(2)["memory"]
        other = self.manual(item("Redis", SOURCE, action="SUPERSEDE", target=2))
        self.assertEqual(self.approve(self.manual(self.correction()))["memory_ids"], [2])
        updated = self.service.get_memory(2)["memory"]
        for field in ("type", "status", "valid_from", "valid_to", "supersedes_id"):
            self.assertEqual(updated[field], original[field])
        self.assertEqual(updated["source_count"], original["source_count"] + 1)
        event = updated["events"][0]
        self.assertEqual((event["old_content"], event["new_content"], event["reason"]),
                         ("SQLite", "SQLite3", "誤植版本號"))
        self.assertEqual(self.service.recent_changes()["changes"][0]["kind"], "corrected")
        self.assertEqual(self.service.overview()["totals"]["updated_at"], event["at"])
        self.assertEqual(self.service.get_history(1)["events"], [event])
        query = self.service.query_memory
        self.assertEqual(query("SELECT rowid FROM memories_fts WHERE memories_fts MATCH 'SQLite3'")["rows"], [[2]])
        self.assertEqual(query("SELECT rowid FROM memories_vec WHERE rowid=2")["rows"], [[2]])
        self.approve(self.manual(self.correction("SQLite")))
        with self.assertRaises(write.StaleReview) as stale:
            self.approve(other)
        self.assertEqual(stale.exception.delta["corrected"], [2])
        new, = self.approve(self.manual(item("Redis", SOURCE, action="SUPERSEDE", target=2)))["memory_ids"]
        history = self.service.get_history(new)
        self.assertEqual([v["id"] for v in history["versions"]], [1, 2, new])
        self.assertEqual(len(history["events"]), 2)
        self.assertEqual(history["versions"][1]["valid_to"], history["versions"][2]["valid_from"])

    def test_manual_action_validation(self):
        for bad in (self.correction("SQLite"), self.correction("x") | {"reason": " "},
                    self.correction() | {"reason": "IP 10.1.2.3"},
                    self.correction() | {"target_id": 3},
                    self.acceptance() | {"target_id": 2},
                    self.acceptance() | {"type": "RULE"},
                    self.acceptance() | {"content": "SQLite"},
                    self.acceptance() | {"reason": "x"}):
            with self.subTest(bad=bad), self.assertRaises(write.InvalidChange):
                self.manual(bad)
        self.assertEqual(write.review(self.path)["pending"], [])

    def test_event_and_indexes_roll_back_together(self):
        draft = self.manual(self.correction(), self.acceptance())
        with closing(sqlite3.connect(self.path)) as db:
            load_vec(db)
            before = db.execute("SELECT embedding FROM memories_vec WHERE rowid=2").fetchone()
            db.execute("""CREATE TRIGGER fail_event BEFORE INSERT ON memory_episode_links
                       WHEN NEW.memory_id > 4 BEGIN SELECT RAISE(ABORT, 'late failure'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "late failure"):
                self.approve(draft)
            self.assertEqual(db.execute("SELECT embedding FROM memories_vec WHERE rowid=2").fetchone(), before)
            self.assertFalse(db.execute("SELECT rowid FROM memories_fts WHERE memories_fts MATCH 'SQLite3'").fetchall())
            self.assertEqual(db.execute("SELECT count(*) FROM raw_logs").fetchone()[0], 2)
        self.assertEqual(self.service.get_memory(2)["memory"]["content"], "SQLite")
        self.assertEqual(self.service.get_memory(3)["memory"]["status"], "ACTIVE")
        self.assertEqual(self.service.get_history(2)["events"], [])
        self.assertEqual(write.review(self.path)["pending"], [draft["id"]])

    def test_manual_cli_preview_stage_and_approve(self):
        self.file.write_bytes(SOURCE.encode("utf8"))
        args = [sys.executable, "-m", "knowledgeql", "--db", str(self.path), "import",
                str(self.file), "--group", "7", "--manual"]

        def run(*extra, stdin=None):
            result = subprocess.run([*args, *extra], capture_output=True, encoding="utf8",
                                    input=stdin, env=os.environ | {"PYTHONUTF8": "1"}, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        shown = run()
        self.assertIsNone(shown["destination"])
        self.assertEqual(write.review(self.path)["pending"], [])
        result = run("--confirm", shown["confirm"], "--changes", "-",
                     stdin=json.dumps(self.split(), ensure_ascii=False))
        draft = write.review(self.path, result["review_id"])
        self.assertEqual([c["type"] for c in draft["changes"]], ["DECISION", "PROPOSAL"])
        self.approve(draft)
        self.assertTrue(write.review(self.path, draft["id"])["cleared"])

    def test_cli_revise_reads_a_json_file_or_stdin(self):
        draft = self.staged()
        changes = self.path.with_name("changes.json")
        changes.write_text(json.dumps(self.split(), ensure_ascii=False), encoding="utf8")
        env = os.environ | {"PYTHONUTF8": "1"}
        env.pop("KNOWLEDGEQL_DB", None)

        def run(*args, stdin=None):
            return subprocess.run([sys.executable, "-m", "knowledgeql", "--db", str(self.path), *args],
                                  capture_output=True, encoding="utf8", cwd=ROOT, env=env,
                                  input=stdin, timeout=30)
        first = run("revise", str(draft["id"]), str(changes), "--digest", draft["digest"])
        self.assertEqual(first.returncode, 0, first.stderr)
        digest = json.loads(first.stdout)["digest"]
        failed = run("revise", str(draft["id"]), "-", "--digest", digest,
                     stdin=json.dumps([item("x", "not in source")]))
        self.assertEqual(failed.returncode, 1)
        self.assertIn("(change 1)", failed.stderr)
        second = run("revise", str(draft["id"]), "-", "--digest", digest,
                     stdin=json.dumps(self.split()[:1], ensure_ascii=False))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(json.loads(second.stdout)["revisions"], 2)


if __name__ == "__main__":
    unittest.main()
