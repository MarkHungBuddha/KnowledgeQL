"""Extractive outlines for Markdown minutes. Never ask a model to reproduce evidence."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Point:
    quote: str
    content: str
    section: str
    kind: str | None


_TITLE = re.compile(r"會議紀錄|會議記錄|週會|周會|例會|meeting minutes", re.I)
_HEADING = re.compile(r"^(#{1,6})\s+(.+)")
_LIST = re.compile(r"^(?:[-*+]|\d+[.)、])\s+")
_LABEL = re.compile(r"^(決議|決定|提案|建議|規則|待辦|討論摘要|討論內容|結論)\s*[：:]\s*(.*)")
_KINDS = {"決議": "DECISION", "決定": "DECISION", "結論": "DECISION",
          "提案": "PROPOSAL", "建議": "PROPOSAL", "規則": "RULE", "待辦": "FACT"}
_ACTIONS = re.compile(r"行動項目|待辦|Action Items", re.I)
_META = re.compile(r"^(?:會議)?(?:日期時間|日期|時間|地點|主席|主持人|紀錄|出席人員|與會者|Sprint 週期)[：:]")


def _plain(line):
    return re.sub(r"\*\*([^*]+)\*\*|`([^`]+)`", lambda m: m[1] or m[2], line).strip()


def _kind(text, section, inherited):
    # A pending vote must not become a decision just because of its heading.
    if re.search(r"尚未表決|尚待表決|尚未定案|待討論", text):
        return "PROPOSAL"
    if re.search(r"已表決通過|一致通過|^確認採用|^決定採用", text):
        return "DECISION"
    if re.match(r"^(?:建議|提議|可考慮|可以考慮|擬議)", text):
        return "PROPOSAL"
    if inherited:
        return inherited
    if re.search(r"阻礙|阻塞|Blockers|缺口", section, re.I) or re.search(r"缺乏資料|沒有足夠的資料|資料不足", text):
        return "GAP"
    if _ACTIONS.search(section):
        return "FACT"
    if re.match(r"^(?:每人|所有人|全員|每位成員)(?:必須|須|不得)", text):
        return "RULE"
    if re.match(r"^(?:如果|假如|若).*(?:可能|推測|預期)", text):
        return "HYPOTHESIS"
    return None


def outline(source: str) -> list[Point] | None:
    lines = source.splitlines()
    if not any(_TITLE.search(line) for line in lines[:4]) or not any(
            _HEADING.match(line.strip()) for line in lines):
        return None
    points = []
    headings = {}
    columns = []
    inherited = None
    topic = ""
    discussion = None
    for index, raw in enumerate(lines):
        line = raw.strip()
        if not line or line in ("---", "***"):
            columns = []
            continue
        if index < 4 and _TITLE.search(line) and not headings and not _HEADING.match(line):
            continue
        heading = _HEADING.match(line)
        if heading:
            if discussion:
                points.append(discussion)
                discussion = None
            level = len(heading[1])
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = heading[2][-160:]
            columns, topic = [], ""
            inherited = _KINDS.get(re.sub(r"^\d+[.、]\s*", "", heading[2]).strip("：: "))
            continue
        section = " / ".join([*headings.values(), topic]).strip(" /")[-160:]
        body = _LIST.sub("", line)
        text = _plain(body)
        if len(headings) <= 1 and _META.match(text):
            continue
        if line.startswith("|") and line.endswith("|"):
            cells = [_plain(cell) for cell in line[1:-1].split("|")]
            if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                continue
            if not columns and index + 1 < len(lines) and re.fullmatch(
                    r"\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*", lines[index + 1]):
                columns = cells
                continue
            if len(cells) != len(columns):
                return None
            text = "，".join(f"{key}：{value}" for key, value in zip(columns, cells) if value)
            if text:
                kind = "FACT" if _ACTIONS.search(section) else None
                points.append(Point(line, text, section, kind))
            continue
        columns = []
        label = _LABEL.match(text)
        if label:
            inherited = None
            if label[1].startswith("討論"):
                if discussion:
                    points.append(discussion)
                discussion = Point(line, text, section, None)
                continue
            kind = _KINDS[label[1]]
            text = label[2]
            followed_by_list = index + 1 < len(lines) and _LIST.match(lines[index + 1].strip())
            if kind == "DECISION" and (text or followed_by_list):
                discussion = None  # Context for this resolution, not another decision.
            if not text:
                inherited = kind
                continue
        elif (re.fullmatch(r"\*\*[^*]+\*\*", body) and not re.search("[。！？]", text)
              and index + 1 < len(lines) and _LIST.match(lines[index + 1].strip())
              and not lines[index + 1].strip().endswith("**")):
            topic, inherited = text[-160:], None
            continue
        else:
            kind = _kind(text, section, inherited if _LIST.match(line) else None)
        if text:
            points.append(Point(line, text, section, kind))
    if discussion:
        points.append(discussion)
    return points if len(points) >= 6 else None
