"""BYOK wire formats and failure handling without real credentials or network."""

import json
import unittest
from unittest.mock import patch

from knowledgeql import providers


MESSAGES = [{"role": role, "content": text} for role, text in
            (("system", "instructions"), ("user", "example"), ("assistant", "{}"), ("user", "masked"))]
SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}
KEY = "dummy-test-value"


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch("knowledgeql.providers.HTTPSConnection"))
        self.conn = self.connect.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200

    def call(self, provider="openai", **kwargs):
        return providers.generate(provider, kwargs.get("model", providers.DEFAULT_MODELS.get(provider, "test")),
                                  kwargs.get("key", KEY), MESSAGES, SCHEMA)

    def check(self, provider, host, path, response, header, value):
        self.response.read.return_value = json.dumps(response).encode()
        self.assertEqual(self.call(provider), "{}")
        self.connect.assert_called_once_with(host, timeout=180)
        self.conn.request.assert_called_once()
        method, target, body, headers = self.conn.request.call_args.args
        self.assertEqual((method, target), ("POST", path))
        self.assertEqual(providers.endpoint(provider, providers.DEFAULT_MODELS[provider]), f"https://{host}{path}")
        self.assertEqual(headers[header], value)
        self.assertNotIn(KEY.encode(), body)
        self.response.read.assert_called_once_with(1_048_577)
        self.conn.close.assert_called_once()
        return json.loads(body)

    def test_openai(self):
        data = {"status": "completed", "output": [{"type": "reasoning"},
                {"type": "message", "content": [{"type": "output_text", "text": "{}"}]}]}
        body = self.check("openai", "api.openai.com", "/v1/responses", data, "Authorization", "Bearer " + KEY)
        self.assertFalse(body["store"])
        self.assertEqual(body["input"], MESSAGES)
        self.assertEqual(body["text"]["format"], dict(type="json_schema", name="knowledgeql", schema=SCHEMA, strict=True))

    def test_anthropic(self):
        data = {"stop_reason": "end_turn", "content": [{"type": "thinking"}, {"type": "text", "text": "{}"}]}
        body = self.check("anthropic", "api.anthropic.com", "/v1/messages", data, "x-api-key", KEY)
        self.assertIn("anthropic-version", self.conn.request.call_args.args[-1])
        self.assertEqual(body["output_config"]["format"], dict(type="json_schema", schema=SCHEMA))
        self.assertEqual(body["system"], "instructions")
        self.assertEqual(body["messages"], MESSAGES[1:])

    def test_gemini(self):
        parts = [{"thought": True, "text": "private"}, {"text": "{}"}]
        data = {"candidates": [{"finishReason": "STOP", "content": {"parts": parts}}]}
        path = "/v1beta/models/" + providers.DEFAULT_MODELS["gemini"] + ":generateContent"
        body = self.check("gemini", "generativelanguage.googleapis.com", path, data, "x-goog-api-key", KEY)
        self.assertEqual(body["generationConfig"]["responseJsonSchema"], SCHEMA)
        self.assertEqual(body["systemInstruction"]["parts"], [{"text": "instructions"}])
        self.assertEqual([m["role"] for m in body["contents"]], ["user", "model", "user"])

    def test_invalid_destinations_and_headers(self):
        for name in ("../other", "https://example.com", "model:generateContent?key=x", "model\r\n", ""):
            with self.assertRaises(providers.ProviderError):
                self.call("gemini", model=name)
        with self.assertRaises(providers.ProviderError):
            self.call("other")
        with self.assertRaises(providers.ProviderError):
            self.call(key="invalid\r\nHost: other")
        self.connect.assert_not_called()

    def test_http_errors_are_not_followed_retried_or_echoed(self):
        for code, reason in [(302, "request"), (401, "auth"), (403, "auth"), (429, "quota"), (500, "unavailable")]:
            self.connect.reset_mock()
            self.response.status = code
            with self.assertRaises(providers.ProviderError) as caught:
                self.call()
            self.assertEqual(caught.exception.reason, reason)
            self.connect.assert_called_once()
            self.conn.request.assert_called_once()
            self.response.read.assert_not_called()
            self.conn.close.assert_called_once()

    def test_bad_or_incomplete_responses(self):
        cases = [("openai", b"x" * 1_048_577, "limit"),
                 ("openai", KEY.encode(), "response"),
                 ("openai", b'{"status":"incomplete"}', "incomplete"),
                 ("anthropic", b'{"stop_reason":"max_tokens"}', "incomplete"),
                 ("gemini", b'{"candidates":[{"finishReason":"SAFETY"}]}', "incomplete")]
        for provider, data, reason in cases:
            self.response.read.return_value = data
            with self.assertRaises(providers.ProviderError) as caught:
                self.call(provider)
            self.assertEqual(caught.exception.reason, reason)
            self.assertNotIn(KEY, str(caught.exception))

    def test_timeout_and_network_errors(self):
        for error, reason in ((TimeoutError(KEY), "timeout"), (OSError(KEY), "network")):
            self.conn.request.side_effect = error
            with self.assertRaises(providers.ProviderError) as caught:
                self.call()
            self.assertEqual(caught.exception.reason, reason)
            self.assertNotIn(KEY, str(caught.exception))
