import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from helpers import Service, question
from gk_coach.assets import read_managed_asset
from gk_coach.import_staging import ImportStaging, cleanup_stale_imports
from test_assets import png_bytes


class ImportStagingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.service = Service(self.root / "data")
        self.staging = ImportStaging(self.service.data_dir)

    def tearDown(self):
        self.temporary.cleanup()

    def add_text(self, batch, path, text):
        data = text.encode("utf-8")
        return self.staging.add_file(batch, path, io.BytesIO(data), len(data))

    def test_folder_round_trip_preserves_relative_images_and_drop_sources(self):
        batch = self.staging.start("folder")["batch_id"]
        markdown = "## q1\n题干: 嵌套文件夹图片题 ![图](images/a.png)\nA. 甲\nB. 乙\n答案: A\n考试: national\n答案性质: official\n知识点: xingce.data.growth\n真实性: simulated\n"
        image = png_bytes(3, 2, 1)
        self.add_text(batch, "bank/question.md", markdown)
        self.staging.add_file(batch, "bank/images/a.png", io.BytesIO(image), len(image))
        completed = self.staging.complete(batch)
        arguments = {**completed["arguments"], "format": "auto", "source_name": "拖入文件夹", "usage_note": "原创隔离测试"}
        preview = self.service.preview_question_import(arguments)
        self.assertTrue(preview["can_import"], preview)
        result = self.service.import_questions({**arguments, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["imported"], 1)
        saved = self.service.search_questions({})["questions"][0]
        self.assertEqual(saved["sources"][0]["ref"], "drop:folder:bank/question.md")
        asset_ref = saved["assets"][0]["ref"]
        self.staging.discard(batch)
        self.assertFalse(self.staging.batch_dir(batch).exists())
        data, _ = read_managed_asset(self.service.data_dir, asset_ref)
        self.assertEqual(data, image)

    def test_multiple_files_and_invalid_inputs_are_controlled(self):
        batch = self.staging.start("files")["batch_id"]
        self.add_text(batch, "one.json", json.dumps([question(1)], ensure_ascii=False))
        self.add_text(batch, "two.jsonl", json.dumps(question(2), ensure_ascii=False))
        completed = self.staging.complete(batch)
        arguments = {**completed["arguments"], "format": "auto", "source_name": "多文件拖入", "usage_note": "原创隔离测试"}
        preview = self.service.preview_question_import(arguments)
        self.assertTrue(preview["can_import"], preview)
        result = self.service.import_questions({**arguments, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["imported"], 2)
        self.assertEqual({source["ref"] for source in self.service.list_question_sources({})["sources"]}, {"drop:file:one.json", "drop:file:two.jsonl"})
        controlled = self.staging.start("files")["batch_id"]
        self.add_text(controlled, "one.json", "[]")
        with self.assertRaisesRegex(ValueError, "不安全"):
            self.add_text(controlled, "../outside.md", "bad")
        with self.assertRaisesRegex(ValueError, "目录路径"):
            self.add_text(controlled, "nested/three.json", "[]")
        with self.assertRaisesRegex(ValueError, "文件类型"):
            self.add_text(controlled, "script.py", "print('no')")
        with self.assertRaisesRegex(ValueError, "重名"):
            self.add_text(controlled, "ONE.JSON", "[]")
        with self.assertRaisesRegex(ValueError, "50 MB"):
            self.staging.add_file(controlled, "huge.json", io.BytesIO(b""), 50 * 1024 * 1024 + 1)
        for name in ("NUL.json", "CON.md", "PRN.md", "AUX.md", "COM1.json", "LPT1.csv"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "保留名称"):
                self.add_text(controlled, name, "[]")
        with self.assertRaisesRegex(ValueError, "无效字符"):
            self.add_text(controlled, "question?.json", "[]")

    def test_document_batch_discard_and_stale_cleanup(self):
        document = self.staging.start("document")["batch_id"]
        self.add_text(document, "questions.docx", "docx")
        completed = self.staging.complete(document)
        self.assertEqual(completed["arguments"]["source_ref"], "drop:document:questions.docx")
        with self.assertRaisesRegex(ValueError, "不能继续添加"):
            self.add_text(document, "other.pdf", "pdf")
        self.staging.discard(document)
        self.staging.discard(document)
        stale = self.staging.start("files")["batch_id"]
        marker = self.staging.batch_dir(stale) / "session.json"
        old = time.time() - 100
        os.utime(marker, (old, old))
        self.assertEqual(cleanup_stale_imports(self.service.data_dir, max_age_seconds=50), 1)
        self.assertFalse(self.staging.batch_dir(stale).exists())


if __name__ == "__main__":
    unittest.main()
