"""Compare local classifiers with python -m benchmarks.meetings MODEL PORT."""

import argparse
import json
import time

from knowledgeql.extraction import extract
from knowledgeql.meetings import outline


CASES = [
    ("FACT", "昨天已寄出第一批樣品。"),
    ("RULE", "每台機器都要安裝監控程式。"),
    ("PROPOSAL", "小林希望下個月試辦彈性工時，還沒拍板。"),
    ("DECISION", "委員會拍板採用第二套方案。"),
    ("GAP", "缺少四月的報表，無法計算季營收。"),
    ("HYPOTHESIS", "我們猜測尖峰時段的等待可能和鎖定有關。"),
    ("FACT", "退款流程已經上線。"),
    ("RULE", "訪客一律不得攜帶相機進場。"),
    ("PROPOSAL", "有人提議調整交班時間，留到下次討論。"),
    ("DECISION", "與會人員同意從五月開始週五遠端上班。"),
    ("GAP", "上游還沒交付測試憑證，無法驗證。"),
    ("HYPOTHESIS", "暫時推測是水壓不穩造成漏水。"),
]


def evaluate(model, port):
    source = "# 每週會議紀錄\n## 其他事項\n" + "\n".join("- " + text for _, text in CASES)
    start = time.monotonic()
    rows = extract(source, [], model, port)
    elapsed = time.monotonic() - start
    by_quote = {row.quote: row.type for row in rows}
    errors = [{"item": n, "expected": kind, "actual": by_quote.get("- " + text)}
              for n, (kind, text) in enumerate(CASES, 1) if by_quote.get("- " + text) != kind]
    return dict(model=model, seconds=round(elapsed, 2), total=len(CASES), correct=len(CASES) - len(errors),
                model_items=sum(p.kind is None for p in outline(source)), errors=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("port", type=int)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.model, args.port)))
