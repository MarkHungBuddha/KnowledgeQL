from base64 import b64encode
from contextlib import closing
import hashlib
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from knowledgeql import load_vec, write
from knowledgeql.browse import open_browser_server
from knowledgeql.redact import Rules
from knowledgeql.service import KnowledgeQL
from knowledgeql.web_import import Imports
from test_import_preview import PLANTED, RULES, SOURCE, leaked
from test_upgrade import V010, legacy_database
from test_write import claim


def encoded(data):
    return b64encode(data).decode()


class WebImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "team.db"
        write.create_database(self.path, "Storage")
        with closing(sqlite3.connect(self.path)) as db, db:
            load_vec(db)
            db.execute("INSERT INTO memories VALUES (1, ?, 'FACT','ACTIVE', NULL,0,NULL,1)",
                       (PLANTED["candidate"],))
        self.raw = b"\xef\xbb\xbf" + (SOURCE + "\r\nWe chose Go.").encode()
        self.body = dict(group=1, data=encoded(self.raw), masks=PLANTED["mask"])

    def start(self, *, enabled=True, review=False, model=None, byok=False):
        self.requests = []
        self.enterContext(patch("knowledgeql.write.extract", side_effect=AssertionError("local import")))
        rules = Rules(codes=RULES.codes, domains=("company.example",))
        imports = Imports(rules, byok=byok) if enabled else None
        server = self.enterContext(open_browser_server(self.path, model, 0, imports=imports, review=review))
        worker = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(server.shutdown)
        self.port = server.port
        self.headers = {"Origin": f"http://127.0.0.1:{server.port}", "X-KnowledgeQL": "import",
                        "Content-Type": "application/json",
                        "Cookie": f"kql_session_{server.port}={server.token}"}

    def post(self, action, payload, status=200, **headers):
        scope = "review" if action in ("list", "detail", "revise", "reject", "decide") else "import"
        if scope == "review":
            headers.setdefault("X-KnowledgeQL", "review")
        if action == "decide":
            action = "approve"
        body = json.dumps(payload).encode()
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)) as conn:
            conn.request("POST", f"/api/{scope}/" + action, body, self.headers | headers)
            response = conn.getresponse()
            raw = response.read().decode()
            self.assertEqual(response.status, status, raw)
            self.assertFalse(leaked(raw))
            return json.loads(raw)

    def start_hosted(self, output="We chose Go."):
        self.start(byok=True, review=True)
        self.body["provider"] = "openai"
        self.enterContext(patch("knowledgeql.credentials.get_key", return_value="dummy"))

        def generate(provider, model, key, messages, schema):
            self.requests.append(json.loads(messages[-1]["content"]))
            note = dict(start=4, end=4, type="DECISION", content=output, action="ADD", target_id=0)
            return json.dumps({"claims": [note]})

        self.enterContext(patch("knowledgeql.providers.generate", side_effect=generate))

    def test_minutes_require_explicit_external_consent(self):
        self.start_hosted()
        data = "# 營運週會\n## 進度\n" + "".join(f"- 第 {i} 批已送達。\n" for i in range(6))
        body = dict(self.body, data=encoded(data.encode()))
        preview = self.post("preview", body)
        self.assertNotIn("meeting", preview)
        self.assertEqual(preview["destination"]["provider"], "openai")
        self.post("confirm", dict(body, confirm=preview["confirm"]), 400)
        self.assertEqual(self.post("list", {}), {"pending": []})
        self.assertEqual(self.requests, [])

    def test_minutes_without_provider_are_manual_only(self):
        self.start(review=True)
        data = "# 每週會議紀錄\n## 進度\n" + "".join(f"- 第 {i} 批已送達。\n" for i in range(33))
        body = dict(self.body, data=encoded(data.encode()))
        preview = self.post("preview", body)
        self.assertIsNone(preview["destination"])
        self.assertNotIn("meeting", preview)
        self.post("confirm", dict(body, confirm=preview["confirm"]), 400)
        self.assertEqual(self.post("list", {}), {"pending": []})

    def test_model_quote_mismatch_reports_position_and_allows_manual_recovery(self):
        self.start_hosted()
        shown = self.post("preview", self.body)
        first = claim("We chose Go.", quote="We chose Go.")
        second = claim("Consider Rust", quote="This sentence is absent.")
        with patch("knowledgeql.cloud.extract", return_value=[first, second]):
            error = self.post("confirm", dict(self.body, confirm=shown["confirm"], allow_external=True), 422)
        self.assertEqual(error, dict(error="Quote mismatch", item=1, reason="quote"))
        self.assertEqual(self.post("list", {}), {"pending": []})
        manual = dict(self.body, manual=True)
        del manual["provider"]
        preview = self.post("preview", manual)
        result = self.post("confirm", dict(manual, confirm=preview["confirm"], changes=[first.model_dump()]))
        self.assertEqual([row["id"] for row in self.post("list", {})["pending"]], [result["review_id"]])
        self.assertEqual(self.requests, [])

    def test_manual_validation_retry_and_replay(self):
        self.start(review=True)
        shown = self.post("preview", self.body)
        self.assertIsNone(shown["destination"])
        item = claim("We chose Go.", quote="We chose Go.").model_dump()
        body = dict(self.body, confirm=shown["confirm"], changes=[item])
        for change, reason in ((dict(quote="missing"), "quote"),
                               (dict(content=PLANTED["mask"]), "sensitive"),
                               (dict(action="SUPERSEDE", target_id=1), "target")):
            error = self.post("confirm", body | {"changes": [item | change]}, 422)
            self.assertEqual(error, dict(error="Invalid change", item=0, reason=reason))
        self.assertEqual(self.post("list", {}), {"pending": []})
        result = self.post("confirm", body)
        self.post("confirm", body, 409)
        draft = write.review(self.path, result["review_id"])
        self.assertIsNone(draft["model"])
        self.assertEqual(draft["candidates"], shown["candidates"])
        self.assertFalse(leaked(json.dumps(draft)))
        self.assertEqual(self.requests, [])

    def test_manual_choice_is_bound_to_preview(self):
        manual = self.body | {"manual": True}
        self.start_hosted()
        shown = self.post("preview", manual)
        self.assertIsNone(shown["destination"])
        self.post("confirm", self.body | {"confirm": shown["confirm"]}, 400)
        item = claim("We chose Go.", quote="We chose Go.").model_dump()
        model = self.post("preview", self.body)
        self.post("confirm", dict(manual, confirm=model["confirm"], changes=[item]), 400)
        self.assertEqual(write.review(self.path)["pending"], [])
        shown = self.post("preview", manual)
        self.post("confirm", dict(manual, confirm=shown["confirm"], changes=[item]))
        self.assertEqual(self.requests, [])

    def test_preview_cancel_and_replay(self):
        self.start()
        before = self.path.read_bytes()
        shown = self.post("preview", self.body)
        self.assertEqual(shown["masked"], {"KEY": 1, "IP": 2, "URL": 1, "CODE": 1, "MASK": 1})
        self.assertEqual(shown["candidates"][0]["content"], "[IP-2]")
        self.assertEqual(shown["retention"], "excerpts")
        self.assertEqual(shown["source_file"], {"name": "web-import.txt",
                                                "sha256": hashlib.sha256(self.raw).hexdigest()})
        confirmation = {"confirm": shown["confirm"]}
        self.post("cancel", confirmation)
        self.post("confirm", self.body | confirmation, 409)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.path.read_bytes(), before)

    def test_confirm_creates_only_one_masked_pending_draft(self):
        self.start_hosted()
        shown = self.post("preview", self.body)
        payload = self.body | {"confirm": shown["confirm"], "allow_external": True}
        result = self.post("confirm", payload)
        self.post("confirm", payload, 409)
        self.assertEqual(result["state"], "PENDING")
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request["source"], [[i, t] for i, t in enumerate(shown["source"].splitlines(), 1)])
        self.assertEqual(request["current"][0]["content"], "[IP-2]")
        draft = write.review(self.path, result["review_id"])
        self.assertFalse(leaked(str(draft)))
        self.assertEqual(draft["source"], shown["source"])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM memories").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM raw_logs").fetchone()[0], 0)
        self.assertNotIn(PLANTED["key"].encode(), self.path.read_bytes())

    def test_changed_input_expired_receipt_and_changed_group(self):
        self.start_hosted()
        for override, code in (({"masks": "extra"}, 409), ({"data": encoded(b"other")}, 400)):
            token = self.post("preview", self.body)["confirm"]
            self.post("confirm", self.body | override | {"confirm": token, "allow_external": True}, code)
        token = self.post("preview", self.body)["confirm"]
        with patch("knowledgeql.web_import.time.monotonic", return_value=1e15):
            self.post("confirm", self.body | {"confirm": token, "allow_external": True}, 409)
        token = self.post("preview", self.body)["confirm"]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE themes SET name='Other'")
        self.post("confirm", self.body | {"confirm": token, "allow_external": True}, 400)
        self.assertEqual(self.requests, [])

    def test_authentication_and_fixed_request_shape(self):
        self.start()
        for name, value in (("Origin", "https://other.example"), ("Origin", "null"),
                            ("Host", "evil.example"), ("Cookie", ""), ("X-KnowledgeQL", ""),
                            ("Sec-Fetch-Site", "cross-site")):
            self.post("preview", self.body, 403, **{name: value})
        self.post("preview", self.body, 415, **{"Content-Type": "text/plain"})
        self.post("preview", self.body, 413, **{"Content-Length": "200000"})
        for key in ("path", "sql", "db", "codes", "domains", "model", "port", "url", "filename"):
            self.post("preview", self.body | {key: "x"}, 400)
        for raw in (b"", b"\xff", b"a\x00b", b"a" * 65537):
            self.post("preview", self.body | {"data": encoded(raw)}, 400)
        self.post("approve", self.body, 405)
        self.post("preview?path=x", self.body, 405)
        self.assertEqual(self.requests, [])

    def test_source_preview_is_bound_to_confirmation_and_excluded_from_chat(self):
        self.start_hosted()
        metadata = {"title": PLANTED["mask"], "url": "https://team.atlassian.net/browse/KQL-2"}
        body = self.body | {"metadata": metadata}
        shown = self.post("preview", body)
        self.assertEqual(shown["metadata"]["title"], "[MASK-1]")
        self.assertEqual(shown["metadata"]["key"], "KQL-2")
        self.post("confirm", body | {"metadata": {}, "confirm": shown["confirm"], "allow_external": True}, 400)
        self.post("preview", body | {"metadata": {"url": "file:///private"}}, 422)
        self.assertEqual(self.requests, [])
        result = self.post("confirm", body | {"confirm": self.post("preview", body)["confirm"], "allow_external": True})
        self.assertNotIn("KQL-2", str(self.requests))
        draft = write.review(self.path, result["review_id"])
        self.assertEqual(draft["metadata"], shown["metadata"])

    def test_model_leak_never_reaches_response_or_storage(self):
        self.start_hosted(output=PLANTED["mask"])
        before = self.path.read_bytes()
        token = self.post("preview", self.body)["confirm"]
        self.post("confirm", self.body | {"confirm": token, "allow_external": True}, 400)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.path.read_bytes(), before)

    def test_read_only_default_and_unsupported_sources(self):
        self.start(enabled=False)
        self.post("preview", self.body, 405)
        old = legacy_database(self.path.with_name("old.db"), (V010 / "sample.sql").read_text("utf8"))
        for path in (None, old):
            with self.assertRaisesRegex(ValueError, "read-only"):
                with open_browser_server(path, None, 0, imports=Imports(Rules())):
                    self.fail("Unexpected writable server")

    def stage_web(self):
        token = self.post("preview", self.body)["confirm"]
        payload = dict(self.body, confirm=token, changes=[claim("We chose Go.").model_dump()])
        return {"id": self.post("confirm", payload)["review_id"]}

    def test_review_needs_explicit_opt_in(self):
        self.start()
        self.post("list", {}, 405)
        key = self.stage_web()
        self.post("detail", key, 405)
        self.post("revise", key | {"digest": "0" * 64, "changes": []}, 405)
        for path in (None, legacy_database(self.path.with_name("old.db"),
                                            (V010 / "sample.sql").read_text("utf8"))):
            with self.assertRaisesRegex(ValueError, "read-only"):
                with open_browser_server(path, None, 0, review=True):
                    self.fail("Unexpected review access")

    def test_pending_review_projection_and_reject(self):
        self.start(review=True)
        key = self.stage_web()
        self.post("list", {}, 403, Origin="null")
        self.post("list", {}, 403, Cookie="")
        self.post("detail", key, 403, **{"X-KnowledgeQL": "import"})
        self.post("detail", key | {"path": "x"}, 400)
        self.post("detail", {"id": True}, 400)
        self.post("list", key, 400)
        listing = self.post("list", {})["pending"]
        self.assertEqual([r["id"] for r in listing], [key["id"]])
        self.assertNotIn("source", listing[0])
        detail = self.post("detail", key)
        self.assertIn("We chose Go.", detail["source"])
        self.assertNotIn("source_file", detail)
        payload = key | {"digest": detail["digest"]}
        for action in ("decide", "reject"):
            self.post(action, key, 400)
            self.post(action, key | {"digest": "0"*64}, 400)
        self.post("reject", payload)
        self.post("reject", payload, 400)
        self.post("detail", key, 400)
        self.assertNotIn("source", write.review(self.path, key["id"]))
        self.assertEqual(self.post("list", {})["pending"], [])

    def test_revise_rechecks_masks_and_replaces_digest(self):
        self.start(review=True)
        key = self.stage_web()
        detail = self.post("detail", key)
        self.assertEqual(detail["revisions"], 0)
        self.assertEqual([(m["id"], m["content"]) for m in detail["candidates"]], [(1, "[IP-2]")])
        edited = [dict(quote="We chose Go.", type="PROPOSAL", content="Consider Go", action="ADD",
                       target_id=0)]
        body = key | {"digest": detail["digest"], "changes": edited}
        self.post("revise", body, 403, **{"X-KnowledgeQL": "import"})
        self.post("revise", body | {"path": "x"}, 400)
        self.post("revise", key | {"digest": detail["digest"]}, 400)
        self.post("revise", body | {"digest": "0" * 64}, 400)
        failures = {
            "quote": edited + [dict(edited[0], quote="We chose Rust.", content="Rust")],
            "sensitive": [dict(edited[0], content="Go on " + PLANTED["ip"])],
            "target": [dict(edited[0], type="DECISION", action="SUPERSEDE", target_id=1)],
            "shape": [dict(edited[0], before=None)],
        }
        for reason, changes in failures.items():
            with self.subTest(reason):
                result = self.post("revise", body | {"changes": changes}, 422)
                self.assertEqual(result, {"error": "Invalid change", "item": len(changes) - 1,
                                          "reason": reason})
        # The server's own rule files apply to text typed in the browser.
        code = self.post("revise", body | {"changes": [dict(edited[0], content=PLANTED["code"])]}, 422)
        self.assertEqual(code["reason"], "sensitive")
        self.assertEqual(self.post("revise", body | {"changes": []}, 422)["reason"], "empty")
        replaced = self.post("revise", body | {"changes": [
            dict(edited[0], type="FACT", content="Go", action="SUPERSEDE", target_id=1)]})
        self.assertEqual(replaced["changes"][0]["before"]["content"], "[IP-2]")
        self.post("revise", body, 400)  # The digest before the edit no longer works.
        revised = self.post("revise", body | {"digest": replaced["digest"]})
        self.assertEqual(revised["revisions"], 2)
        shown = self.post("detail", key)
        self.assertEqual((shown["digest"], shown["changes"][0]["type"]), (revised["digest"], "PROPOSAL"))
        self.post("reject", key | {"digest": detail["digest"]}, 400)
        self.post("reject", key | {"digest": revised["digest"]})
        self.assertNotIn("Consider Go", json.dumps(write.review(self.path, key["id"])))

    def test_correct_and_accept_from_review(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            load_vec(db)
            db.execute("INSERT INTO memories VALUES (2,'Consider Go','PROPOSAL','ACTIVE',NULL,0,NULL,1)")
        with patch("knowledgeql.browse.LocalE5") as model:
            model.dimensions = model.return_value.dimensions = 384
            model.return_value.passage.return_value = [1] * 384
            self.start(review=True, model=Path("e5"))
        key, other = self.stage_web(), self.stage_web()
        stale = other | {"digest": self.post("detail", other)["digest"]}
        body = key | {"digest": self.post("detail", key)["digest"]}
        edit = dict(type="FACT", content="Go", action="CORRECT", target_id=1, quote="We chose Go.")
        for extra, reason in (({}, "reason"), ({"reason": PLANTED["code"]}, "sensitive")):
            error = self.post("revise", dict(body, changes=[edit | extra]), 422)
            self.assertEqual(error["reason"], reason)
        accepted = dict(type="DECISION", content="Use Go", action="ACCEPT",
                        target_id=2, quote="We chose Go.")
        result = self.post("revise", dict(body, changes=[dict(edit, reason="Typo"), accepted]))
        self.assertEqual(result["changes"][0]["before"]["content"], "[IP-2]")
        self.post("decide", body, 400)
        approved = self.post("decide", dict(key, digest=result["digest"]))
        self.assertEqual(approved["memory_ids"], [1, 3])
        delta = self.post("decide", stale, 409)["delta"]
        self.assertEqual(delta, dict(added=[3], ended=[2], corrected=[1]))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT old_content,reason FROM memory_events WHERE memory_id=1")
                             .fetchone(), ("[IP-2]", "Typo"))

    def test_web_approval_without_encoder_is_searchable(self):
        self.start(review=True)
        key = self.stage_web()
        decision = key | {"digest": self.post("detail", key)["digest"]}
        result = self.post("decide", decision)
        self.assertEqual((result["state"], result["pending"]), ("APPROVED", 1))
        self.assertEqual(self.post("list", {})["pending"], [])
        self.post("decide", decision, 400)
        service = KnowledgeQL(self.path)
        self.assertEqual([m["id"] for m in service.search_current("chose")["items"]],
                         result["memory_ids"])
        # The initial fixture also has no vector. Approval reports this batch only.
        self.assertEqual(service.overview()["index"], dict(total=2, indexed=0, pending=2))

    def test_review_approve_first_vector_and_stale_draft(self):
        with patch("knowledgeql.browse.LocalE5") as model:
            model.dimensions = model.return_value.dimensions = 384
            model.return_value.passage.return_value = [1] * 384
            self.start(review=True, model=Path("e5"))
        keys = [self.stage_web(), self.stage_web()]
        first, second = [key | {"digest": self.post("detail", key)["digest"]} for key in keys]
        result = self.post("decide", first)
        self.assertEqual(result["state"], "APPROVED")
        self.post("decide", first, 400)
        self.post("detail", keys[0], 400)
        self.post("decide", second, 409)
        self.post("reject", second)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT content FROM raw_logs").fetchall(), [(None,)])

    def test_added_period_only_repaired_on_unique_complete_line(self):
        line = "年底前完成資料遷移到mongodb"
        for stop in (".", "。"):
            change, = write.changes(line + "\n", [], [claim(line + stop)])
            self.assertEqual(change["quote"], line)
        for source in ("不要" + line, line + "\n" + line, line.upper(), line + " 嗎"):
            with self.assertRaises(write.QuoteMismatch):
                write.changes(source, [], [claim(line + ".")])
