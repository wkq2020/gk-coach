import json
import tempfile
import unittest
from pathlib import Path

import helpers
from gk_coach.markdown_normalizer import normalize_markdown_file
from gk_coach.questions import normalize_question, read_records


class MarkdownNormalizerTests(unittest.TestCase):
    def test_common_formats_are_normalized_without_guessing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "free.md"
            source.write_text("""# 练习资料

第1题 某指标基期为100，本期增长20%，本期是多少？
A、100
B、120
C、80
答案：B
解析：100×1.2=120。
考试：国考
考点：增长率
真实性：模拟题

第2题 下列说法哪些正确？
(A) 甲
(B) 乙
(C) 丙
正确答案：A,C
考试：遴选
知识点：资料分析
""", encoding="utf-8")
            output = root / "output"
            report = normalize_markdown_file(source, output)
            self.assertEqual(report["ready"], 2)
            self.assertEqual(report["needs_review"], 0)
            self.assertTrue(source.read_text(encoding="utf-8").startswith("# 练习资料"))
            records = read_records(output / "normalized.md", "markdown")
            self.assertEqual(len(records), 2)
            first = normalize_question(records[0], {"source_name": "测试", "source_ref": "test", "usage_note": "测试"})
            self.assertEqual(first["exam_type"], "national")
            self.assertEqual(first["taxonomy_ids"], ["xingce.data.growth"])
            self.assertEqual(first["origin"], "simulated")
            self.assertEqual(first["answers"][0]["answer"], ["B"])
            second = normalize_question(records[1], {"source_name": "测试", "source_ref": "test", "usage_note": "测试"})
            self.assertEqual(second["exam_type"], "linxuan")
            self.assertEqual(second["question_type"], "multiple")
            self.assertEqual(second["answers"][0]["answer"], ["A", "C"])

    def test_missing_fields_stay_for_review_and_output_is_protected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "unknown.md"
            source.write_text("## 第1题\n无法确定考试类型的题目\nA. 甲\nB. 乙\n答案: A", encoding="utf-8")
            output = root / "output"
            report = normalize_markdown_file(source, output)
            self.assertEqual(report["ready"], 0)
            self.assertEqual(report["needs_review"], 1)
            candidates = json.loads((output / "candidates.json").read_text(encoding="utf-8"))["candidates"]
            self.assertNotIn("exam_type", candidates[0])
            self.assertIn("缺少考试类型", candidates[0]["warnings"])
            with self.assertRaises(ValueError):
                normalize_markdown_file(source, output)


if __name__ == "__main__":
    unittest.main()
