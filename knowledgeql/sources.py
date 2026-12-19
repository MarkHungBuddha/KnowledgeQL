"""Source descriptions supplied by the user. Links are parsed offline, never fetched."""

from datetime import date
import json
import re
from urllib.parse import parse_qs, unquote, urlsplit

from .redact import Rules, Table, find

KINDS = ("meeting", "chat", "announcement", "document", "slack", "jira", "confluence", "other")
LIMITS = {"kind": 24, "title": 200, "date": 10, "author": 160, "location": 200, "url": 2048}
SCHEMA = """CREATE TABLE IF NOT EXISTS source_metadata (
    raw_log_id INTEGER PRIMARY KEY REFERENCES raw_logs(id),
    details TEXT NOT NULL
) STRICT"""
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
SAFE_QUERY = {"thread_ts", "cid", "pageId", "focusedCommentId", "focusedComment",
              "selectedIssue", "commentId", "tab", "id", "view", "usp", "gid", "version"}


def link_info(url, rules):
    """Recognise common permalinks without authenticating to the provider."""
    parts = urlsplit(url)
    host = parts.netloc.lower()
    if (parts.scheme != "https" or not HOST.fullmatch(host) or rules.internal(host)
            or host.endswith(".localhost") or re.search(r"[\s\\]", url)):
        raise ValueError("Expected an HTTPS permalink without credentials or a port")
    decoded = unquote(url)
    if (any(ord(c) < 32 for c in decoded)
            or re.search(r"(?i)(?:^|[#?&/])(?:token|access_token|signature|password|key|secret)=", decoded) or "\\" in decoded
            or any(k not in SAFE_QUERY for k in parse_qs(parts.query, keep_blank_values=True))
            or find(decoded.replace("/", " "), rules)
            or any(value in decoded for value in rules.masks)):
        raise ValueError("Remove sensitive data and unnecessary parameters from the source URL")
    path = parts.path
    match = re.fullmatch(r"/archives/([A-Z0-9]+)/p(\d+)/?", path)
    if host.endswith(".slack.com") and match:
        return "slack", f"{match[1]} · p{match[2]}"
    match = re.search(r"/browse/([A-Za-z][A-Za-z0-9_]*-\d+)/?$", path)
    if match:
        return "jira", match[1]
    issue = parse_qs(parts.query).get("selectedIssue", [""])[0]
    if "/jira/" in path and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*-\d+", issue):
        return "jira", issue
    match = re.search(r"/spaces/([^/]+)/pages/(\d+)(?:/|$)", path)
    if match:
        return "confluence", f"{match[1]} · {match[2]}"
    if path.endswith("/pages/viewpage.action"):
        page = parse_qs(parts.query).get("pageId", [""])[0]
        if page.isdecimal():
            return "confluence", page
    return "", ""


class InvalidSource(ValueError):
    pass


def prepare(fields, table: Table):
    try:
        return _prepare(fields, table)
    except ValueError:
        raise InvalidSource("Check the source type, date and HTTPS permalink. "
                            "Remove sensitive data and extra URL parameters.") from None


def _prepare(fields, table):
    if not isinstance(fields, dict) or fields.keys() - LIMITS.keys():
        raise ValueError("Invalid source fields")
    result = {}
    for name, limit in LIMITS.items():
        value = fields.get(name, "")
        if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
            raise ValueError(f"Invalid source {name}")
        if value.strip():
            result[name] = value.strip()
    if not result:
        return {}
    if result.get("date"):
        try:
            valid = date.fromisoformat(result["date"]).isoformat() == result["date"]
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Expected source date YYYY-MM-DD")
    if result.get("url"):
        # Discard Atlassian share tracking, retaining the actual page and comment anchors.
        parsed = urlsplit(result["url"])
        query = "&".join(part for part in parsed.query.split("&")
                         if part.partition("=")[0] != "atlOrigin")
        result["url"] = parsed._replace(query=query).geturl()
        kind, key = link_info(result["url"], table.rules)
        if kind:
            result.setdefault("kind", kind)
            result["key"] = key
    result.setdefault("kind", "other")
    if result["kind"] not in KINDS:
        raise ValueError("Unknown source type")
    for name in ("title", "author", "location"):
        if name in result:
            result[name] = table.apply(result[name], "source." + name)
    return result


def save(db, raw_id, details):
    if details:
        db.execute(SCHEMA)
        db.execute("INSERT INTO source_metadata VALUES (?, ?)",
                   (raw_id, json.dumps(details, ensure_ascii=False)))


def read(value):
    if not value:
        return {}
    try:
        data = json.loads(value)
        if not isinstance(data, dict):
            return {}
        fields = {k: v for k, v in data.items() if k in LIMITS and isinstance(v, str)}
        if fields.get("url"):
            try:
                _, key = link_info(fields["url"], Rules())
                if key:
                    fields["key"] = key
            except ValueError:
                fields.pop("url")
        return fields
    except (TypeError, ValueError):
        return {}


def seed_demo(db):
    """Descriptions curated for demo.sql. Never derive metadata from raw text."""
    titles = (
        "儲存架構討論", "資料庫選型週會", "維運例會", "資料模型討論", "部署規劃",
        "發布流程討論", "隱私原則", "帳號功能討論", "介面討論", "部署檢討",
        "日誌規範", "效能會議", "帳號功能討論", "背景工作設計", "維運例會",
        "發布流程檢討", "帳號功能決議", "隱私會議", "事故檢討", "部署調整",
        "維運討論", "使用者回饋整理", "背景工作檢討", "帳號功能討論", "維運例會",
        "容量檢查", "帳號功能決議", "介面討論",
    )
    for raw_id, day in db.execute("SELECT id, date(recorded_at, 'unixepoch') FROM raw_logs"):
        if 1 <= raw_id <= len(titles):
            kind = "document" if raw_id in (7, 11, 22, 26) else "meeting"
            save(db, raw_id, {"title": titles[raw_id - 1], "date": day, "kind": kind})
