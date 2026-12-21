from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from typer.testing import CliRunner

from knowledgeql import initialize, load_vec, write
from knowledgeql.cli import app
from knowledgeql.redact import Rules, Table
from knowledgeql.service import KnowledgeQL
from test_write import local_chat

ROOT = Path(__file__).resolve().parents[1]
# Planted values. None of them may leave the preview step unmasked.
PLANTED = {
    "key": "sk-live-9f8e7d6c5b4a39281706",
    "ip": "10.42.7.19",
    "url": "https://wiki.corp/payments/runbook",
    "code": "ACME-20931",
    "mask": "藍鯨專案",
    "candidate": "192.168.50.5",
}
SOURCE = (f"{PLANTED['mask']}決定：資料庫搬到 {PLANTED['ip']}。\n"
          f"金鑰 {PLANTED['key']} 只放在保管庫。\n"
          f"手冊在 {PLANTED['url']} ，客戶 {PLANTED['code']} 先試用。")
RULES = Rules(codes=(r"ACME-\d{4,}",), masks=(PLANTED["mask"],))


def leaked(text: str) -> list[str]:
    return [name for name, value in PLANTED.items() if value in text]


class Recorder:
    dimensions = 2

    def __init__(self):
        self.texts = []

    def passage(self, text):
        self.texts.append(text)
        return [1, 0]


class ImportPreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "team.db"
        with closing(sqlite3.connect(self.path)) as db:
            initialize(db, 2)
            db.executescript((ROOT / "knowledgeql/sample.sql").read_text("utf8"))
            # An existing candidate that already holds an address.
            db.execute("INSERT INTO memories VALUES (5, ?, 'FACT', 'ACTIVE', NULL, 0, NULL, 7)",
                       (f"備援主機是 {PLANTED['candidate']}",))
            db.commit()
        self.file = self.dir / "meeting.txt"
        self.file.write_text(SOURCE, encoding="utf8")

    def files(self) -> bytes:
        return b"".join(p.read_bytes() for p in self.dir.iterdir() if p.name.startswith("team.db"))

    def drafts(self) -> int:
        with closing(sqlite3.connect(self.path)) as db:
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='memory_reviews'").fetchone():
                return 0
            return db.execute("SELECT count(*) FROM memory_reviews").fetchone()[0]

    def test_preview_sends_and_saves_nothing(self):
        before = self.path.read_bytes()
        with local_chat('{"claims": []}') as (port, requests), self.assertNoLogs(level="DEBUG"):
            shown = write.preview(self.path, self.file, 7, "qwen", port, RULES)
            # Cancelling is not running the confirmed step, or running it with a stale digest.
            with self.assertRaisesRegex(ValueError, "Nothing was sent"):
                write.stage(self.path, self.file, 7, "qwen", port, "0" * 64, RULES)
            with self.assertRaisesRegex(ValueError, "Nothing was sent"):
                write.stage(self.path, self.file, 7, "qwen", port, shown["confirm"], Rules())
        self.assertEqual(requests, [])
        self.assertEqual(self.drafts(), 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual((shown["sent"], shown["saved"]), (False, False))
        self.assertEqual(shown["destination"],
                         {"url": f"http://127.0.0.1:{port}/v1/chat/completions", "model": "qwen"})
        self.assertEqual(shown["masked"], {"KEY": 1, "IP": 2, "URL": 1, "CODE": 1, "MASK": 1})
        self.assertEqual([c["id"] for c in shown["candidates"]], [2, 3, 5])
        self.assertEqual(shown["candidates"][2]["content"], "備援主機是 [IP-2]")
        self.assertEqual(shown["source"].splitlines()[0], "[MASK-1]決定：資料庫搬到 [IP-1]。")
        self.assertEqual(leaked(json.dumps(shown, ensure_ascii=False)), [])
        self.assertEqual({f["where"] for f in shown["findings"]}, {"source", "memory 5"})

    def test_confirmed_import_keeps_planted_values_out_of_every_output(self):
        shown = write.preview(self.path, self.file, 7, "qwen", 8080, RULES)
        lines = shown["source"].splitlines()
        claims = {"claims": [
            dict(quote=lines[0], type="DECISION", content="資料庫搬到 [IP-1]", action="ADD", target_id=0),
            dict(quote=lines[2], type="FACT", content="客戶 [CODE-1] 先試用", action="ADD", target_id=0),
        ]}
        with local_chat(json.dumps(claims, ensure_ascii=False)) as (port, requests), \
                self.assertNoLogs(level="DEBUG"):
            confirm = write.preview(self.path, self.file, 7, "qwen", port, RULES)["confirm"]
            staged = write.stage(self.path, self.file, 7, "qwen", port, confirm, RULES)
            draft = write.review(self.path, staged["review_id"])
            encoder = Recorder()
            result = write.approve(self.path, draft["id"], draft["digest"], encoder)
        self.assertEqual(len(requests), 1)
        sent = json.dumps(requests, ensure_ascii=False)
        self.assertEqual(leaked(sent), [])
        self.assertIn("[IP-1]", sent)
        self.assertIn("備援主機是 [IP-2]", sent)
        self.assertEqual(leaked(json.dumps(draft, ensure_ascii=False)), [])
        self.assertEqual(leaked(" ".join(encoder.texts)), [])
        self.assertEqual(len(result["memory_ids"]), 2)
        service = KnowledgeQL(self.path)
        evidence = service.get_evidence(result["memory_ids"][0])
        self.assertEqual((evidence["sources"][0]["raw_log"], evidence["sources"][0]["kept"]),
                         (None, "excerpt"))
        # Only the candidate written before this import still holds its address.
        stored = self.files().decode("utf8", "ignore")
        self.assertEqual(leaked(stored), ["candidate"])

    def test_model_output_is_checked_before_saving(self):
        shown = write.preview(self.path, self.file, 7, "qwen", 8080, RULES)
        first = shown["source"].splitlines()[0]
        for content in (f"資料庫搬到 {PLANTED['ip']}", "資料庫搬到 172.16.0.9",
                        f"資料庫搬到 {PLANTED['candidate']}"):
            reply = {"claims": [dict(quote=first, type="DECISION", content=content,
                                     action="ADD", target_id=0)]}
            with self.subTest(content=content), \
                    local_chat(json.dumps(reply, ensure_ascii=False)) as (port, _):
                confirm = write.preview(self.path, self.file, 7, "qwen", port, RULES)["confirm"]
                with self.assertRaisesRegex(ValueError, "IP address; nothing was saved") as error:
                    write.stage(self.path, self.file, 7, "qwen", port, confirm, RULES)
                self.assertEqual(leaked(str(error.exception)), [])
        self.assertEqual(self.drafts(), 0)

    def test_errors_do_not_repeat_the_source(self):
        with local_chat("not json") as (port, _):
            confirm = write.preview(self.path, self.file, 7, "qwen", port, RULES)["confirm"]
            with self.assertRaises(ValueError) as error:
                write.stage(self.path, self.file, 7, "qwen", port, confirm, RULES)
        self.assertEqual(leaked(str(error.exception)), [])
        with self.assertRaises(ValueError) as error:  # nothing listens on this port
            write.stage(self.path, self.file, 7, "qwen", 9, confirm, RULES)
        self.assertEqual(leaked(str(error.exception)), [])
        self.assertEqual(self.drafts(), 0)

    def cli(self, *args):
        env = dict(os.environ, KNOWLEDGEQL_E5_DIR="", PYTHONUTF8="1", PYTHONPATH=str(ROOT))
        return subprocess.run([sys.executable, "-m", "knowledgeql", "--db", str(self.path), *args],
                              env=env, capture_output=True, encoding="utf8", timeout=90)

    def test_cli_preview_then_confirm(self):
        codes, masks = self.dir / "codes.txt", self.dir / "masks.txt"
        codes.write_bytes("# 客戶代碼\nACME-\\d{4,}\n".encode())
        masks.write_bytes((PLANTED["mask"] + "\n").encode())
        args = ("import", str(self.file), "--group", "7", "--provider", "openai",
                "--codes", str(codes), "--masks", str(masks))
        first = self.cli(*args)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("Nothing was sent", first.stderr)
        self.assertIn("External provider: openai", first.stderr)
        shown = json.loads(first.stdout)
        self.assertEqual(shown["destination"]["provider"], "openai")
        runner = CliRunner()
        base = ("--db", str(self.path))
        confirm = ("--confirm", shown["confirm"])
        note = dict(start=1, end=1, type="DECISION", content="資料庫搬遷。", action="ADD", target_id=0)
        with patch("knowledgeql.credentials.get_key", return_value="dummy") as key, \
                patch("knowledgeql.providers.generate", return_value=json.dumps({"claims": [note]})) as send:
            without_rules = runner.invoke(app, [*base, *args[:-4], *confirm])
            self.assertIn("no longer matches", without_rules.stderr)
            key.assert_not_called()
            send.assert_not_called()
            self.assertEqual(self.drafts(), 0)
            result = runner.invoke(app, [*base, *args, *confirm])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(json.loads(result.stdout)["state"], "PENDING")
            key.assert_called_once_with("openai")
            send.assert_called_once()
        for output in (first.stdout, first.stderr, without_rules.output, result.output, str(send.call_args)):
            self.assertEqual(leaked(output), [])
        self.assertEqual(self.drafts(), 1)

    def test_no_local_model_import_option(self):
        for args in (("import", str(self.file)), ("browse", "--demo", "--manual", "--no-open")):
            result = self.cli(*args, "--llm", "qwen")
            self.assertEqual(result.returncode, 2)
        self.assertEqual(self.drafts(), 0)


class RuleTests(unittest.TestCase):
    def mask(self, text, rules=Rules()):
        return Table(rules).apply(text)

    def test_built_in_rules(self):
        cases = {
            "token: ghp_abcdefghijklmnopqrstuvwxyz0123": "token: [KEY-1]",
            "密碼：Tw-pass-2026": "密碼：[KEY-1]",
            "AWS AKIAABCDEFGHIJKLMNOP 已停用": "AWS [KEY-1] 已停用",
            "主機10.0.0.8與 fe80::1 都在內網": "主機[IP-1]與 [IP-2] 都在內網",
            "看 http://jenkins:8080/job/a 或 https://docs.internal/x": "看 [URL-1] 或 [URL-2]",
            "共用資料夾 \\\\fs01\\team\\plan.xlsx": "共用資料夾 [URL-1]",
            "主機 db1.corp 重開": "主機 [URL-1] 重開",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.mask(text), expected)

    def test_ordinary_text_is_kept(self):
        for text in ("參考 https://www.sqlite.org/fts5.html 和 example.com",
                     "版本 v0.2.0 在 12:30:45 發布，見 app.js", "備份保留 30 天", "SQLite 3.45"):
            with self.subTest(text=text):
                self.assertEqual(self.mask(text), text)

    def test_custom_rules_and_repeats(self):
        rules = Rules(codes=(r"TW-[0-9]{3}",), masks=("鯨魚",), domains=("acme.example",))
        table = Table(rules)
        masked = table.apply("TW-001 與 TW-001、TW-002 在 https://git.acme.example/r 討論鯨魚")
        self.assertEqual(masked, "[CODE-1] 與 [CODE-1]、[CODE-2] 在 [URL-1] 討論[MASK-1]")
        self.assertEqual(table.summary(), {"URL": 1, "CODE": 2, "MASK": 1})
        self.assertEqual(table.leaks(masked), [])
        self.assertEqual(table.leaks("TW-001"), ["CODE"])
        bad_rules = [((r"(",), (), "not a valid regular expression"),
                     ((r"x*",), (), "matches empty text"), ((), (" ",), "Expected up to")]
        for codes, masks, message in bad_rules:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                Rules(codes, masks)

    def test_overlapping_matches_leave_nothing(self):
        rules = Rules(masks=("wiki.corp/pay",))
        table = Table(rules)
        masked = table.apply("見 https://wiki.corp/payments")
        self.assertEqual(masked, "見 [URL-1]")
        self.assertEqual(table.leaks(masked), [])


if __name__ == "__main__":
    unittest.main()
