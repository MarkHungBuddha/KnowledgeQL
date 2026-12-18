"""Run with python -m benchmarks.retrieval .venv/e5 from the repository root."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from knowledgeql import initialize
from knowledgeql.embedding import LocalE5, rebuild_index
from knowledgeql.reader import query_memory

# Each row has exactly one relevant current decision, an English and a Chinese
# query, and a competing alternative that is either a proposal or an old version.
CASES = [
    ("本機資料庫採用 SQLite。", "Where do we store records locally?", "本機資料存在哪個資料庫？", "本機資料庫採用 PostgreSQL。"),
    ("每晚將備份存到異地機房。", "Where are backups kept?", "備份要放哪裡？", "每晚將備份存到雲端。"),
    ("使用者登入須使用通行金鑰。", "How should people sign in?", "登入帳號要用什麼？", "使用者登入須使用密碼。"),
    ("主要介面語言定為繁體中文。", "What language does the UI use?", "預設介面採用哪種語言？", "介面預設用英文。"),
    ("執行紀錄保留三十天。", "How long do we keep logs?", "系統日誌多久清一次？", "日誌保留九十天。"),
    ("搜尋向量由本機 CPU 計算。", "Where are embeddings computed?", "語意搜尋的向量由誰算？", "搜尋向量由雲端 API 計算。"),
    ("The service ships as a Docker image.", "How is the server packaged?", "服務用什麼方式打包？", "Ship a native executable."),
    ("Release builds require two reviewers.", "Who approves releases?", "發布前需要幾人審核？", "Release builds require one reviewer."),
    ("Queue background tasks in Redis.", "What runs the job queue?", "背景工作佇列用什麼？", "Queue background tasks in RabbitMQ."),
    ("The API returns JSON by default.", "Which response format do clients receive?", "API 預設回傳什麼格式？", "The API returns XML by default."),
    ("Alert the on-call team by SMS.", "How are incidents reported to staff?", "如何通知值班人員？", "Alert the on-call team by email."),
    ("Each upload is limited to 10 MB.", "How large can a file be?", "單次上傳容量上限是多少？", "The maximum file size is 5 MB."),
]


def seed(db):
    db.execute("INSERT INTO themes VALUES (1, 'Engineering')")
    for i, (decision, _, _, other) in enumerate(CASES, 1):
        historical = i % 2 == 0
        alt = i + len(CASES)
        db.execute("INSERT INTO memories VALUES (?,?,?,?,NULL,0,?,1)",
                   (alt, other, "DECISION" if historical else "PROPOSAL",
                    "SUPERSEDED" if historical else "ACTIVE", 1 if historical else None))
        db.execute("INSERT INTO memories VALUES (?,?,'DECISION','ACTIVE',?,1,NULL,1)",
                   (i, decision, alt if historical else None))


def evaluate(encoder):
    results = []
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "benchmark.db"
        with closing(sqlite3.connect(path)) as db, db:
            initialize(db, encoder.dimensions)
            seed(db)
            rebuild_index(db, encoder)
        for key, (_, en, zh, _) in enumerate(CASES, 1):
            for language, question in [("en", en), ("zh-TW", zh)]:
                text = question.replace("'", "''")
                row = {"target": key, "language": language}
                ranked = query_memory(path, f"""SELECT m.id FROM current_memories m
                    WHERE m.type='DECISION'
                    ORDER BY SEMANTIC_MATCH(m.content, '{text}') DESC, m.id LIMIT 5""", encoder)
                if len(ranked) != 5 or any(not 1 <= r[0] <= len(CASES) for r in ranked):
                    raise AssertionError("Expected five eligible decisions")
                for k in [1, 3, 5]:
                    row[f"filtered@{k}"] = int((key,) in ranked[:k])
                    predicate = f"SEMANTIC_MATCH(m.content, '{text}', {k}) > -1"
                    raw = query_memory(path, f"SELECT m.id FROM memories m WHERE {predicate}", encoder)
                    eligible = query_memory(path, f"""SELECT m.id FROM current_memories m
                        WHERE m.type='DECISION' AND {predicate}""", encoder)
                    if not set(eligible) <= set(raw) or any(not 1 <= r[0] <= len(CASES) for r in eligible):
                        raise AssertionError("Ineligible result or inconsistent candidates")
                    row[f"hit@{k}"] = int((key,) in eligible)
                    if k == 1:
                        row["excluded_top1"] = int(not eligible)
                results.append(row)
    return results


def summarize(rows):
    summary = {}
    for language in ("en", "zh-TW", "all"):
        subset = [r for r in rows if language == "all" or r["language"] == language]
        summary[language] = {"queries": len(subset)}
        for metric in ("hit@1", "hit@3", "hit@5", "excluded_top1",
                       "filtered@1", "filtered@3", "filtered@5"):
            summary[language][metric] = sum(r[metric] for r in subset)
        summary[language]["filtered_misses"] = [r["target"] for r in subset if not r["filtered@5"]]
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", type=Path)
    parser.add_argument("--min-hits-at-5", type=int, default=0)
    args = parser.parse_args()
    scores = summarize(evaluate(LocalE5(args.model)))
    print(json.dumps(scores, indent=2))
    if scores["all"]["filtered@5"] < args.min_hits_at_5:
        raise SystemExit("Below the required hit count at 5")
