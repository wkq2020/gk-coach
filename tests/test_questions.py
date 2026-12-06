import csv
import json
import tempfile
import unittest
from pathlib import Path

from helpers import Service, confirm_import, import_questions, question


class QuestionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.service = Service(Path(self.temporary.name))

    def tearDown(self):
        self.temporary.cleanup()

    def test_idempotency_sources_conflicts_and_persistence(self):
        records = [question(1), question(2)]
        first = import_questions(self.service, self.temporary.name, records)
        self.assertEqual(first["imported"], 2)
        second = import_questions(self.service, self.temporary.name, records)
        self.assertEqual(second["imported"], 0)
        self.assertEqual(second["duplicates"], 2)
        conflict = question(1, answer="B", answer_type="institution", answer_version="v2")
        third = import_questions(self.service, self.temporary.name, [conflict], name="conflict.json", source_name="另一机构", source_ref="local:conflict")
        self.assertEqual(third["new_answers"], 1)
        reopened = Service(Path(self.temporary.name))
        found = reopened.search_questions({"query": "样例题 1"})
        self.assertEqual(found["total"], 1)
        item = found["questions"][0]
        self.assertTrue(item["has_answer_conflicts"])
        self.assertEqual(len(item["answers"]), 2)
        self.assertEqual(len(item["sources"]), 2)
        self.assertEqual(item["origin"], "simulated")

    def test_unknown_and_ai_answers_are_not_verified(self):
        import_questions(self.service, self.temporary.name, [
            question(1, answer_type="ai", answer="A"),
            question(2, answer_type="unknown", answer=[]),
        ])
        items = self.service.search_questions({})["questions"]
        statuses = {item["stem"]: item["answer_status"] for item in items}
        self.assertIn("ai_only", statuses.values())
        self.assertIn("unverified", statuses.values())

    def test_csv_and_markdown_import(self):
        csv_path = Path(self.temporary.name) / "questions.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=["stem", "option_a", "option_b", "answer", "answer_type", "exam_type", "taxonomy_ids", "origin"])
            writer.writeheader()
            writer.writerow({"stem": "CSV 原创题", "option_a": "甲", "option_b": "乙", "answer": "A", "answer_type": "official", "exam_type": "provincial", "taxonomy_ids": "judgment.logic", "origin": "simulated"})
        confirm_import(self.service, {"path": str(csv_path), "format": "csv", "source_name": "原创", "source_ref": "local:csv", "usage_note": "测试"})
        markdown_path = Path(self.temporary.name) / "questions.md"
        markdown_path.write_text("""# 原创题库

## sample-markdown-1
题干: Markdown 原创题哪项正确？
A. 甲
B. 乙
答案: A
解析: 测试解析
考试: national
题型: single
答案性质: official
知识点:言语理解.主旨
真实性: simulated
""", encoding="utf-8")
        confirm_import(self.service, {"path": str(markdown_path), "format": "markdown", "source_name": "原创", "source_ref": "local:md", "usage_note": "测试"})
        self.assertEqual(self.service.search_questions({})["total"], 2)

    def test_invalid_batch_rolls_back(self):
        records = [question(1), question(2, exam_type="institution")]
        with self.assertRaises(ValueError):
            import_questions(self.service, self.temporary.name, records)
        self.assertEqual(self.service.search_questions({})["total"], 0)
    def test_import_gate_answer_validation_and_similarity_index(self):
        source = Path(self.temporary.name) / "gate.json"
        source.write_text(json.dumps([question(20)], ensure_ascii=False), encoding="utf-8")
        arguments = {"path": str(source), "format": "json", "source_name": "确认测试", "source_ref": str(source), "usage_note": "测试"}
        with self.assertRaisesRegex(ValueError, "confirmed=true"):
            self.service.import_questions(arguments)
        self.assertEqual(self.service.search_questions({})["total"], 0)
        with self.assertRaisesRegex(ValueError, "令牌无效"):
            self.service.import_questions({**arguments, "preview_token": "非ASCII令牌", "confirmed": True})
        malformed = [question(21, answer="A,B"), question(22, answer="E"), question(23, question_type="judgment", options=None, answer="A,B")]
        malformed_path = Path(self.temporary.name) / "malformed.json"
        malformed_path.write_text(json.dumps(malformed, ensure_ascii=False), encoding="utf-8")
        bad_preview = self.service.preview_question_import({"path": str(malformed_path), "format": "json", "source_name": "错误答案", "usage_note": "测试"})
        self.assertFalse(bad_preview["can_import"])
        self.assertEqual(bad_preview["error_count"], 3)
        judgment = import_questions(self.service, self.temporary.name, [question(24, question_type="judgment", options=None, answer="正确")], name="judgment.json")
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 60, "question_ids": judgment["question_ids"]})
        self.service.submit_answer({"mock_id": started["mock_id"], "question_id": judgment["question_ids"][0], "answer": ["A"], "duration_seconds": 1})
        self.assertEqual(self.service.finish_mock({"mock_id": started["mock_id"]})["score"], 100)

    def test_similarity_scan_uses_one_index_and_caps_results(self):
        from unittest.mock import patch
        from contextlib import contextmanager
        original = self.service.db.transaction
        statements = []
        @contextmanager
        def traced():
            with original() as connection:
                connection.set_trace_callback(statements.append)
                yield connection
        records = [question(30, options=[{"key": key, "text": f"{key} 选项 {index}"} for key in "ABCD"]) for index in range(105)]
        with patch.object(self.service.db, "transaction", traced):
            result = import_questions(self.service, self.temporary.name, records)
        self.assertEqual(result["imported"], 105)
        self.assertEqual(len(result["similar_candidates"]), 100)
        self.assertGreater(result["similar_candidates_truncated"], 0)
        self.assertEqual(sum("SELECT id, stem, content_hash FROM questions" in statement for statement in statements), 1)
    def test_material_and_license_types_are_preview_errors(self):
        record = question(25, material_id={"bad": True})
        path = Path(self.temporary.name) / "types.json"
        path.write_text(json.dumps([record]), encoding="utf-8")
        arguments = {"path": str(path), "format": "json", "source_name": "类型测试", "usage_note": "测试", "license": ["invalid"]}
        with self.assertRaisesRegex(ValueError, "license"):
            self.service.preview_question_import(arguments)
        valid_preview = self.service.preview_question_import({**arguments, "license": "CC-BY-4.0"})
        self.assertFalse(valid_preview["can_import"])
        self.assertIn("material_id", valid_preview["errors"][0]["error"])
    def test_legacy_invalid_answer_is_preserved_but_not_scored(self):
        imported = import_questions(self.service, self.temporary.name, [question(26)])
        question_id = imported["question_ids"][0]
        with self.service.db.transaction() as connection:
            connection.execute("UPDATE answers SET answer_json = '[\"E\"]' WHERE question_id = ?", (question_id,))
        saved = self.service.search_questions({})["questions"][0]
        self.assertEqual(saved["answer_status"], "unverified")
        self.assertTrue(saved["has_invalid_answers"])
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 60, "question_ids": [question_id]})
        self.assertIn("没有可判分答案", " ".join(started["warnings"]))
        self.service.submit_answer({"mock_id": started["mock_id"], "question_id": question_id, "answer": ["A"], "duration_seconds": 1})
        finished = self.service.finish_mock({"mock_id": started["mock_id"]})
        self.assertEqual(finished["scored_count"], 0)
        self.assertIsNone(finished["score"])


if __name__ == "__main__":
    unittest.main()
