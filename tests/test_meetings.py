"""Synthetic minutes exercise the experimental local extraction path."""

import json
import unittest
from unittest.mock import patch

from knowledgeql import extraction, meetings, write
import test_write


MINUTES = """# 營運週會
* **主席**：小林

## 上週進度
* **票務系統**
* 已完成 `B-12` 的驗收。
* 退款報表已上線。

## 議題
* **討論摘要**：考慮改為每月結帳。
* **決議**：維持每週結帳。
* **決議**：
1. 每週五核對帳款。
2. 週一寄出對帳單。

## 提案
* **提案**：增設假日客服。
* 建議延長退票期限。

## 阻礙
* 尚未收到新的測試帳號。

## 行動項目
| 工作 | 負責人 | 期限 |
| :--- | --- | ---: |
| 更新退票說明 | 小張 | 週三 |
| 補發收據 | 小陳 | 週四 |
"""


class MeetingTests(unittest.TestCase):
    setUp = test_write.WriteTests.setUp

    def stage(self, source, port):
        data = source.encode()
        token = write.preview(self.path, data, 7, "test", port)["confirm"]
        return write.stage(self.path, data, 7, "test", port, token)

    def test_outline_preserves_markdown_and_separates_resolutions(self):
        points = meetings.outline(MINUTES)
        self.assertEqual([p.kind for p in points], [
            None, None, "DECISION", "DECISION", "DECISION", "PROPOSAL", "PROPOSAL", "GAP", "FACT", "FACT"])
        self.assertIn("票務系統", points[0].section)
        self.assertEqual(points[0].content, "已完成 B-12 的驗收。")
        self.assertEqual(points[0].quote, "* 已完成 `B-12` 的驗收。")
        self.assertEqual([p.content for p in points[2:5]],
                         ["維持每週結帳。", "每週五核對帳款。", "週一寄出對帳單。"])
        self.assertEqual(points[-1].quote, "| 補發收據 | 小陳 | 週四 |")
        self.assertEqual(points[-1].content, "工作：補發收據，負責人：小陳，期限：週四")

    def test_vote_status_overrides_the_heading(self):
        source = """# 專案例會
## 決議
- 外包方案尚未表決。
- 已表決通過明年的預算。
## 其他
- 全員須在月底前完成訓練。
- 目前資料不足，無法估價。
- 若延遲交貨，可能要改期。
- 測試環境已上線。"""
        points = meetings.outline(source)
        self.assertEqual([p.kind for p in points], ["PROPOSAL", "DECISION", "RULE", "GAP", "HYPOTHESIS", None])

    def test_short_minutes_and_unrelated_markdown_keep_the_general_extractor(self):
        self.assertIsNone(meetings.outline("# 週會\n- 決議：每週結帳。"))
        self.assertIsNone(meetings.outline(MINUTES.replace("營運週會", "操作手冊")))
        self.assertIsNone(meetings.outline(MINUTES.replace("| 小陳 | 週四 |", "| 小陳 |")))

    def test_auto_stage_classifies_only_unlabelled_points_and_keeps_verbatim_quotes(self):
        with test_write.local_chat('{"kind":"事實"}') as (port, requests):
            result = self.stage(MINUTES, port)
        self.assertEqual(len(requests), 2)
        prompts = [json.loads(body["messages"][-1]["content"]) for _, body in requests]
        self.assertEqual([text for section, text in prompts], ["已完成 B-12 的驗收。", "退款報表已上線。"])
        draft = write.review(self.path, result["review_id"])
        changes = draft["changes"]
        self.assertEqual([c["type"] for c in changes], [
            "FACT", "FACT", "DECISION", "DECISION", "DECISION", "PROPOSAL", "PROPOSAL", "GAP", "FACT", "FACT"])
        self.assertEqual([c["quote"] for c in changes], [p.quote for p in meetings.outline(MINUTES)])
        for change in changes:
            self.assertIn(change["quote"], MINUTES.splitlines())
            self.assertEqual((change["action"], change["target_id"]), ("ADD", 0))

    def test_late_classification_failure_does_not_save_partial_draft(self):
        with patch.object(extraction, "_complete", side_effect=[
                extraction.Classification(kind="事實"), ValueError("Invalid local model output")]) as complete:
            with self.assertRaises(extraction.ClassificationFailed) as caught:
                self.stage(MINUTES, 8080)
        self.assertEqual(caught.exception.index, 1)
        self.assertEqual(complete.call_count, 2)
        self.assertEqual(write.review(self.path)["pending"], [])

    def test_limit_applies_before_inference_without_truncation(self):
        source = "# 客服週會\n## 進度\n" + "".join(f"- 第 {i} 批已寄出。\n" for i in range(1, 33))
        with patch.object(extraction, "_complete", return_value=extraction.Classification(kind="事實")) as complete:
            self.assertEqual(len(extraction.extract(source, [], "test", 8080)), 32)
            complete.reset_mock()
            with self.assertRaises(extraction.MeetingLimit):
                self.stage(source + "- 第 33 批已寄出。", 8080)
            complete.assert_not_called()
        self.assertEqual(write.review(self.path)["pending"], [])
