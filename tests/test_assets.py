import json
import struct
import tempfile
import unittest
import zlib
import threading
import urllib.error
import urllib.request
from pathlib import Path

from helpers import Service, confirm_import, import_questions, question
from dashboard import make_server
from gk_coach.assets import preserve_assets_on_rollback, read_managed_asset, store_asset_bytes
from gk_coach.markdown_normalizer import normalize_markdown_file


def png_bytes(red=0, green=0, blue=0):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    row = b"\x00" + bytes([red, green, blue]) * 2
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * 2)) + chunk(b"IEND", b"")


def image_question(index=90):
    record = question(index, taxonomy="xingce.judgment.graphic")
    record["stem"] = "原创图形推理测试：选择下一幅图"
    record["assets"] = [{"path": "images/stem.png", "alt": "题干图形"}]
    record["explanation_assets"] = [{"path": "images/c.png", "alt": "解析图形"}]
    record["options"] = [
        {"key": "A", "text": "", "assets": [{"path": "images/a.png", "alt": "选项 A 图形"}]},
        {"key": "B", "text": "文字选项"},
        {"key": "C", "text": "", "assets": [{"path": "images/c.png", "alt": "选项 C 图形"}]},
        {"key": "D", "text": "另一个文字选项"},
    ]
    return record


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.bank = self.root / "incoming"
        self.images = self.bank / "images"
        self.images.mkdir(parents=True)
        (self.images / "stem.png").write_bytes(png_bytes(10, 20, 30))
        (self.images / "a.png").write_bytes(png_bytes(40, 50, 60))
        (self.images / "c.png").write_bytes(png_bytes(70, 80, 90))
        self.service = Service(self.root / "data")

    def tearDown(self):
        self.temporary.cleanup()

    def arguments(self, path, **overrides):
        values = {
            "path": str(path), "format": "json", "source_name": "原创图片题",
            "source_ref": str(path), "usage_note": "原创测试内容",
            "license": "CC-BY-4.0", "allow_redistribution": True,
        }
        values.update(overrides)
        return values

    def test_local_images_pure_options_and_mock_snapshot(self):
        path = self.bank / "questions.json"
        path.write_text(json.dumps([image_question()], ensure_ascii=False), encoding="utf-8")
        arguments = self.arguments(path)
        preview = self.service.preview_question_import(arguments)
        self.assertTrue(preview["can_import"], preview)
        imported = self.service.import_questions({**arguments, "preview_token": preview["preview_token"], "confirmed": True})
        saved = self.service.search_questions({})["questions"][0]
        self.assertEqual(saved["options"][0]["text"], "")
        self.assertEqual(saved["options"][0]["assets"][0]["alt"], "选项 A 图形")
        self.assertNotIn("path", saved["assets"][0])
        data, mime = read_managed_asset(self.service.data_dir, saved["assets"][0]["ref"])
        self.assertEqual(mime, "image/png")
        self.assertEqual(data, png_bytes(10, 20, 30))
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        for image in self.images.iterdir():
            image.unlink()
        snapshot = started["items"][0]
        self.assertEqual(snapshot["assets"][0]["sha256"], saved["assets"][0]["sha256"])
        self.assertEqual(read_managed_asset(self.service.data_dir, snapshot["options"][0]["assets"][0]["ref"])[0], png_bytes(40, 50, 60))

    def test_image_content_changes_question_identity(self):
        records = [image_question(91), image_question(91)]
        records[1]["options"][0]["assets"][0]["path"] = "images/stem.png"
        imported = import_questions(self.service, self.bank, records, name="different-images.json")
        self.assertEqual(imported["imported"], 2)
        self.assertEqual(len(set(imported["question_ids"])), 2)

    def test_markdown_stem_material_and_option_images(self):
        markdown = self.bank / "picture.md"
        markdown.write_text("""## picture-1
题干: 观察图形规律
![题干图](images/stem.png)
材料: 一组原创图形
![材料图](images/c.png)
A. ![选项A](images/a.png)
B. 文字选项
答案: A
考试: national
知识点: xingce.judgment.graphic
真实性: simulated
答案性质: ai
""", encoding="utf-8")
        arguments = self.arguments(markdown, format="markdown")
        preview = self.service.preview_question_import(arguments)
        self.assertTrue(preview["can_import"], preview)
        confirm_import(self.service, arguments)
        saved = self.service.search_questions({})["questions"][0]
        self.assertEqual(saved["options"][0]["text"], "")
        self.assertEqual({asset["role"] for asset in saved["assets"]}, {"stem", "material"})
        self.assertEqual(saved["options"][0]["assets"][0]["role"], "option")

    def test_markdown_preprocess_preserves_relative_images(self):
        markdown = self.bank / "preprocess.md"
        markdown.write_text("""第1题 原创图形推理预处理
![题干图](images/stem.png)
A. ![选项A](images/a.png)
B. 文字选项
答案: A
解析: 预处理解析图
![解析图](images/c.png)
考试: 国考
知识点: xingce.judgment.graphic
真实性: simulated
答案性质: ai
""", encoding="utf-8")
        output = self.root / "processed"
        report = normalize_markdown_file(markdown, output)
        self.assertEqual(report["ready"], 1)
        self.assertEqual(len(list((output / "assets").glob("*.png"))), 3)
        arguments = self.arguments(output / "normalized.md", format="markdown")
        preview = self.service.preview_question_import(arguments)
        self.assertTrue(preview["can_import"], preview)
        confirm_import(self.service, arguments)
        saved = self.service.search_questions({})["questions"][0]
        self.assertEqual(saved["options"][0]["text"], "")
        self.assertEqual(len(saved["assets"]), 1)
        self.assertEqual(saved["answers"][0]["assets"][0]["role"], "explanation")

    def test_asset_http_requires_token_and_returns_real_image(self):
        imported = import_questions(self.service, self.bank, [image_question(89)], name="http-image.json")
        saved = self.service.search_questions({})["questions"][0]
        filename = saved["assets"][0]["ref"].split("/").pop()
        server = make_server(self.service.data_dir, port=0, token="image-token")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with self.assertRaises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(f"{base}/api/assets/{filename}", timeout=10)
            self.assertEqual(denied.exception.code, 401)
            request = urllib.request.Request(f"{base}/api/assets/{filename}", headers={"X-GK-Coach-Token": "image-token"})
            with urllib.request.urlopen(request, timeout=10) as response:
                self.assertEqual(response.headers["Content-Type"], "image/png")
                self.assertIn("blob:", response.headers["Content-Security-Policy"])
                self.assertEqual(response.read(), png_bytes(10, 20, 30))
            request = urllib.request.Request(f"{base}/api/assets/{'0' * 64}.png", headers={"X-GK-Coach-Token": "image-token"})
            with self.assertRaises(urllib.error.HTTPError) as missing:
                urllib.request.urlopen(request, timeout=10)
            self.assertEqual(missing.exception.code, 404)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self.assertEqual(imported["imported"], 1)

    def test_explanation_images_flow_from_markdown_to_finished_mock(self):
        source = self.bank / "explanation.md"
        source.write_text("""## explanation-pictures
题干: 解析图片测试
![题干图](images/stem.png)
A. ![选项A](images/a.png)
B. 文字选项
答案: A
解析: 先看第一幅解析图，再看第二幅解析图。
![解析步骤一](images/c.png)
![解析步骤二](images/stem.png)
考试: national
知识点: xingce.judgment.graphic
真实性: simulated
答案性质: institution
""", encoding="utf-8")
        arguments = self.arguments(source, format="markdown")
        preview = self.service.preview_question_import(arguments)
        self.assertTrue(preview["can_import"], preview)
        self.assertEqual(preview["asset_count"], 3)
        imported = confirm_import(self.service, arguments)
        saved = self.service.search_questions({})["questions"][0]
        self.assertNotIn("![", saved["answers"][0]["explanation"])
        self.assertEqual([asset["alt"] for asset in saved["answers"][0]["assets"]], ["解析步骤一", "解析步骤二"])
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        self.assertNotIn("reference_answer", started["items"][0])
        self.service.submit_answer({"mock_id": started["mock_id"], "question_id": imported["question_ids"][0], "answer": ["B"], "duration_seconds": 30})
        finished = self.service.finish_mock({"mock_id": started["mock_id"]})
        reference = finished["items"][0]["reference_answer"]
        self.assertEqual(len(reference["assets"]), 2)
        self.assertEqual(reference["assets"][0]["role"], "explanation")
        self.assertEqual(read_managed_asset(self.service.data_dir, reference["assets"][0]["ref"])[1], "image/png")

    def test_answer_versions_keep_explanation_assets_separate(self):
        record = image_question(86)
        record.pop("explanation_assets")
        record["answers"] = [
            {"answer": ["A"], "explanation": "带图版本", "answer_type": "official", "version": "1", "source_name": "来源一", "source_ref": "local:one", "assets": [{"path": "images/c.png", "alt": "仅属于版本一"}]},
            {"answer": ["A"], "explanation": "纯文字版本", "answer_type": "institution", "version": "2", "source_name": "来源二", "source_ref": "local:two"},
        ]
        import_questions(self.service, self.bank, [record], name="answer-versions.json")
        answers = self.service.search_questions({})["questions"][0]["answers"]
        self.assertEqual(answers[0]["assets"][0]["alt"], "仅属于版本一")
        self.assertNotIn("assets", answers[1])

    def test_legacy_answer_explanation_images_migrate_to_assets_and_snapshots(self):
        record = image_question(87)
        record.pop("explanation_assets")
        imported = import_questions(self.service, self.bank, [record], name="legacy-explanation.json")
        question_id = imported["question_ids"][0]
        with self.service.db.transaction() as connection:
            connection.execute("UPDATE answers SET explanation = ?, assets_json = '[]' WHERE question_id = ?", ("解析步骤\n![旧解析图](images/c.png)", question_id))
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [question_id]})
        self.service.submit_answer({"mock_id": started["mock_id"], "question_id": question_id, "answer": ["A"], "duration_seconds": 30})
        self.service.finish_mock({"mock_id": started["mock_id"]})
        with self.service.db.transaction() as connection:
            connection.execute("DELETE FROM schema_migrations")
            connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (3, '2026-12-03T00:00:00+00:00')")
        migrated = Service(self.service.data_dir)
        saved = migrated.search_questions({})["questions"][0]
        self.assertEqual(saved["answers"][0]["explanation"], "解析步骤")
        self.assertEqual(saved["answers"][0]["assets"][0]["role"], "explanation")
        mock = migrated.get_mock({"mock_id": started["mock_id"], "include_answers": True})
        self.assertEqual(mock["score"], 100)
        self.assertEqual(mock["items"][0]["reference_answer"]["answer"], ["A"])
        self.assertEqual(len(mock["items"][0]["reference_answer"]["assets"]), 1)
        with migrated.db.read() as connection:
            self.assertEqual(connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 7)

    def test_model_handoff_keeps_images_inside_task_directory(self):
        source = self.bank / "handoff.md"
        source.write_text("""## image-task
题干: 模型交接图片题
![题干图](images/stem.png)
A. ![选项A](images/a.png)
B. 文字选项
答案: A
解析: 交接解析图
![解析图](images/c.png)
考试: national
知识点: xingce.judgment.graphic
真实性: simulated
答案性质: ai
""", encoding="utf-8")
        task = self.service.create_model_task({"kind": "markdown_normalize", "path": str(source), "source_name": "图片交接", "usage_note": "原创测试"})
        Path(task["result_path"]).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        completed = self.service.complete_model_task({"task_id": task["id"]})
        converted = Path(completed["result_path"]).read_text(encoding="utf-8")
        self.assertNotIn("](images/stem.png)", converted)
        self.assertEqual(len(list((Path(task["task_dir"]) / "assets").glob("*.png"))), 3)
        preview = self.service.preview_question_import({"path": completed["result_path"], "format": "markdown", "source_name": "图片交接", "usage_note": "原创测试"})
        self.assertTrue(preview["can_import"], preview)

    def test_invalid_paths_formats_and_budget_are_preview_errors(self):
        outside = self.root / "outside.png"
        outside.write_bytes(png_bytes())
        record = image_question(92)
        record["assets"][0]["path"] = "../outside.png"
        path = self.bank / "unsafe.json"
        path.write_text(json.dumps([record], ensure_ascii=False), encoding="utf-8")
        preview = self.service.preview_question_import(self.arguments(path))
        self.assertFalse(preview["can_import"])
        self.assertIn("题库目录", preview["errors"][0]["error"])
        (self.images / "stem.png").write_bytes(b"not an image")
        record = image_question(93)
        path.write_text(json.dumps([record], ensure_ascii=False), encoding="utf-8")
        preview = self.service.preview_question_import(self.arguments(path))
        self.assertFalse(preview["can_import"])
        self.assertIn("图片内容", preview["errors"][0]["error"])
        (self.images / "stem.png").write_bytes(png_bytes())
        record = image_question(94)
        record["assets"] = [{"path": "images/stem.png"} for _ in range(21)]
        path.write_text(json.dumps([record], ensure_ascii=False), encoding="utf-8")
        preview = self.service.preview_question_import(self.arguments(path))
        self.assertFalse(preview["can_import"])
        self.assertIn("20", preview["errors"][0]["error"])

    def test_failed_database_transaction_preserves_shared_assets(self):
        existing = image_question(94)
        existing["stem"] = "已有共享图片题"
        import_questions(self.service, self.bank, [existing], name="existing-image.json")
        reference = self.service.search_questions({})["questions"][0]["assets"][0]["ref"]
        records = [image_question(95), image_question(96)]
        records[1]["id"] = records[0]["id"] = "99999999-9999-4999-8999-999999999999"
        records[1]["stem"] = "相同 UUID 的不同题目"
        with self.assertRaises(ValueError):
            import_questions(self.service, self.bank, records, name="rollback.json")
        self.assertEqual(read_managed_asset(self.service.data_dir, reference)[0], png_bytes(10, 20, 30))
        objects = self.service.data_dir / "assets" / "objects"
        self.assertEqual(len(list(objects.glob("*"))), 3)
        self.assertEqual(self.service.search_questions({})["total"], 1)

    def test_pack_round_trip_includes_question_and_option_images(self):
        imported = import_questions(self.service, self.bank, [image_question(97)], name="pack-images.json")
        answers = self.service.search_questions({})["questions"][0]["answers"]
        arguments = {
            "question_ids": imported["question_ids"], "pack_name": "原创图片题包",
            "author": "Tester", "license": "CC-BY-4.0",
            "include_answer_ids": [answer["id"] for answer in answers],
        }
        preview = self.service.preview_knowledge_pack_export(arguments)
        self.assertTrue(preview["can_export"], preview)
        self.assertEqual(preview["counts"]["assets"], 3)
        output = self.root / "picture-pack"
        self.service.export_knowledge_pack({**arguments, "output_path": str(output), "preview_token": preview["preview_token"], "confirmed": True})
        target = Service(self.root / "target")
        imported_preview = target.preview_knowledge_pack_import({"path": str(output)})
        self.assertTrue(imported_preview["can_import"], imported_preview)
        target.import_knowledge_pack({"path": str(output), "preview_token": imported_preview["preview_token"], "confirmed": True})
        saved = target.search_questions({})["questions"][0]
        self.assertEqual(read_managed_asset(target.data_dir, saved["assets"][0]["ref"])[1], "image/png")
        self.assertTrue(saved["options"][0]["assets"][0]["share_allowed"])
        self.assertEqual(saved["answers"][0]["assets"][0]["role"], "explanation")
        second_preview = target.preview_knowledge_pack_import({"path": str(output)})
        self.assertEqual(second_preview["counts"]["same"], 1, second_preview)
        target.import_knowledge_pack({"path": str(output), "preview_token": second_preview["preview_token"], "confirmed": True})
        self.assertEqual(target.search_questions({})["total"], 1)
    def test_pack_with_missing_image_is_rejected(self):
        imported = import_questions(self.service, self.bank, [image_question(88)], name="missing-pack-image.json")
        answers = self.service.search_questions({})["questions"][0]["answers"]
        arguments = {"question_ids": imported["question_ids"], "pack_name": "缺图测试包", "author": "Tester", "license": "CC-BY-4.0", "include_answer_ids": [answer["id"] for answer in answers]}
        preview = self.service.preview_knowledge_pack_export(arguments)
        output = self.root / "missing-image-pack"
        self.service.export_knowledge_pack({**arguments, "output_path": str(output), "preview_token": preview["preview_token"], "confirmed": True})
        image = next(path for path in (output / "assets").glob("*.png") if path.name != "manifest.json")
        image.unlink()
        checksums_path = output / "checksums.json"
        checksums = json.loads(checksums_path.read_text(encoding="utf-8"))
        del checksums["files"][f"assets/{image.name}"]
        checksums_path.write_text(json.dumps(checksums), encoding="utf-8")
        target = Service(self.root / "missing-target")
        imported_preview = target.preview_knowledge_pack_import({"path": str(output)})
        self.assertFalse(imported_preview["can_import"])
        self.assertTrue(any(issue["type"] == "missing_asset" for issue in imported_preview["issues"]))
    def test_concurrent_asset_creation_preserves_shared_object_on_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = png_bytes(9, 8, 7)
            barrier = threading.Barrier(8)
            written_lists = [[] for _ in range(8)]
            def store(index):
                barrier.wait(timeout=5)
                store_asset_bytes(root / "data", data, written_lists[index])
            threads = [threading.Thread(target=store, args=(index,)) for index in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=10)
            self.assertFalse(any(thread.is_alive() for thread in threads))
            self.assertEqual(sum(len(items) for items in written_lists), 1)
            target = next(items[0] for items in written_lists if items)
            for items in written_lists:
                preserve_assets_on_rollback(items)
            self.assertTrue(target.is_file())
            self.assertTrue(all(not items for items in written_lists))


if __name__ == "__main__":
    unittest.main()
