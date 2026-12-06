import json
import tempfile
import unittest
import uuid
from pathlib import Path

from helpers import Service, confirm_import, question


class SourceMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.service = Service(self.root / "data")

    def tearDown(self):
        self.temporary.cleanup()

    def import_source(self, name, records, **overrides):
        path = self.root / name
        path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        arguments = {"path": str(path), "format": "auto", "source_name": path.stem, "source_ref": str(path), "usage_note": "原创隔离测试"}
        arguments.update(overrides)
        return path, arguments, confirm_import(self.service, arguments)

    def test_origin_update_preserves_identity_and_requires_confirmation(self):
        path, _, _ = self.import_source("origin.json", [question(1), question(2), question(3)])
        before = {item["id"]: item["content_hash"] for item in self.service.search_questions({})["questions"]}
        arguments = {"source_ref": str(path), "origin": "genuine"}
        preview = self.service.preview_source_metadata_update(arguments)
        self.assertTrue(preview["can_update"])
        self.assertEqual(preview["counts"]["update"], 3)
        with self.assertRaisesRegex(ValueError, "confirmed"):
            self.service.update_source_metadata(arguments)
        with self.assertRaisesRegex(ValueError, "令牌"):
            self.service.update_source_metadata({**arguments, "preview_token": "invalid", "confirmed": True})
        result = self.service.update_source_metadata({**arguments, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["updated"], 3)
        saved = self.service.search_questions({})["questions"]
        self.assertTrue(all(item["origin"] == "genuine" for item in saved))
        self.assertEqual(before, {item["id"]: item["content_hash"] for item in saved})
        self.assertTrue(json.loads(path.read_text(encoding="utf-8"))[0]["origin"] == "simulated")

    def test_exam_update_preserves_history_and_original_reimport(self):
        path, arguments, imported = self.import_source("exam.json", [question(10)])
        question_id = imported["question_ids"][0]
        mock = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [question_id]})
        self.service.submit_answer({"mock_id": mock["mock_id"], "question_id": question_id, "answer": ["A"], "duration_seconds": 20})
        finished = self.service.finish_mock({"mock_id": mock["mock_id"]})
        self.assertEqual(finished["score"], 100)
        with self.service.db.read() as connection:
            snapshot_before = connection.execute("SELECT snapshot_json FROM mock_items WHERE mock_id = ?", (mock["mock_id"],)).fetchone()[0]
            old_hash = connection.execute("SELECT content_hash FROM questions WHERE id = ?", (question_id,)).fetchone()[0]
        edit = {"source_ref": str(path), "exam_type": "provincial", "exam_name": "某省公务员考试"}
        preview = self.service.preview_source_metadata_update(edit)
        self.assertTrue(preview["can_update"])
        result = self.service.update_source_metadata({**edit, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertTrue(result["history_snapshots_modified"] is False)
        saved = self.service.search_questions({"exam_type": "provincial"})
        self.assertEqual(saved["total"], 1)
        self.assertEqual(saved["questions"][0]["exam_name"], "某省公务员考试")
        self.assertNotEqual(saved["questions"][0]["content_hash"], old_hash)
        self.assertEqual(saved["questions"][0]["id"], question_id)
        self.assertEqual(self.service.search_questions({"exam_type": "national"})["total"], 0)
        with self.service.db.read() as connection:
            self.assertEqual(connection.execute("SELECT snapshot_json FROM mock_items WHERE mock_id = ?", (mock["mock_id"],)).fetchone()[0], snapshot_before)
        repeated_preview = self.service.preview_question_import(arguments)
        self.assertEqual(repeated_preview["new"], 0)
        self.assertEqual(repeated_preview["duplicates"], 1)
        repeated = self.service.import_questions({**arguments, "preview_token": repeated_preview["preview_token"], "confirmed": True})
        self.assertEqual(repeated["imported"], 0)
        self.assertEqual(repeated["duplicates"], 1)
        self.assertEqual(self.service.search_questions({})["total"], 1)
        self.assertEqual(self.service.search_questions({})["questions"][0]["exam_type"], "provincial")

    def test_shared_questions_are_skipped_and_conflicts_block(self):
        shared = question(20)
        exclusive = question(21)
        first, _, _ = self.import_source("shared-a.json", [shared, exclusive])
        self.import_source("shared-b.json", [shared])
        preview = self.service.preview_source_metadata_update({"source_ref": str(first), "origin": "genuine"})
        self.assertTrue(preview["can_update"])
        self.assertEqual(preview["counts"], {"update": 1, "shared": 1, "unchanged": 0, "conflict": 0})
        result = self.service.update_source_metadata({"source_ref": str(first), "origin": "genuine", "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["updated"], 1)
        self.assertEqual(result["shared_skipped"], 1)
        questions = self.service.search_questions({})["questions"]
        by_stem = {item["stem"]: item for item in questions}
        self.assertEqual(by_stem[shared["stem"]]["origin"], "simulated")
        self.assertEqual(by_stem[exclusive["stem"]]["origin"], "genuine")

    def test_target_hash_conflict_blocks_entire_update(self):
        national = question(30)
        provincial = question(30, exam_type="provincial")
        first, _, _ = self.import_source("conflict-a.json", [national])
        self.import_source("conflict-b.json", [provincial], cross_source_duplicate_policy="separate")
        arguments = {"source_ref": str(first), "exam_type": "provincial"}
        preview = self.service.preview_source_metadata_update(arguments)
        self.assertFalse(preview["can_update"])
        self.assertEqual(preview["counts"]["conflict"], 1)
        self.assertIsNone(preview["preview_token"])
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.service.update_source_metadata({**arguments, "preview_token": "invalid", "confirmed": True})
        self.assertEqual(self.service.search_questions({})["total"], 2)
        with self.assertRaisesRegex(ValueError, "具体考试名称"):
            self.service.preview_source_metadata_update({"source_ref": str(first), "exam_type": "other"})
        with self.assertRaisesRegex(ValueError, "同时选择"):
            self.service.preview_source_metadata_update({"source_ref": str(first), "exam_name": "军队文职"})
        with self.assertRaisesRegex(ValueError, "至少选择"):
            self.service.preview_source_metadata_update({"source_ref": str(first)})

    def test_same_uuid_real_content_change_still_conflicts_after_edit(self):
        identifier = str(uuid.uuid4())
        original = question(40, id=identifier)
        path, arguments, _ = self.import_source("uuid.json", [original])
        preview = self.service.preview_source_metadata_update({"source_ref": str(path), "exam_type": "provincial"})
        self.service.update_source_metadata({"source_ref": str(path), "exam_type": "provincial", "preview_token": preview["preview_token"], "confirmed": True})
        changed = question(40, id=identifier)
        changed["options"][0]["text"] = "实质修改后的选项"
        path.write_text(json.dumps([changed], ensure_ascii=False), encoding="utf-8")
        conflict_preview = self.service.preview_question_import(arguments)
        self.assertFalse(conflict_preview["can_import"])
        self.assertIsNone(conflict_preview["preview_token"])
        self.assertIn("不同内容", conflict_preview["errors"][-1]["error"])
        with self.assertRaisesRegex(ValueError, "预览存在错误"):
            confirm_import(self.service, arguments)

    def test_file_classification_revision_can_be_preserved_or_adopted(self):
        path, arguments, imported = self.import_source("revision.json", [question(60)])
        question_id = imported["question_ids"][0]
        revised = question(60, exam_type="other", exam_name="军队文职", origin="genuine")
        path.write_text(json.dumps([revised], ensure_ascii=False), encoding="utf-8")
        preserved_preview = self.service.preview_question_import(arguments)
        self.assertEqual(preserved_preview["duplicates"], 1)
        self.assertEqual(preserved_preview["classification_changes"][0]["action"], "preserve_local")
        preserved = self.service.import_questions({**arguments, "preview_token": preserved_preview["preview_token"], "confirmed": True})
        self.assertEqual(len(preserved["classification_preserved"]), 1)
        self.assertEqual(self.service.search_questions({})["total"], 1)
        adopted_preview = self.service.preview_question_import({**arguments, "classification_policy": "use_file"})
        self.assertEqual(adopted_preview["classification_changes"][0]["action"], "use_file")
        adopted = self.service.import_questions({**arguments, "classification_policy": "use_file", "preview_token": adopted_preview["preview_token"], "confirmed": True})
        self.assertEqual(len(adopted["classification_updated"]), 1)
        self.assertEqual(adopted["question_ids"], [question_id])
        saved = self.service.search_questions({})["questions"][0]
        self.assertEqual(saved["id"], question_id)
        self.assertEqual(saved["exam_name"], "军队文职")
        self.assertEqual(saved["origin"], "genuine")
        path.write_text(json.dumps([question(60)], ensure_ascii=False), encoding="utf-8")
        repeated_preview = self.service.preview_question_import(arguments)
        self.service.import_questions({**arguments, "preview_token": repeated_preview["preview_token"], "confirmed": True})
        self.assertEqual(self.service.search_questions({})["questions"][0]["exam_name"], "军队文职")

    def test_new_source_can_be_added_after_manual_classification(self):
        path, _, imported = self.import_source("manual.json", [question(61)])
        preview = self.service.preview_source_metadata_update({"source_ref": str(path), "exam_type": "provincial"})
        self.service.update_source_metadata({"source_ref": str(path), "exam_type": "provincial", "preview_token": preview["preview_token"], "confirmed": True})
        second = self.root / "new-source.json"
        second.write_text(json.dumps([question(61)], ensure_ascii=False), encoding="utf-8")
        imported_second = self.import_source("new-source.json", [question(61)])[2]
        self.assertEqual(imported_second["new_sources"], 1)
        self.assertEqual(imported_second["question_ids"], imported["question_ids"])
        self.assertEqual(self.service.search_questions({})["total"], 1)
        saved = self.service.search_questions({})["questions"][0]
        self.assertEqual(saved["exam_type"], "provincial")
        self.assertEqual({source["ref"] for source in saved["sources"]}, {str(path), str(second)})

    def test_cross_source_duplicate_requires_explicit_choice(self):
        identifier = str(uuid.uuid4())
        first, _, imported = self.import_source("explicit-id.json", [question(63, id=identifier)])
        manual = self.service.preview_source_metadata_update({"source_ref": str(first), "exam_type": "provincial"})
        self.service.update_source_metadata({"source_ref": str(first), "exam_type": "provincial", "preview_token": manual["preview_token"], "confirmed": True})
        second = self.root / "without-id.json"
        second.write_text(json.dumps([question(63)], ensure_ascii=False), encoding="utf-8")
        arguments = {"path": str(second), "format": "json", "source_name": "新来源", "source_ref": str(second), "usage_note": "原创隔离测试"}
        review = self.service.preview_question_import(arguments)
        self.assertFalse(review["can_import"])
        self.assertIsNone(review["preview_token"])
        self.assertEqual(len(review["cross_source_duplicates"]), 1)
        merge_preview = self.service.preview_question_import({**arguments, "cross_source_duplicate_policy": "merge"})
        self.assertTrue(merge_preview["can_import"], merge_preview)
        merged = self.service.import_questions({**arguments, "cross_source_duplicate_policy": "merge", "preview_token": merge_preview["preview_token"], "confirmed": True})
        self.assertEqual(merged["cross_source_merged"], imported["question_ids"])
        self.assertEqual(merged["new_sources"], 1)
        self.assertEqual(self.service.search_questions({})["total"], 1)
        third = self.root / "separate.json"
        third.write_text(json.dumps([question(63)], ensure_ascii=False), encoding="utf-8")
        separate_arguments = {**arguments, "path": str(third), "source_ref": str(third), "cross_source_duplicate_policy": "separate"}
        separate_preview = self.service.preview_question_import(separate_arguments)
        self.assertTrue(separate_preview["can_import"], separate_preview)
        separated = self.service.import_questions({**separate_arguments, "preview_token": separate_preview["preview_token"], "confirmed": True})
        self.assertEqual(separated["imported"], 1)
        self.assertEqual(len(separated["cross_source_separated"]), 1)
        self.assertEqual(self.service.search_questions({})["total"], 2)
        self.assertIn("内容哈希不同", separated["similar_candidates"][0]["reason"])

    def test_adopting_file_classification_checks_target_hash(self):
        first, arguments, _ = self.import_source("hash-a.json", [question(62)])
        manual = self.service.preview_source_metadata_update({"source_ref": str(first), "exam_type": "other", "exam_name": "军队文职"})
        self.service.update_source_metadata({"source_ref": str(first), "exam_type": "other", "exam_name": "军队文职", "preview_token": manual["preview_token"], "confirmed": True})
        self.import_source("hash-b.json", [question(62, id=str(uuid.uuid4()))], cross_source_duplicate_policy="separate")
        preview = self.service.preview_question_import({**arguments, "classification_policy": "use_file"})
        self.assertFalse(preview["can_import"])
        self.assertIsNone(preview["preview_token"])
        self.assertIn("冲突", preview["errors"][-1]["error"])
        self.assertEqual(self.service.search_questions({})["total"], 2)

    def test_other_exam_names_are_listed_and_filter_mock(self):
        records = [
            question(50, exam_type="other", exam_name="军队文职"),
            question(51, exam_type="other", exam_name="人民银行"),
            question(52, exam_type="other", exam_name="军队文职"),
            question(53),
        ]
        self.import_source("names.json", records)
        names = self.service.list_question_exam_names({"exam_type": "other"})
        self.assertEqual(names["names"], ["人民银行", "军队文职"])
        exact = self.service.start_mock({"count": 10, "time_limit_seconds": 600, "exam_type": "other", "exam_name": "军队文职"})
        self.assertEqual(exact["actual_count"], 2)
        self.assertTrue(all(item["exam_name"] == "军队文职" for item in exact["items"]))
        self.assertEqual(exact["filters"]["exam_name"], "军队文职")
        all_other = self.service.start_mock({"count": 10, "time_limit_seconds": 600, "exam_type": "other"})
        self.assertEqual(all_other["actual_count"], 3)
        self.service.configure_profile({"exam_type": "other", "exam_name": "军队文职"})
        profile_default = self.service.start_mock({"count": 10, "time_limit_seconds": 600})
        self.assertEqual(profile_default["actual_count"], 2)
        self.assertEqual(profile_default["filters"]["exam_name"], "军队文职")


if __name__ == "__main__":
    unittest.main()
