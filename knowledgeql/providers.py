"""Single-request BYOK transports. No proxy, redirects, retries or fallback."""

from http.client import HTTPException, HTTPSConnection
import json
import re
from urllib.parse import urlsplit


DEFAULT_MODELS = {
    "openai": "gpt-5-mini",
    "anthropic": "claude-haiku-5-5",
    "gemini": "gemini-3.1-flash-lite",
}
_URLS = {
    "openai": "https://api.openai.com/v1/responses",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
}
_MAX_BYTES = 1_048_576
_TOKENS = 8192


class ProviderError(ValueError):
    """Only fixed reason codes can reach a caller, never provider diagnostics."""

    def __init__(self, reason):
        if reason not in {"configuration", "auth", "quota", "request", "unavailable",
                          "timeout", "network", "response", "incomplete", "limit"}:
            reason = "response"
        self.reason = reason
        super().__init__(f"Provider error: {reason}")


def endpoint(provider: str, model: str) -> str:
    if (not isinstance(provider, str) or provider not in _URLS or not isinstance(model, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", model)):
        raise ProviderError("configuration")
    return _URLS[provider].format(model=model)


def _request(provider, model, key, messages, schema):
    fmt = {"type": "json_schema", "schema": schema}
    if provider == "openai":
        return {"Authorization": "Bearer " + key}, {
            "model": model, "store": False, "input": messages, "max_output_tokens": _TOKENS,
            "text": {"format": dict(fmt, name="knowledgeql", strict=True)},
        }
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    turns = [m for m in messages if m["role"] != "system"]
    if provider == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2026-10-21"}, {
            "model": model, "max_tokens": _TOKENS, "system": system, "messages": turns,
            "output_config": {"format": fmt},
        }
    return {"x-goog-api-key": key}, {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "model" if m["role"] == "assistant" else "user",
                      "parts": [{"text": m["content"]}]} for m in turns],
        "generationConfig": {"maxOutputTokens": _TOKENS, "responseMimeType": "application/json",
                             "responseJsonSchema": schema},
    }


def _result(provider, data):
    if provider == "openai":
        if data["status"] != "completed" or data.get("error"):
            raise ProviderError("incomplete")
        message, = [item for item in data["output"] if item["type"] == "message"]
        block, = message["content"]
        if block["type"] != "output_text":
            raise ProviderError("incomplete")
    elif provider == "anthropic":
        if data["stop_reason"] != "end_turn":
            raise ProviderError("incomplete")
        block, = [part for part in data["content"] if part["type"] == "text"]
    else:
        candidate, = data["candidates"]
        if candidate["finishReason"] != "STOP":
            raise ProviderError("incomplete")
        block, = [p for p in candidate["content"]["parts"] if not p.get("thought")]
    text = block["text"]
    if not isinstance(text, str) or not isinstance(json.loads(text), dict):
        raise ProviderError("response")
    return text


def generate(provider: str, model: str, key: str, messages: list[dict], schema: dict) -> str:
    """Return JSON for the caller to validate against its own model."""
    url = urlsplit(endpoint(provider, model))
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,4096}", key):
        raise ProviderError("configuration")
    headers, payload = _request(provider, model, key, messages, schema)
    headers["Content-Type"] = "application/json"
    body = json.dumps(payload, ensure_ascii=False).encode("utf8")
    if len(body) > _MAX_BYTES:
        raise ProviderError("limit")
    conn = HTTPSConnection(url.hostname, timeout=180)
    try:
        conn.request("POST", url.path, body, headers)
        response = conn.getresponse()
        if response.status in (401, 403):
            raise ProviderError("auth")
        if response.status == 429:
            raise ProviderError("quota")
        if response.status != 200:
            raise ProviderError("unavailable" if response.status >= 500 else "request")
        raw = response.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ProviderError("limit")
        return _result(provider, json.loads(raw.decode("utf8")))
    except ProviderError:
        raise
    except TimeoutError:
        raise ProviderError("timeout") from None
    except (OSError, HTTPException):
        raise ProviderError("network") from None
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise ProviderError("response") from None
    finally:
        conn.close()
