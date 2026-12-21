"""BYOK staging tests. Every provider call and credential lookup is intercepted."""

import json
import unittest
from unittest.mock import patch

from knowledgeql import cloud, credentials, providers, write
import test_web_import
from test_web_import import encoded
from test_import_preview import PLANTED


NOTE = dict(start=1, end=2, type="PROPOSAL", content="下次會議討論格式。", action="ADD", target_id=0)


class HostedImportTests(unittest.TestCase):
    start = test_web_import.WebImportTests.start
    post = test_web_import.WebImportTests.post

    def setUp(self):
        test_web_import.WebImportTests.setUp(self)
        self.key = self.enterContext(patch.object(credentials, "get_key", return_value="dummy-test-value"))
        self.enterContext(patch.object(credentials, "key_source", return_value="system"))
        self.generate = self.enterContext(patch.object(providers, "generate", return_value=json.dumps({"claims": [NOTE]})))
        self.body.update(provider="openai", data=encoded("小明提議改格式。\r\n下次開會再確認。".encode()), masks="小明")

    def confirm_body(self):
        shown = self.post("preview", self.body)
        return dict(self.body, confirm=shown["confirm"], allow_external=True)

    def test_disabled_by_default_and_unknown_destinations(self):
        self.start()
        self.post("preview", self.body, 400)
        self.generate.assert_not_called()
        self.key.assert_not_called()

    def test_external_confirmation_is_bound_to_provider_text_and_mode(self):
        self.start(byok=True)
        for extra in [dict(provider="https://example.org"), dict(provider=None), dict(provider=[]),
                      dict(key="do-not-accept"), dict(model="other"), dict(manual=True), dict(allow_external=True)]:
            self.post("preview", self.body | extra, 400)
        for extra in [dict(provider="anthropic"), dict(data=encoded(b"changed")), dict(allow_external=1),
                      dict(allow_external=False), dict(masks=""), dict(changes=[])]:
            self.post("confirm", self.confirm_body() | extra, 409 if "masks" in extra else 400)
        missing = self.confirm_body()
        del missing["allow_external"]
        self.post("confirm", missing, 400)
        local = dict(self.body)
        del local["provider"]
        token = self.post("preview", local)["confirm"]
        self.post("confirm", dict(self.body, confirm=token, allow_external=True), 400)
        self.post("confirm", dict(local, confirm=self.confirm_body()["confirm"]), 400)
        self.key.assert_not_called()
        self.generate.assert_not_called()
        self.assertEqual(self.requests, [])

    def test_only_masked_input_is_sent_and_quotes_are_sliced_locally(self):
        self.start(byok=True, review=True)
        for name, model in providers.DEFAULT_MODELS.items():
            self.body.update(provider=name, metadata={"title": "Metadata only"})
            shown = self.post("preview", self.body)
            self.assertEqual(shown["destination"], cloud.destination(name))
            self.key.assert_not_called()
            self.generate.assert_not_called()
            body = dict(self.body, confirm=shown["confirm"], allow_external=True)
            saved = self.post("confirm", body)
            self.post("confirm", body, 409)
            self.key.assert_called_once_with(name)
            self.generate.assert_called_once()
            provider, actual, key, messages, schema = self.generate.call_args.args
            self.assertEqual((provider, actual, key), (name, model, "dummy-test-value"))
            self.assertNotIn("$ref", json.dumps(schema))
            payload = json.loads(messages[-1]["content"])
            self.assertEqual(payload["source"][0], [1, "[MASK-1]提議改格式。"])
            self.assertNotIn(PLANTED["candidate"], str(payload))
            self.assertNotIn("Metadata only", str(payload))
            self.assertNotIn("小明", str(payload))
            draft = write.review(self.path, saved["review_id"])
            self.assertEqual(draft["model"], name + "/" + model)
            self.assertEqual(draft["changes"][0]["quote"], shown["source"])
            self.assertNotIn(key, str(draft))
            self.key.reset_mock()
            self.generate.reset_mock()
        self.assertEqual(self.requests, [])

    def test_failure_never_falls_back_or_retries(self):
        self.start(byok=True, review=True)
        self.key.side_effect = credentials.CredentialError("dummy-test-value")
        self.assertEqual(self.post("confirm", self.confirm_body(), 400)["reason"], "credentials")
        self.generate.assert_not_called()
        self.key.side_effect = None
        self.generate.side_effect = providers.ProviderError("quota")
        self.assertEqual(self.post("confirm", self.confirm_body(), 502)["code"], "quota")
        self.generate.assert_called_once()
        self.generate.side_effect = None
        for extra in [dict(start=0), dict(end=3), dict(start=2, end=1), dict(start=True),
                      dict(type="OTHER"), dict(action="DELETE"), dict(content=""), dict(content="a"*1001)]:
            self.generate.return_value = json.dumps({"claims": [NOTE, NOTE | extra]})
            self.assertEqual(self.post("confirm", self.confirm_body(), 502)["code"], "response")
        self.generate.return_value = json.dumps({"claims": [NOTE | dict(content="小明")]})
        self.post("confirm", self.confirm_body(), 400)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.post("list", {}), {"pending": []})
