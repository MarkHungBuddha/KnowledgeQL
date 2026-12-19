"""Opt-in browser imports. Only a short-lived preview receipt survives a request."""

from base64 import b64decode
import hashlib
from pathlib import Path
import secrets
from threading import Lock
import time

from . import write
from .redact import Rules


class ExpiredPreview(ValueError):
    pass


class Imports:
    def __init__(self, model: str, port: int, rules: Rules):
        if not model.strip() or not 1 <= port <= 65535:
            raise ValueError("Expected a local model name and TCP port")
        self.model = model
        self.port = port
        self.rules = rules
        self.lock = Lock()
        self.receipts = {}

    def _issue(self, digest, masks):
        token = secrets.token_urlsafe(32)
        with self.lock:
            if len(self.receipts) >= 32:
                del self.receipts[next(iter(self.receipts))]
            self.receipts[token] = (time.monotonic() + 600, digest, masks)
        return token

    def run(self, path: Path, action: str, body: dict) -> dict:
        if not isinstance(body, dict):
            raise ValueError
        fields = {"group", "data", "masks"}
        if action in ("cancel", "confirm"):
            token = body.get("confirm")
            if not isinstance(token, str) or (action == "cancel" and set(body) != {"confirm"}):
                raise ValueError
            with self.lock:
                receipt = self.receipts.pop(token, None)
            if action == "cancel":
                return {"cancelled": True}
            if not receipt or receipt[0] < time.monotonic():
                raise ExpiredPreview
            fields.add("confirm")
        elif action != "preview":
            raise ValueError
        if "metadata" in body:
            fields.add("metadata")
        if set(body) != fields:
            raise ValueError
        group, data, masks = body["group"], body["data"], body["masks"]
        if type(group) is not int or not 0 <= group < 2**63:
            raise ValueError
        if not isinstance(data, str) or not isinstance(masks, str) or "\x00" in masks:
            raise ValueError
        raw = b64decode(data, validate=True)
        extra = tuple(line.strip() for line in masks.splitlines() if line.strip())
        rules = Rules(self.rules.codes, self.rules.masks + extra, self.rules.domains)
        mask_digest = hashlib.sha256(masks.encode()).digest()
        if action == "preview":
            shown = write.preview(path, raw, group, self.model, self.port, rules,
                                  metadata=body.get("metadata"))
            shown["confirm"] = self._issue(shown["confirm"], mask_digest)
            shown.pop("next")
            shown.pop("snapshot")
            return shown

        if mask_digest != receipt[2]:
            raise ExpiredPreview
        return write.stage(path, raw, group, self.model, self.port, receipt[1], rules,
                           metadata=body.get("metadata"))
