"""Approval and keyword lookup remain available while vectors are missing."""

from contextlib import closing
import os
import sqlite3
import unittest
from unittest.mock import Mock

from knowledgeql import load_vec, upgrade, write
from knowledgeql.service import KnowledgeQL
from test_upgrade import V010, digest, legacy_database
import test_write
from test_write import Fixed, claim


class DeferredIndexTests(unittest.TestCase):
    setUp = test_write.WriteTests.setUp
    stage = test_write.WriteTests.stage
    approve = test_write.WriteTests.approve
    cli = test_write.WriteTests.cli

    def correct(self, text):
        source = text.encode("utf8")
        change = dict(type="DECISION", content=text, quote=text, action="CORRECT",
                      target_id=2, reason="Typo")
        token = write.preview(self.path, source, 7, None, 8080)["confirm"]
        staged = write.stage(self.path, source, 7, None, 8080, token, items=[change])
        return write.review(self.path, staged["review_id"])

    def test_mixed_approval_keyword_fallback_and_incremental_rebuild(self):
        draft = self.stage(claim("Use Redis", "SUPERSEDE", 2), claim("Consider Memcached", kind="PROPOSAL"),
                           claim("DuckDB", kind="PROPOSAL"))
        approved = self.approve(draft, None)
        self.assertEqual(approved["memory_ids"], [5, 6, 3])
        self.assertEqual(approved["pending"], 2)
        self.assertEqual(self.service.overview()["index"], dict(total=6, indexed=4, pending=2))
        self.assertEqual(self.service.get_history(2)["current_id"], 5)
        self.assertEqual(self.service.get_excerpt(5)["excerpts"][0]["text"], "Use Redis")
        for term, kind, key in [("Redis", "DECISION", 5), ("Memcached", "PROPOSAL", 6)]:
            matches = self.service.search_current(term, memory_type=kind)
            self.assertEqual([m["id"] for m in matches["items"]], [key])
        encoder = Fixed()
        encoder.query = Mock(return_value=[1, 0])
        encoder.passage = Mock(return_value=[1, 0])
        service = KnowledgeQL(self.path, encoder)
        result = service.search_memories("Redis", semantic=True)
        self.assertEqual((result["mode"], result["fallback"]), ("keyword", "pending"))
        self.assertEqual(result["index"], dict(total=6, indexed=4, pending=2))
        # A complete subset still supports semantic ranking.
        covered = service.search_memories("offline", memory_type="RULE", semantic=True)
        self.assertEqual((covered["mode"], covered["fallback"]), ("semantic", None))
        self.assertEqual([m["id"] for m in result["items"]], [5])
        rebuilt = write.rebuild_index(self.path, encoder)
        self.assertEqual((rebuilt["indexed"], rebuilt["pending"]), (2, 0))
        self.assertEqual(service.search_memories("Redis", semantic=True)["mode"], "semantic")
        self.assertEqual(write.rebuild_index(self.path, encoder)["indexed"], 0)
        self.assertEqual([c.args[0] for c in encoder.passage.call_args_list], ["Use Redis", "Consider Memcached"])
        self.assertEqual(write.index_status(self.path), dict(total=6, indexed=6, pending=0))

    def test_short_and_failed_queries_explain_keyword_fallback(self):
        encoder = Fixed()
        encoder.query = Mock(side_effect=RuntimeError("inference failed"))
        service = KnowledgeQL(self.path, encoder)
        short = service.search_memories("SQ", semantic=True)
        self.assertEqual((short["mode"], short["fallback"]), ("keyword", "short"))
        encoder.query.assert_not_called()
        failed = service.search_memories("SQLite", semantic=True)
        self.assertEqual((failed["mode"], failed["fallback"]), ("keyword", "encoder"))
        self.assertEqual([m["id"] for m in failed["items"]], [2])
        self.assertIsNone(service.search_memories("SQLite")["fallback"])

    def test_proposal_acceptance_without_encoder_keeps_original_vector(self):
        source = b"We chose DuckDB."
        token = write.preview(self.path, source, 7, None, 8080)["confirm"]
        change = dict(type="DECISION", content="Use DuckDB", quote=source.decode(),
                      action="ACCEPT", target_id=3)
        staged = write.stage(self.path, source, 7, None, 8080, token, items=[change])
        result = self.approve(write.review(self.path, staged["review_id"]), None)
        self.assertEqual((result["memory_ids"], result["pending"]), ([5], 1))
        self.assertEqual(self.service.get_history(5)["events"][0]["proposal_id"], 3)
        self.assertEqual(self.service.search_current("DuckDB")["items"][0]["id"], 5)
        self.assertEqual(self.service.query_memory("SELECT rowid FROM memories_vec WHERE rowid=3")["rows"], [[3]])

    def test_rebuild_crosses_batch_boundary_and_counts_only_linked_vectors(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            load_vec(db)
            db.execute("DELETE FROM memories_vec WHERE rowid=1")  # A historical decision.
            db.execute("INSERT INTO memories_vec(rowid,embedding) VALUES (999,'[0,1]')")
            db.executemany("INSERT INTO memories VALUES (?,?,'FACT','ACTIVE',NULL,0,NULL,7)",
                           [(i, f"Fact {i}") for i in range(5, 70)])
        self.assertEqual(write.index_status(self.path), dict(total=69, indexed=3, pending=66))
        encoder = Fixed()
        encoder.passage = Mock(return_value=[1, 0])
        result = write.rebuild_index(self.path, encoder)
        self.assertEqual(result, dict(indexed=66, skipped=0, pending=0, blocked=0))
        self.assertEqual(encoder.passage.call_count, 66)
        self.assertEqual(encoder.passage.call_args_list[0].args, ("PostgreSQL",))
        self.assertEqual(encoder.passage.call_args_list[-1].args, ("Fact 69",))
        self.assertEqual(write.index_status(self.path), dict(total=69, indexed=69, pending=0))

    def test_competing_rebuild_does_not_replace_the_first_vector(self):
        self.approve(self.stage(claim("Use Redis")), None)

        def run_other_worker(text):
            self.assertEqual(write.rebuild_index(self.path, Fixed())["indexed"], 1)
            return [0, 1]

        encoder = Fixed()
        encoder.passage = run_other_worker
        result = write.rebuild_index(self.path, encoder)
        self.assertEqual(result, dict(indexed=0, skipped=1, pending=0, blocked=0))
        with closing(sqlite3.connect(self.path)) as db:
            load_vec(db)
            distance, = db.execute("""
                SELECT vec_distance_cosine(embedding, '[1,0]') FROM memories_vec WHERE rowid=5
            """).fetchone()
            self.assertAlmostEqual(distance, 0.0)

    def test_wrong_dimension_preserves_existing_vectors(self):
        self.approve(self.stage(claim("Use Redis")), None)
        encoder = Fixed()
        encoder.dimensions = 3
        encoder.passage = Mock(return_value=[1, 0, 0])
        with self.assertRaises(ValueError):
            write.rebuild_index(self.path, encoder)
        encoder.passage.assert_not_called()
        self.assertEqual(write.index_status(self.path), dict(total=5, indexed=4, pending=1))
        self.assertEqual(write.rebuild_index(self.path, Fixed())["indexed"], 1)

    def test_retry_does_not_repeat_successful_inference(self):
        self.approve(self.stage(claim("First"), claim("Second")), None)
        encoder = Fixed()
        encoder.passage = Mock(side_effect=[[1, 0], RuntimeError("local inference failed"), [0, 1]])
        with self.assertRaises(ValueError):
            write.rebuild_index(self.path, encoder)
        self.assertEqual(write.index_status(self.path), dict(total=6, indexed=5, pending=1))
        self.assertEqual(self.service.search_current("Second")["items"][0]["id"], 6)
        result = write.rebuild_index(self.path, encoder)
        self.assertEqual((result["indexed"], result["pending"]), (1, 0))
        self.assertEqual([c.args[0] for c in encoder.passage.call_args_list], ["First", "Second", "Second"])

    def test_correction_during_inference_never_stores_an_obsolete_vector(self):
        self.assertEqual(self.approve(self.correct("SQLite3"), None)["pending"], 1)
        second = self.correct("SQLite 3")

        def concurrent_correction(text):
            self.assertEqual(text, "SQLite3")
            self.approve(second, None)
            return [1, 0]

        encoder = Fixed()
        encoder.passage = concurrent_correction
        result = write.rebuild_index(self.path, encoder)
        self.assertEqual((result["indexed"], result["skipped"], result["pending"]), (0, 1, 1))
        self.assertEqual(self.service.get_memory(2)["memory"]["content"], "SQLite 3")
        self.assertEqual(self.service.query_memory("SELECT rowid FROM memories_vec WHERE rowid=2")["rows"], [])
        encoder.passage = Mock(return_value=[0, 1])
        self.assertEqual(write.rebuild_index(self.path, encoder)["indexed"], 1)
        encoder.passage.assert_called_once_with("SQLite 3")

    def test_legacy_gaps_require_conversion_then_confirmation(self):
        data = (V010 / "sample.sql").read_text("utf8") + "\nDELETE FROM memories_vec WHERE rowid=2;"
        old = legacy_database(self.path.with_name("legacy.db"), data)
        before = digest(old)
        encoder = Fixed()
        encoder.passage = Mock(return_value=[1, 0])
        with self.assertRaises(ValueError):
            write.rebuild_index(old, encoder)
        self.assertEqual(digest(old), before)
        converted = self.path.with_name("converted.db")
        upgrade.convert(old, upgrade.plan(old), converted)
        blocked = write.rebuild_index(converted, encoder)
        self.assertEqual((blocked["pending"], blocked["blocked"]), (1, 1))
        encoder.passage.assert_not_called()
        upgrade.confirm_legacy(converted, [2])
        self.assertEqual(write.rebuild_index(converted, encoder)["pending"], 0)
        encoder.passage.assert_called_once_with("SQLite")

    def test_approval_failure_rolls_back_missing_vector_and_fts(self):
        correction = self.correct("SQLite3")
        with closing(sqlite3.connect(self.path)) as db:
            load_vec(db)
            db.execute("""CREATE TRIGGER fail_link BEFORE INSERT ON memory_episode_links
                          BEGIN SELECT RAISE(ABORT, 'late failure'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "late failure"):
                self.approve(correction, None)
        self.assertEqual(write.index_status(self.path), dict(total=4, indexed=4, pending=0))
        self.assertEqual(self.service.search_current("SQLite3")["items"], [])
        self.assertEqual(self.service.get_memory(2)["memory"]["content"], "SQLite")
        self.assertEqual(write.review(self.path)["pending"], [correction["id"]])

    def test_cli_approve_and_status_without_model(self):
        draft = self.stage(claim("Use Redis"))
        approved = self.cli("approve", str(draft["id"]), "--digest", draft["digest"])
        self.assertEqual(approved["pending"], 1)
        self.assertEqual(self.cli("index-status"), dict(total=5, indexed=4, pending=1))

    @unittest.skipUnless(os.getenv("KNOWLEDGEQL_E5_DIR"), "Set KNOWLEDGEQL_E5_DIR for E5 backfill")
    def test_cli_rebuild_with_local_e5(self):
        path = self.path.with_name("local.db")
        write.create_database(path, "Storage")
        source = b"Use Redis"
        token = write.preview(path, source, 1, None, 8080)["confirm"]
        write.stage(path, source, 1, None, 8080, token, items=[claim("Use Redis").model_dump()])
        write.approve(path, 1, write.review(path, 1)["digest"], None)
        result = self.cli("rebuild-index", path=path, model=os.environ["KNOWLEDGEQL_E5_DIR"])
        self.assertEqual((result["indexed"], result["pending"]), (1, 0))
        self.assertEqual(write.index_status(path), dict(total=1, indexed=1, pending=0))
