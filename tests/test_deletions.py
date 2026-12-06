import tempfile
import unittest
from pathlib import Path

from helpers import Service, answer_mock, import_questions, question


class DeletionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.service = Service(self.root / "data")

    def tearDown(self):
        self.temporary.cleanup()

    def test_unused_question_requires_preview_and_is_physically_deleted(self):
        imported = import_questions(self.service, self.root, [question(1)])
        question_id = imported["question_ids"][0]
        preview = self.service.preview_question_deletion({"question_ids": [question_id]})
        self.assertEqual(preview["counts"]["delete"], 1)
        with self.assertRaises(ValueError):
            self.service.delete_questions({"question_ids": [question_id], "preview_token": preview["preview_token"]})
        with self.assertRaises(ValueError):
            self.service.delete_questions({"question_ids": [question_id], "preview_token": "bad", "confirmed": True})
        result = self.service.delete_questions({"question_ids": [question_id], "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["counts"]["delete"], 1)
        self.assertEqual(self.service.search_questions({})["total"], 0)
        self.assertTrue((self.root / "questions.json").is_file())
        with self.service.db.read() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 0)

    def test_used_question_is_archived_restorable_and_not_duplicated_on_reimport(self):
        imported = import_questions(self.service, self.root, [question(2)])
        question_id = imported["question_ids"][0]
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [question_id]})
        answer_mock(self.service, started["mock_id"], started["items"], ["B"])
        self.service.finish_mock({"mock_id": started["mock_id"]})
        preview = self.service.preview_question_deletion({"question_ids": [question_id]})
        self.assertEqual(preview["counts"]["archive"], 1)
        self.service.delete_questions({"question_ids": [question_id], "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(self.service.search_questions({})["total"], 0)
        self.assertEqual(self.service.search_questions({"archived_only": True})["total"], 1)
        self.assertEqual(self.service.get_mock({"mock_id": started["mock_id"]})["score"], 0)
        self.assertEqual(self.service.list_wrong_questions({})["total"], 1)
        with self.assertRaises(ValueError):
            self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [question_id]})
        reimported = import_questions(self.service, self.root, [question(2)])
        self.assertEqual(reimported["duplicates"], 1)
        self.assertEqual(self.service.search_questions({})["total"], 0)
        restored = self.service.restore_question({"question_id": question_id, "confirmed": True})
        self.assertTrue(restored["restored"])
        self.assertEqual(self.service.search_questions({})["total"], 1)
        self.assertEqual(self.service.get_mock({"mock_id": started["mock_id"]})["score"], 0)

    def test_source_delete_archives_unlinks_and_deletes_appropriately(self):
        records = [question(index) for index in (3, 4, 5)]
        imported = import_questions(self.service, self.root, records, name="shared-source.json")
        unused_id, active_mock_id, shared_id = imported["question_ids"]
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [active_mock_id]})
        self.assertEqual(started["actual_count"], 1)
        import_questions(self.service, self.root, [records[2]], name="other-source.json")
        source_ref = str(self.root / "shared-source.json")
        preview = self.service.preview_source_deletion({"source_ref": source_ref})
        actions = {record["question_id"]: record["action"] for record in preview["records"]}
        self.assertEqual(actions, {unused_id: "delete", active_mock_id: "archive", shared_id: "unlink"})
        result = self.service.delete_question_source({"source_ref": source_ref, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["counts"], {"delete": 1, "archive": 1, "unlink": 1})
        active = {item["id"]: item for item in self.service.search_questions({})["questions"]}
        self.assertEqual(set(active), {shared_id})
        sources = active[shared_id]["sources"]
        self.assertEqual([source["ref"] for source in sources], [str(self.root / "other-source.json")])
        self.assertEqual(self.service.get_mock({"mock_id": started["mock_id"]})["status"], "active")
        self.assertTrue((self.root / "shared-source.json").is_file())

    def test_notes_and_card_links_are_preserved_by_archiving(self):
        imported = import_questions(self.service, self.root, [question(6), question(7)])
        note_id, card_question_id = imported["question_ids"]
        self.service.save_private_note({"question_id": note_id, "body": "需要保留的私人批注"})
        self.service.save_knowledge_card({
            "concept": "关联题目", "content": "保留卡片关联", "source_name": "原创", "source_ref": "local:test",
            "author": "Tester", "license": "CC-BY-4.0", "question_ids": [card_question_id],
        })
        preview = self.service.preview_question_deletion({"question_ids": imported["question_ids"]})
        self.assertEqual(preview["counts"]["archive"], 2)
        result = self.service.delete_questions({"question_ids": imported["question_ids"], "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["counts"]["archive"], 2)
        with self.service.db.read() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM private_notes").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM card_question_links").fetchone()[0], 1)

    def test_source_delete_processes_more_than_preview_display_limit(self):
        imported = import_questions(self.service, self.root, [question(index) for index in range(101, 202)], name="large-source.json")
        self.assertEqual(len(imported["question_ids"]), 101)
        source_ref = str(self.root / "large-source.json")
        preview = self.service.preview_source_deletion({"source_ref": source_ref})
        self.assertEqual(len(preview["records"]), 100)
        self.assertEqual(preview["records_truncated"], 1)
        result = self.service.delete_question_source({"source_ref": source_ref, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["counts"]["delete"], 101)
        self.assertEqual(self.service.search_questions({})["total"], 0)
    def test_repeated_source_names_are_deduplicated_and_unlink_all_matching_rows(self):
        first = import_questions(self.service, self.root, [question(8)], name="duplicate-ref.json", source_name="第一名称")
        source_ref = str(Path(self.root) / "duplicate-ref.json")
        import_questions(self.service, self.root, [question(8)], name="duplicate-ref.json", source_name="第二名称")
        import_questions(self.service, self.root, [question(8)], name="other-ref.json", source_ref="local:other-ref")
        preview = self.service.preview_source_deletion({"source_ref": source_ref})
        self.assertEqual(preview["total"], 1)
        self.assertEqual(preview["records"][0]["action"], "unlink")
        result = self.service.delete_question_source({"source_ref": source_ref, "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(result["counts"], {"delete": 0, "archive": 0, "unlink": 1})
        with self.service.db.read() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM question_sources WHERE question_id = ? AND ref = ?", (first["question_ids"][0], source_ref)).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
