"""Masking rules shared by every import front end.

Everything here runs in memory. Original values live only in a Table for the length of one
command; what leaves this module is masked text, placeholders and counts.
"""

from dataclasses import dataclass, field
import ipaddress
from pathlib import Path
import re
from urllib.parse import urlsplit

LABELS = {
    "KEY": "possible key, token or password",
    "IP": "IP address",
    "URL": "internal address",
    "CODE": "customer code",
    "MASK": "masked by hand",
}
INTERNAL = ("internal", "intranet", "corp", "lan", "local", "localdomain", "home.arpa",
            "private")
MAX_RULES = 50
MAX_RULE_CHARS = 200

_A = re.ASCII  # CJK next to ASCII counts as a boundary
KEYS = [re.compile(p, _A) for p in (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    r"\bxox[abposr]-[A-Za-z0-9-]{10,}",
    r"\bAIza[0-9A-Za-z_-]{35}",
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
    r"(?=[A-Za-z0-9+/_-]*[0-9])(?=[A-Za-z0-9+/_-]*[A-Za-z])\b[A-Za-z0-9+/_-]{32,}={0,2}",
)]
# Only the value after the name is masked.
ASSIGNED = re.compile(
    r"(?i)(?:\b(?:api[_-]?key|access[_-]?key|secret|token|password|passwd|pwd|bearer)\b"
    r"|密碼|金鑰|權杖)\s*(?:[:=：]\s*|\s(?=\S{8,}))"
    r"(?!\[(?:KEY|IP|URL|CODE|MASK)-[0-9]+\])(?P<v>[^\s,;，。；」』）)\]]+)", _A)
IPV4 = re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9]|\.[0-9])", _A)
IPV6 = re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![0-9A-Fa-f:])", _A)
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s<>\"'「」『』（）()，。、；]+", re.I | _A)
UNC = re.compile(r"\\\\[A-Za-z0-9._-]+\\[^\s<>\"'「」，。]+", _A)
HOST = re.compile(r"\b(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+\b", _A)


@dataclass(frozen=True)
class Rules:
    """Customer-code patterns and literal strings to mask, on top of the built-in rules."""
    codes: tuple[str, ...] = ()
    masks: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()
    _compiled: tuple = field(default=(), compare=False, repr=False)

    def __post_init__(self):
        for name in ("codes", "masks", "domains"):
            values = getattr(self, name)
            if len(values) > MAX_RULES or any(
                    not v.strip() or len(v) > MAX_RULE_CHARS or "\n" in v for v in values):
                raise ValueError(f"Expected up to {MAX_RULES} {name}, one line of up to "
                                 f"{MAX_RULE_CHARS} characters each")
        compiled = []
        for index, pattern in enumerate(self.codes, 1):
            try:
                regex = re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"Customer code pattern {index} is not a valid regular "
                                 f"expression: {exc.msg}") from None
            if regex.search(""):
                raise ValueError(f"Customer code pattern {index} matches empty text")
            compiled.append(regex)
        object.__setattr__(self, "_compiled", tuple(compiled))

    @classmethod
    def from_files(cls, codes: Path | None = None, masks: Path | None = None,
                   domains: Path | None = None) -> "Rules":
        def lines(path):
            if path is None:
                return ()
            text = Path(path).read_text(encoding="utf-8-sig")
            return tuple(line.strip() for line in text.splitlines()
                         if line.strip() and not line.lstrip().startswith("#"))
        return cls(lines(codes), lines(masks), tuple(d.lower().lstrip(".") for d in lines(domains)))

    def internal(self, host: str) -> bool:
        host = host.lower().rstrip(".").strip("[]")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            return not address.is_global
        if host == "localhost" or ("." not in host and host):
            return True
        return any(host == suffix or host.endswith("." + suffix)
                   for suffix in (*INTERNAL, *self.domains))


def _ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def find(text: str, rules: Rules) -> list[tuple[int, int, str]]:
    """Return non-overlapping (start, end, kind) spans, longest first at each position."""
    spans = []
    for regex in KEYS:
        spans += [(m.start(), m.end(), "KEY") for m in regex.finditer(text)]
    spans += [(m.start("v"), m.end("v"), "KEY") for m in ASSIGNED.finditer(text)]
    spans += [(m.start(), m.end(), "IP") for m in IPV4.finditer(text) if _ip(m[0])]
    spans += [(m.start(), m.end(), "IP") for m in IPV6.finditer(text)
              if m[0].count(":") >= 2 and _ip(m[0])]
    for m in URL.finditer(text):
        try:
            host = urlsplit(m[0]).hostname or ""
        except ValueError:
            host = ""
        if not host or rules.internal(host):
            spans.append((m.start(), m.end(), "URL"))
    spans += [(m.start(), m.end(), "URL") for m in UNC.finditer(text)]
    spans += [(m.start(), m.end(), "URL") for m in HOST.finditer(text)
              if not _ip(m[0]) and "." in m[0] and rules.internal(m[0])]
    for regex in rules._compiled:
        spans += [(m.start(), m.end(), "CODE") for m in regex.finditer(text) if m.end() > m.start()]
    for literal in rules.masks:
        start = text.find(literal)
        while start >= 0:
            spans.append((start, start + len(literal), "MASK"))
            start = text.find(literal, start + 1)
    chosen, end = [], -1
    for start, stop, kind in sorted(spans, key=lambda s: (s[0], s[0] - s[1])):
        if start >= end:
            chosen.append((start, stop, kind))
            end = stop
        elif stop > end and chosen:
            # Merge overlaps so no part of either value survives.
            first = chosen[-1]
            chosen[-1] = (first[0], stop, first[2])
            end = stop
    return chosen


class Table:
    """Maps each original value to one placeholder for the duration of one import."""

    def __init__(self, rules: Rules):
        self.rules = rules
        self._values: dict[str, str] = {}
        self._kinds: dict[str, str] = {}
        self._counts = {kind: 0 for kind in LABELS}
        self.findings: list[dict] = []

    def _placeholder(self, value: str, kind: str) -> str:
        if value not in self._values:
            self._counts[kind] += 1
            self._values[value] = f"[{kind}-{self._counts[kind]}]"
            self._kinds[self._values[value]] = kind
        return self._values[value]

    def apply(self, text: str, where: str = "source") -> str:
        parts, last = [], 0
        for start, stop, kind in find(text, self.rules):
            placeholder = self._placeholder(text[start:stop], kind)
            parts += [text[last:start], placeholder]
            self.findings.append({"placeholder": placeholder, "kind": kind,
                                  "label": LABELS[kind], "where": where,
                                  "line": text.count("\n", 0, start) + 1,
                                  "chars": stop - start})
            last = stop
        return "".join(parts) + text[last:]

    def leaks(self, text: str) -> list[str]:
        """Kinds of sensitive-looking text, or original values, left in text."""
        kinds = {kind for _, _, kind in find(text, self.rules)}
        kinds |= {self._kinds[p] for v, p in self._values.items() if v in text}
        return sorted(kinds)

    def summary(self) -> dict:
        return {kind: count for kind, count in self._counts.items() if count}
