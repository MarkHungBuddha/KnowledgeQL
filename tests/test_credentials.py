import os
import sys
import traceback
import unittest
from unittest.mock import Mock, patch

from knowledgeql import credentials as keys


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.native = self.enterContext(patch.object(keys, "_native_backend"))
        self.backend = self.native.return_value
        self.backend.get_password.return_value = None

    def test_env_only_and_gemini_precedence(self):
        os.environ.update(OPENAI_API_KEY="a", ANTHROPIC_API_KEY="b", GEMINI_API_KEY="c", GOOGLE_API_KEY="d")
        for provider, expected in (("openai", "a"), ("anthropic", "b"), ("gemini", "c")):
            self.assertEqual(keys.get_key(provider), expected)
            self.assertEqual(keys.key_source(provider), "environment")
        del os.environ["GEMINI_API_KEY"]
        self.assertEqual(keys.get_key("gemini"), "d")
        self.native.assert_not_called()

    def test_separate_system_keys_and_environment_shadowing(self):
        entries = {}
        self.backend.set_password.side_effect = lambda s, u, k: entries.update({(s, u): k})
        self.backend.get_password.side_effect = lambda s, u: entries.get((s, u))
        self.backend.delete_password.side_effect = lambda s, u: entries.pop((s, u))
        for provider in ("openai", "anthropic", "gemini"):
            keys.save_key(provider, "test-" + provider)
            self.assertEqual(keys.key_source(provider), "system")
            self.assertEqual(keys.get_key(provider), "test-" + provider)
        self.assertEqual(len({service for service, _ in entries}), 3)
        os.environ["OPENAI_API_KEY"] = "override"
        keys.delete_key("openai")
        keys.delete_key("openai")
        self.assertEqual(keys.get_key("openai"), "override")
        del os.environ["OPENAI_API_KEY"]
        self.assertIsNone(keys.key_source("openai"))
        self.assertEqual(keys.get_key("gemini"), "test-gemini")
        self.backend.delete_password.assert_called_once()

    def test_missing_dependency(self):
        self.native.side_effect = ImportError()
        self.assertIsNone(keys.key_source("openai"))
        for func, args in ((keys.get_key, ()), (keys.save_key, ("test",)), (keys.delete_key, ())):
            with self.assertRaisesRegex(keys.CredentialError, "byok"):
                func("openai", *args)

    def test_invalid_inputs_are_never_stored(self):
        for key in ("", "   ", "a b", "x\r\nInjected: bad", "a\x00", "a\x7f", "é", None):
            with self.assertRaises(keys.CredentialError):
                keys.save_key("openai", key)
        for func, args in ((keys.get_key, ()), (keys.key_source, ()), (keys.save_key, ("a",)), (keys.delete_key, ())):
            with self.assertRaises(keys.CredentialError):
                func("../other", *args)
        os.environ["ANTHROPIC_API_KEY"] = "a\nb"
        with self.assertRaises(keys.CredentialError):
            keys.get_key("anthropic")
        self.native.assert_not_called()

    def test_backend_errors_are_redacted(self):
        self.backend.set_password.side_effect = RuntimeError("fake-secret")
        self.backend.get_password.side_effect = RuntimeError("fake-secret")
        self.assertIsNone(keys.key_source("gemini"))
        for func, args in ((keys.get_key, ()), (keys.save_key, ("fake-secret",)), (keys.delete_key, ())):
            try:
                func("gemini", *args)
            except keys.CredentialError:
                self.assertNotIn("fake-secret", traceback.format_exc())
            else:
                self.fail("Expected a credential error")


class BackendTests(unittest.TestCase):
    def test_native_classes_only(self):
        for platform, module, name in (("win32", "Windows", "WinVaultKeyring"),
                                       ("darwin", "macOS", "Keyring"),
                                       ("linux", "SecretService", "Keyring")):
            backend = Mock()
            modules = {"keyring": Mock(), "keyring.backends": Mock(), "keyring.backends." + module: backend}
            with patch.dict(sys.modules, modules), patch.object(sys, "platform", platform):
                self.assertIs(keys._native_backend(), getattr(backend, name).return_value)
                modules["keyring"].get_keyring.assert_not_called()
        with patch.object(sys, "platform", "unsupported"):
            with self.assertRaises(keys.CredentialError):
                keys._native_backend()
