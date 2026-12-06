import csv
import json
import tempfile
import unittest
import uuid
from pathlib import Path

from helpers import Service, question


class QuestionCollectionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.service = Service(self.root / "data")
        self.bank = self.root / "bank"
        self.bank.mkdir()
        self.arguments = {
            "path": str(self.bank), "format": "auto", "source_name": "本地测试题库",
            "usage_note": "测试原创内容", "license": "CC-BY-4.0", "allow_redistribution": True,
        }

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, relative, records):
        path = self.bank / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".jsonl":
            path.write_text("\n".join(json.dumps(record, ensure_ascii=False) for record in records), encoding="utf-8")
        else:
            path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        return path

    def test_folder_preview_import_sources_and_idempotency(self):
        genuine = self.write("genuine/one.json", [question(1, origin="genuine")])
        self.write("two.jsonl", [question(2, origin="simulated")])
        self.write("ignored.py", [{"print": "not executed"}])
        preview = self.service.preview_question_import(self.arguments)
        self.assertTrue(preview["can_import"])
        self.assertEqual(preview["file_count"], 2)
        self.assertEqual(preview["new"], 2)
        self.assertEqual(preview["ignored_files"], ["ignored.py"])
        with self.assertRaises(ValueError):
            self.service.import_questions({**self.arguments, "preview_token": preview["preview_token"]})
        result = self.service.import_questions({**self.arguments, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["imported"], 2)
        sources = self.service.list_question_sources({})["sources"]
        self.assertEqual(len(sources), 2)
        self.assertEqual(sum(item["genuine_count"] for item in sources), 1)
        filtered = self.service.search_questions({"source_ref": str(genuine), "origin": "genuine"})
        self.assertEqual(filtered["total"], 1)
        second_preview = self.service.preview_question_import(self.arguments)
        self.assertEqual(second_preview["new"], 0)
        self.assertEqual(second_preview["duplicates"], 2)
        second = self.service.import_questions({**self.arguments, "preview_token": second_preview["preview_token"], "confirmed": True})
        self.assertEqual(second["imported"], 0)
        self.assertEqual(second["duplicates"], 2)

    def test_folder_documents_have_specific_conversion_guidance(self):
        (self.bank / "scan.pdf").write_bytes(b"pdf")
        with self.assertRaisesRegex(ValueError, "单独选择.*AI 转换"):
            self.service.preview_question_import(self.arguments)
        self.write("valid.json", [question(5)])
        preview = self.service.preview_question_import(self.arguments)
        self.assertTrue(preview["can_import"], preview)
        self.assertEqual(preview["ignored_files"], ["scan.pdf"])

    def test_explicit_mixed_file_selection_imports_atomically(self):
        json_path = self.write("first/one.json", [question(101)])
        jsonl_path = self.write("second/two.jsonl", [question(102)])
        csv_path = self.bank / "third" / "three.csv"
        csv_path.parent.mkdir(parents=True)
        record = question(103)
        with csv_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=["stem", "options_json", "answer", "answer_type", "exam_type", "taxonomy_ids", "origin"])
            writer.writeheader()
            writer.writerow({
                "stem": record["stem"], "options_json": json.dumps(record["options"], ensure_ascii=False),
                "answer": "A", "answer_type": "official", "exam_type": "national",
                "taxonomy_ids": "xingce.data.growth", "origin": "simulated",
            })
        markdown_path = self.bank / "fourth" / "four.md"
        markdown_path.parent.mkdir(parents=True)
        markdown_path.write_text("""## q4
题干: 多选文件 Markdown 原创题哪项正确？
A. 甲
B. 乙
答案: A
考试: national
题型: single
答案性质: official
知识点: xingce.data.growth
真实性: simulated
""", encoding="utf-8")
        arguments = {
            "paths": [str(json_path), str(jsonl_path), str(csv_path), str(markdown_path)],
            "format": "auto", "source_name": "混合文件选择", "usage_note": "原创隔离测试",
        }
        preview = self.service.preview_question_import(arguments)
        self.assertTrue(preview["can_import"], preview)
        self.assertTrue(preview["is_multi_file"])
        self.assertEqual({item["format"] for item in preview["files"]}, {"json", "jsonl", "csv", "markdown"})
        self.assertEqual(preview["new"], 4)
        result = self.service.import_questions({**arguments, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["imported"], 4)
        self.assertEqual(self.service.list_question_sources({})["total"], 4)
        self.assertIn("所选文件", result["message"])
        repeated = self.service.preview_question_import(arguments)
        self.assertEqual(repeated["duplicates"], 4)
        with self.assertRaisesRegex(ValueError, "普通文件"):
            self.service.preview_question_import({**arguments, "paths": [str(self.bank)]})
        document = self.bank / "document.docx"
        document.write_bytes(b"placeholder")
        with self.assertRaisesRegex(ValueError, "单独选择"):
            self.service.preview_question_import({**arguments, "paths": [str(json_path), str(document)]})
        with self.assertRaisesRegex(ValueError, "请填写"):
            self.service.preview_question_import({"path": "", "format": "auto", "source_name": "空路径", "usage_note": "测试"})
        bad_path = self.write("bad.json", [question(104, answer="E")])
        invalid = self.service.preview_question_import({**arguments, "paths": [str(json_path), str(bad_path)]})
        self.assertFalse(invalid["can_import"])
        with self.assertRaises(ValueError):
            self.service.import_questions({**arguments, "paths": [str(json_path), str(bad_path)], "preview_token": invalid["preview_token"] or "invalid", "confirmed": True})
        self.assertEqual(self.service.search_questions({})["total"], 4)

    def test_invalid_batch_and_late_conflict_roll_back_everything(self):
        self.write("bad.json", [question(1), question(2, exam_type="institution")])
        preview = self.service.preview_question_import(self.arguments)
        self.assertTrue(preview["ok"])
        self.assertFalse(preview["can_import"])
        with self.assertRaises(ValueError):
            self.service.import_questions({**self.arguments, "preview_token": preview["preview_token"] or "invalid", "confirmed": True})
        self.assertEqual(self.service.search_questions({})["total"], 0)

        duplicate_id = str(uuid.uuid4())
        self.write("bad.json", [])
        first = self.write("a.json", [question(1, id=duplicate_id)])
        self.write("b.json", [question(2, id=duplicate_id)])
        preview = self.service.preview_question_import(self.arguments)
        self.assertTrue(preview["can_import"])
        with self.assertRaises(ValueError):
            self.service.import_questions({**self.arguments, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(self.service.search_questions({})["total"], 0)
        self.assertTrue(first.is_file())


if __name__ == "__main__":
    unittest.main()
