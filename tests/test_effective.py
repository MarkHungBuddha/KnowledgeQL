from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import sqlite3
import time
import unittest

from knowledgeql import browse, load_vec, write
import test_write
from test_write import Fixed

TAIPEI = timezone(timedelta(hours=8))


def at(day, zone=TAIPEI):
    return int(datetime.fromisoformat(day).replace(tzinfo=zone).timestamp())


def item(content, quote, kind="DECISION", action="ADD", target=0, **extra):
    return dict(quote=quote, type=kind, content=content, action=action, target_id=target) | extra


class EffectiveDateTests(unittest.TestCase):
    """Backdated decisions keep their approval time apart from when they took effect."""

    setUp = test_write.WriteTests.setUp
    cli = test_write.WriteTests.cli

    def manual(self, *items):
        data = "\n".join(i["quote"] for i in items).encode()
        digest = write.preview(self.path, data, 7, None, 8080)["confirm"]
        staged = write.stage(self.path, data, 7, None, 8080, digest, items=list(items))
        return write.review(self.path, staged["review_id"])

    def approve(self, draft, **options):
        return write.approve(self.path, draft["id"], draft["digest"], Fixed(), **options)

    def valid_at(self, day):
        rows = self.service.query_memory(
            f"SELECT m.id FROM memories m WHERE m.group_id = 7 AND VALID_AT(m.valid_from, m.valid_to, '{day}') "
            "ORDER BY m.id")["rows"]
        return [r[0] for r in rows]

    def rows(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            load_vec(db)
            return db.execute(sql).fetchall()

    def test_december_backfill_of_a_may_decision(self):
        before = int(time.time())
        draft = self.manual(item("改用 Redis 快取", "5 月 4 日起改用 Redis 快取。",
                                 effective="2026-05-04", timezone="+08:00"))
        change = draft["changes"][0]
        self.assertEqual((change["valid_from"], change["affects"]), (at("2026-05-04"), []))
        key = self.approve(draft)["memory_ids"][0]
        self.assertIn(key, self.valid_at("2026-05-05"))
        self.assertNotIn(key, self.valid_at("2026-05-03"))
        memory = self.service.get_memory(key)["memory"]
        self.assertEqual((memory["valid_from"], memory["effective_basis"], memory["effective_date"],
                          memory["effective_timezone"]),
                         (at("2026-05-04"), "stated", "2026-05-04", "+08:00"))
        self.assertGreaterEqual(memory["approved_at"], before)
        recent = self.service.recent_changes()["changes"][0]
        self.assertEqual((recent["memory"]["id"], recent["at"], recent["effective_at"]),
                         (key, memory["approved_at"], at("2026-05-04")))
        decided = write.review(self.path, draft["id"])["decided_at"]
        self.assertEqual(decided, memory["approved_at"])

    def test_basis_for_default_unknown_and_older_memories(self):
        draft = self.manual(item("每天備份", "每天備份。"),
                            item("保留 30 天", "保留 30 天。", "RULE", effective="unknown"))
        first, second = self.approve(draft)["memory_ids"]
        get = self.service.get_memory
        self.assertEqual(get(first)["memory"]["effective_basis"], "approved")
        self.assertEqual(get(first)["memory"]["valid_from"], get(first)["memory"]["approved_at"])
        self.assertEqual((get(second)["memory"]["effective_basis"],
                          get(second)["memory"]["effective_date"]), ("unknown", None))
        self.assertEqual((get(2)["memory"]["effective_basis"], get(2)["memory"]["approved_at"]),
                         ("legacy", None))

    def test_invalid_dates_name_the_change(self):
        tomorrow = (datetime.now(TAIPEI) + timedelta(days=2)).date().isoformat()
        cases = [
            dict(effective="2026-5-4", timezone="+08:00"),
            dict(effective="2026-02-30", timezone="+08:00"),
            dict(effective="2026-05-04"),
            dict(effective="2026-05-04", timezone="+8"),
            dict(effective="2026-05-04", timezone="Asia/Taipei"),
            dict(effective=tomorrow, timezone="+08:00"),
            dict(timezone="+08:00"),
            dict(effective="soon"),
        ]
        for extra in cases:
            with self.subTest(extra=extra), self.assertRaises(write.InvalidChange) as caught:
                self.manual(item("A", "A."), item("B", "B.", **extra))
            self.assertEqual((caught.exception.index, caught.exception.reason), (1, "date"))
        correction = item("SQLite", "SQLite 改正。", action="CORRECT", target=2,
                          reason="補記", effective="unknown")
        with self.assertRaises(write.InvalidChange) as caught:
            self.manual(correction)
        self.assertEqual(caught.exception.reason, "date")

    def test_backdated_replacement_needs_confirmation_of_the_shortened_version(self):
        early = item("改用 Postgres", "改用 Postgres。", action="SUPERSEDE", target=2,
                     effective="2026-05-04", timezone="+08:00")
        with self.assertRaises(write.InvalidChange) as caught:
            self.manual(early)
        self.assertEqual(caught.exception.reason, "overlap")
        draft = self.manual(early | dict(effective="2026-09-01"))
        self.assertEqual(draft["changes"][0]["affects"],
                         [dict(id=2, field="valid_to", before=None, after=at("2026-09-01"))])
        with self.assertRaises(write.OverlapUnconfirmed) as caught:
            self.approve(draft)
        self.assertEqual(caught.exception.affected, [2])
        self.assertEqual(self.valid_at("2026-10-01"), [2, 3])  # nothing written
        key = self.approve(draft, overlap=True)["memory_ids"][0]
        self.assertEqual(self.valid_at("2026-08-31"), [2, 3])
        self.assertEqual(self.valid_at("2026-09-02"), [3, key])
        self.assertEqual(self.rows("SELECT valid_to FROM memories WHERE id=2"), [(at("2026-09-01"),)])
        history = self.service.get_history(key)
        self.assertEqual([v["id"] for v in history["versions"]], [1, 2, key])

    def test_accepting_a_proposal_from_a_past_date(self):
        draft = self.manual(item("採用 DuckDB", "7 月會議通過 DuckDB。", action="ACCEPT", target=3,
                                 effective="2026-07-01", timezone="+00:00"))
        key = self.approve(draft, overlap=True)["memory_ids"][0]
        utc = timezone.utc
        self.assertEqual(self.rows(f"SELECT id, status, valid_to FROM memories WHERE id IN (3, {key})"),
                         [(3, "ARCHIVED", at("2026-07-01", utc)), (key, "ACTIVE", None)])
        self.assertEqual(self.valid_at("2026-06-15"), [2, 3])
        self.assertEqual(self.valid_at("2026-07-02"), [2, key])

    def test_correcting_only_the_start_moves_the_previous_end_and_keeps_the_vector(self):
        redate = item("SQLite", "實際上 3 月 1 日就改用 SQLite。", action="CORRECT", target=2,
                      reason="補登實際生效日", effective="2026-03-01", timezone="+08:00")
        draft = self.manual(redate)
        june = at("2026-06-01", timezone.utc)
        self.assertEqual(draft["changes"][0]["affects"], [
            dict(id=2, field="valid_from", before=june, after=at("2026-03-01")),
            dict(id=1, field="valid_to", before=june, after=at("2026-03-01"))])
        self.assertEqual(draft["changes"][0]["diff"], [])
        with self.assertRaises(write.OverlapUnconfirmed) as caught:
            self.approve(draft)
        self.assertEqual(caught.exception.affected, [1, 2])
        self.approve(draft, overlap=True)
        self.assertEqual(self.valid_at("2026-02-01"), [1])
        self.assertEqual(self.valid_at("2026-04-01"), [2])
        self.assertEqual(self.rows("SELECT rowid FROM memories_vec WHERE rowid=2"), [(2,)])
        memory = self.service.get_memory(2)["memory"]
        self.assertEqual((memory["content"], memory["effective_basis"], memory["approved_at"]),
                         ("SQLite", "stated", None))
        event = memory["events"][-1]
        self.assertEqual((event["kind"], event["old_from"], event["new_from"], event["reason"]),
                         ("corrected", june, at("2026-03-01"), "補登實際生效日"))
        recent = self.service.recent_changes()["changes"][0]
        self.assertEqual((recent["kind"], recent["old_from"], recent["new_from"]),
                         ("corrected", june, at("2026-03-01")))

    def test_failed_redate_restores_intervals_times_and_event_history(self):
        change = item("SQLite", "3 月 1 日起採用 SQLite。", action="CORRECT", target=2,
                      reason="補登生效日", effective="2026-03-01", timezone="+08:00")
        self.approve(self.manual(change), overlap=True)
        draft = self.manual(change | dict(quote="查對紀錄後，確認是 4 月 1 日。", effective="2026-04-01"))

        def snapshot():
            return (self.rows("SELECT id, valid_from, valid_to FROM memories WHERE id IN (1,2) ORDER BY id"),
                    self.rows("SELECT * FROM memory_times WHERE memory_id=2"),
                    self.rows("SELECT old_from, new_from FROM memory_events WHERE memory_id=2 ORDER BY rowid"))

        before = snapshot()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TRIGGER fail_approval BEFORE UPDATE OF state ON memory_reviews
                          WHEN NEW.state='APPROVED'
                          BEGIN SELECT RAISE(ABORT, 'late failure'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "late failure"):
            self.approve(draft, overlap=True)
        self.assertEqual(snapshot(), before)
        self.assertEqual(write.review(self.path)["pending"], [draft["id"]])

    def test_correction_cannot_start_before_the_version_it_followed(self):
        with self.assertRaises(write.InvalidChange) as caught:
            self.manual(item("SQLite", "SQLite 早在 2025 年就採用。", action="CORRECT", target=2,
                             reason="補登", effective="2025-12-01", timezone="+08:00"))
        self.assertEqual(caught.exception.reason, "overlap")

    def test_a_stale_redate_stops_other_drafts(self):
        first = self.manual(item("SQLite", "SQLite 自 3 月起。", action="CORRECT", target=2,
                                 reason="補登", effective="2026-03-01", timezone="+08:00"))
        second = self.manual(item("改用 Postgres", "改用 Postgres。", action="SUPERSEDE", target=2,
                                  effective="2026-09-01", timezone="+08:00"))
        self.approve(first, overlap=True)
        with self.assertRaises(write.StaleReview):
            self.approve(second, overlap=True)

    def test_older_event_tables_gain_the_date_columns(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(write.EVENTS.replace("    old_from INTEGER,\n    new_from INTEGER,\n", ""))
        self.assertEqual(self.service.get_memory(2)["memory"]["events"], [])
        draft = self.manual(item("SQLite 3", "SQLite 3。", action="CORRECT", target=2, reason="版本"))
        self.approve(draft)
        event = self.service.get_memory(2)["memory"]["events"][0]
        self.assertEqual((event["old_from"], event["new_from"]), (None, None))

    def test_cli_reads_dates_in_the_given_offset_and_confirms_overlap(self):
        changes = self.path.with_name("changes.json")
        changes.write_text(json.dumps([item("改用 Postgres", "改用 Postgres。", action="SUPERSEDE",
                                            target=2, effective="2026-09-01")]), encoding="utf8")
        self.file.write_text("改用 Postgres。", encoding="utf8")
        args = ("import", str(self.file), "--group", "7", "--manual")
        shown = self.cli(*args)
        staged = self.cli(*args, "--confirm", shown["confirm"], "--changes", str(changes),
                          "--timezone", "+00:00")
        draft = write.review(self.path, staged["review_id"])
        self.assertEqual((draft["changes"][0]["timezone"], draft["changes"][0]["valid_from"]),
                         ("+00:00", at("2026-09-01", timezone.utc)))
        approved = self.cli("approve", str(draft["id"]), "--digest", draft["digest"],
                            "--confirm-overlap")
        self.assertEqual(approved["state"], "APPROVED")

    def test_web_approval_accepts_only_a_literal_confirmation(self):
        draft = self.manual(item("改用 Postgres", "改用 Postgres。", action="SUPERSEDE", target=2,
                                 effective="2026-09-01", timezone="+08:00"))
        service = type("Service", (), {"path": self.path, "encoder": Fixed()})()
        body = {"id": draft["id"], "digest": draft["digest"]}
        for extra in ({"overlap": 1}, {"overlap": "true"}, {"overlap": False}):
            with self.assertRaises(ValueError):
                browse.review_request(service, "approve", body | extra)
        with self.assertRaises(write.OverlapUnconfirmed):
            browse.review_request(service, "approve", body)
        result = browse.review_request(service, "approve", body | {"overlap": True})
        self.assertEqual(result["state"], "APPROVED")


if __name__ == "__main__":
    unittest.main()
