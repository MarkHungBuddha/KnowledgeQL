"""Provider keys come from the process environment or a native credential store."""

import os
import sys
from contextlib import contextmanager
from typing import Literal


_ENV = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}


class CredentialError(ValueError):
    """Public messages must never include provider credentials or backend details."""


def _check_provider(provider):
    if not isinstance(provider, str) or provider not in _ENV:
        raise CredentialError("Unsupported credential provider")


def _validate(key):
    # Header values must be visible ASCII, with no whitespace or control characters.
    if not isinstance(key, str) or not key or not all("!" <= c <= "~" for c in key):
        raise CredentialError("Invalid API key")
    return key


def _native_backend():
    # Do not dispatch through the configured backend or third-party fallback chain.
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring as Backend
    elif sys.platform == "darwin":
        from keyring.backends.macOS import Keyring as Backend
    elif sys.platform.startswith("linux"):
        from keyring.backends.SecretService import Keyring as Backend
    else:
        raise CredentialError("No supported system credential store")
    return Backend()


@contextmanager
def _store(provider):
    _check_provider(provider)
    try:
        backend = _native_backend()
        # WinVault uses the service name as the primary target, so isolate providers.
        yield backend, f"KnowledgeQL/{provider}"
    except ImportError:
        raise CredentialError("Install knowledgeql[byok] for system credential storage") from None
    except Exception:
        # Native errors can contain secrets and differ between platforms.
        raise CredentialError("Cannot access the system credential store") from None


def _lookup(provider):
    _check_provider(provider)
    for name in _ENV[provider]:
        value = os.environ.get(name)
        if value:
            return _validate(value), "environment"
    with _store(provider) as (backend, service):
        value = backend.get_password(service, provider)
    if value is None:
        raise CredentialError("API key is not configured")
    return _validate(value), "system"


def get_key(provider: str) -> str:
    return _lookup(provider)[0]


def key_source(provider: str) -> Literal["environment", "system"] | None:
    """Report only usable credentials, without requiring the optional dependency."""
    _check_provider(provider)
    try:
        return _lookup(provider)[1]
    except CredentialError:
        return None


def save_key(provider: str, key: str) -> None:
    """Save a system credential. Process environment variables still take priority."""
    _validate(key)
    with _store(provider) as (backend, service):
        backend.set_password(service, provider, key)


def delete_key(provider: str) -> None:
    """Remove only the system credential, if present."""
    with _store(provider) as (backend, service):
        if backend.get_password(service, provider) is not None:
            backend.delete_password(service, provider)
