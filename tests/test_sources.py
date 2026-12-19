from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from knowledgeql import initialize, load_vec, sources, write
from knowledgeql.redact import Rules, Table
from knowledgeql.service import KnowledgeQL
from test_upgrade import legacy_database, V010
from test_write import claim, Fixed

META = dict(title="介面週會", date="2026-04-08", author="設計組", location="第 2 頁",
            url="https://demo.atlassian.net/browse/UX-29?focusedCommentId=42")
TEXT = "We chose Go. We might try Rust. Not for the web.".encode()


class SourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sources.db"
        self.service = KnowledgeQL(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            initialize(db, 2)
            db.execute("INSERT INTO themes VALUES (1, 'Interface')")

    def stage(self, metadata=META):
        args = self.path, TEXT, 1, "qwen", 8080
        shown = write.preview(*args, metadata=metadata)
        with patch("knowledgeql.write.extract", return_value=[
                claim("We chose Go."), claim("We might try Rust.", kind="PROPOSAL")]) as extract:
            result = write.stage(*args, shown["confirm"], metadata=metadata)
            self.assertNotIn(metadata["url"], str(extract.call_args))
            self.assertNotIn(metadata["title"], str(extract.call_args))
        return write.review(self.path, result["review_id"])

    def test_both_directions_and_multiple_citations(self):
        for i in (1, 2):
            draft = self.stage(META | {"title": "週會 " + str(i)})
            self.assertEqual(draft["metadata"]["key"], "UX-29")
            self.assertEqual(len(self.service.list_sources()["sources"]), i - 1)
            write.approve(self.path, draft["id"], draft["digest"], Fixed())
            result = self.service.get_source(i)
            self.assertEqual([m["type"] for m in result["items"]], ["DECISION", "PROPOSAL"])
            self.assertEqual(result["source"]["sha256"], hashlib.sha256(TEXT).hexdigest())
            self.assertNotIn("Not for the web", str(result))
        ex = self.service.get_excerpt(1)["excerpts"]
        self.assertEqual([x["metadata"]["title"] for x in ex], ["週會 1", "週會 2"])
        self.assertEqual(ex[0]["metadata"]["url"], META["url"])
        self.assertEqual(self.service.get_evidence(1)["sources"][1]["metadata"], ex[1]["metadata"])
        self.assertFalse(self.service.get_source(99)["found"])

    def test_metadata_invalidates_confirmation_and_clears_on_rejection(self):
        args = self.path, TEXT, 1, "qwen", 8080
        shown = write.preview(*args, metadata=META)
        with patch("knowledgeql.write.extract") as extract, self.assertRaises(ValueError):
            write.stage(*args, shown["confirm"], metadata=META | {"author": "Another"})
        extract.assert_not_called()
        draft = self.stage()
        write.reject(self.path, draft["id"])
        self.assertNotIn("metadata", write.review(self.path, draft["id"]))
        self.assertEqual(self.service.list_sources(), {"sources": []})

    def test_failed_approval_rolls_back_metadata(self):
        draft = self.stage()
        with patch("knowledgeql.write._cleared", side_effect=ValueError), self.assertRaises(ValueError):
            write.approve(self.path, draft["id"], draft["digest"], Fixed())
        self.assertEqual(self.service.list_sources()["sources"], [])
        self.assertEqual(write.review(self.path)["pending"], [1])

    def test_legacy_and_earlier_format_two(self):
        old = legacy_database(self.path.with_name("old.db"), (V010 / "sample.sql").read_text("utf8"))
        with closing(sqlite3.connect(self.path)) as db, db:
            load_vec(db)
            db.executescript((Path(write.__file__).with_name("sample.sql")).read_text("utf8"))
        for path in (old, self.path):
            kb = KnowledgeQL(path)
            results = kb.list_sources()
            self.assertEqual(len(results["sources"]), 2)
            self.assertNotIn("Run offline.", str(results))
            self.assertEqual(kb.get_source(2)["source"]["metadata"], {})
            self.assertNotIn("Switch to SQLite.", str(kb.get_source(2)))
            self.assertEqual(kb.get_source(1)["items"][0]["state"], "superseded")

    def test_permalinks(self):
        for url, kind, key in (
            ("https://work.slack.com/archives/C1234/p135854651500008?thread_ts=12345.123456&cid=C1234",
             "slack", "C1234 · p135854651500008"),
            (META["url"], "jira", "UX-29"),
            ("https://demo.atlassian.net/jira/software/projects/ABC/boards/1?selectedIssue=ABC-23",
             "jira", "ABC-23"),
            ("https://demo.atlassian.net/wiki/spaces/UX/pages/1234/Notes#decision",
             "confluence", "UX · 1234"),
            ("https://docs.example.org/pages/viewpage.action?pageId=27", "confluence", "27"),
        ):
            self.assertEqual(sources.link_info(url, Rules()), (kind, key))
        result = sources.prepare({"url": META["url"] + "&atlOrigin=tracking"}, Table(Rules()))
        self.assertEqual(result["url"], META["url"])

    def test_private_data_and_unsafe_links(self):
        rules = Rules(masks=("sensitive",), domains=("company.example",))
        shown = sources.prepare(dict(author="sensitive", title="10.0.0.1"), Table(rules))
        self.assertEqual(shown, {"author": "[MASK-1]", "title": "[IP-1]", "kind": "other"})
        for url in ("javascript:alert(1)", "file:///C:/private", "http://example.org",
                    "https://user:pass@example.org", "https://127.0.0.1:8080", "https://private.lan",
                    "https://example.org/#token=secret", "https://example.org/?access_token=123",
                    "https://example.org/%73ensitive", "https://internal.company.example"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                sources.prepare({"url": url}, Table(rules))
        for invalid in ({"date": "2026-02-30"}, {"kind": "random"}, {"path": "x"}, {"title": 1}):
            with self.assertRaises(ValueError):
                sources.prepare(invalid, Table(rules))
        self.assertNotIn("url", sources.read(json.dumps({"url": "javascript:alert(1)"})))
