import tempfile
import unittest
from pathlib import Path

from helpers import Service, import_questions, question


class FavoriteTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.service = Service(self.root / "data")

    def tearDown(self):
        self.temporary.cleanup()

    def answer(self, mock_id, question_id, answer, confidence, marked=True):
        return self.service.submit_answer({
            "mock_id": mock_id, "question_id": question_id, "answer": [answer],
            "duration_seconds": 35, "confidence": confidence, "marked": marked,
        })

    def test_correct_low_confidence_can_be_saved_without_becoming_wrong(self):
        imported = import_questions(self.service, self.root, [question(1), question(2)])
        first_id, second_id = imported["question_ids"]
        started = self.service.start_mock({"count": 2, "time_limit_seconds": 900, "question_ids": imported["question_ids"]})
        self.answer(started["mock_id"], first_id, "A", 1)
        self.answer(started["mock_id"], second_id, "B", 2)
        finished = self.service.finish_mock({"mock_id": started["mock_id"]})
        self.assertEqual(finished["score"], 50)
        first_result = next(item for item in finished["items"] if item["id"] == first_id)
        self.assertEqual(first_result["attempt"]["confidence"], 1)
        self.assertTrue(first_result["attempt"]["marked"])
        self.assertFalse(first_result["is_favorite"])
        self.assertEqual(len(finished["review_task_ids"]), 1)
        self.service.set_question_favorite({"question_id": first_id, "favorite": True})
        self.service.set_question_favorite({"question_id": second_id, "favorite": True})
        self.assertEqual(self.service.list_wrong_questions({})["total"], 1)
        wrong = self.service.list_wrong_questions({})["questions"][0]
        self.assertEqual(wrong["question_id"], second_id)
        self.assertEqual(wrong["last_wrong_confidence"], 2)
        self.assertTrue(wrong["last_wrong_marked"])
        self.assertTrue(wrong["is_favorite"])
        favorites = self.service.list_favorite_questions({})
        self.assertEqual(favorites["total"], 2)
        latest = {item["id"]: item["latest_attempt"] for item in favorites["questions"]}
        self.assertTrue(latest[first_id]["is_correct"])
        self.assertEqual(latest[first_id]["confidence"], 1)
        self.assertTrue(latest[first_id]["marked"])
        favorite_mock = self.service.start_mock({"favorite_only": True, "count": 2, "time_limit_seconds": 900, "allow_repeat": True, "avoid_recent": 0})
        self.assertEqual(favorite_mock["actual_count"], 2)
        self.assertTrue(favorite_mock["filters"]["favorite_only"])
        self.assertEqual({item["id"] for item in favorite_mock["items"]}, {first_id, second_id})
        report = self.service.get_mock({"mock_id": started["mock_id"], "include_answers": True})
        self.assertTrue(all(item["is_favorite"] for item in report["items"]))

    def test_favorite_scope_is_not_limited_to_profile_exam(self):
        record = question(3, exam_type="provincial", exam_name="省考")
        imported = import_questions(self.service, self.root, [record])
        question_id = imported["question_ids"][0]
        self.service.configure_profile({"exam_type": "national"})
        self.service.set_question_favorite({"question_id": question_id, "favorite": True})
        started = self.service.start_mock({"favorite_only": True, "count": 1, "time_limit_seconds": 600})
        self.assertEqual(started["actual_count"], 1)
        self.assertEqual(started["items"][0]["exam_type"], "provincial")
        self.service.set_question_favorite({"question_id": question_id, "favorite": False})
        with self.assertRaisesRegex(ValueError, "没有符合范围"):
            self.service.start_mock({"favorite_only": True, "count": 1, "time_limit_seconds": 600})

    def test_favorite_prevents_physical_delete_and_archived_item_cannot_start(self):
        imported = import_questions(self.service, self.root, [question(4)])
        question_id = imported["question_ids"][0]
        self.service.set_question_favorite({"question_id": question_id, "favorite": True})
        preview = self.service.preview_question_deletion({"question_ids": [question_id]})
        self.assertEqual(preview["counts"]["archive"], 1)
        self.assertEqual(preview["records"][0]["favorites"], 1)
        self.service.delete_questions({"question_ids": [question_id], "preview_token": preview["preview_token"], "confirmed": True})
        favorites = self.service.list_favorite_questions({})
        self.assertEqual(favorites["total"], 1)
        self.assertEqual(favorites["available_count"], 0)
        self.assertFalse(favorites["questions"][0]["available"])
        self.assertEqual(self.service.list_favorite_questions({"include_archived": False})["total"], 0)
        with self.assertRaisesRegex(ValueError, "没有符合范围"):
            self.service.start_mock({"favorite_only": True, "count": 1, "time_limit_seconds": 600})
        self.service.restore_question({"question_id": question_id, "confirmed": True})
        self.service.set_question_favorite({"question_id": question_id, "favorite": False})
        preview = self.service.preview_question_deletion({"question_ids": [question_id]})
        self.assertEqual(preview["counts"]["delete"], 1)

    def test_favorites_and_confidence_survive_private_backup(self):
        imported = import_questions(self.service, self.root, [question(5)])
        question_id = imported["question_ids"][0]
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [question_id]})
        self.answer(started["mock_id"], question_id, "A", 1)
        self.service.finish_mock({"mock_id": started["mock_id"]})
        self.service.set_question_favorite({"question_id": question_id, "favorite": True})
        backup = self.root / "favorite-backup.json"
        self.service.export_private_backup({"output_path": str(backup), "confirmed": True})
        target = Service(self.root / "restored")
        target.restore_private_backup({"path": str(backup), "confirmation": "RESTORE"})
        favorites = target.list_favorite_questions({})
        self.assertEqual(favorites["total"], 1)
        self.assertEqual(favorites["questions"][0]["latest_attempt"]["confidence"], 1)
        self.assertTrue(favorites["questions"][0]["latest_attempt"]["marked"])

    def test_v5_database_migrates_favorites_without_losing_history(self):
        imported = import_questions(self.service, self.root, [question(6)])
        with self.service.db.transaction() as connection:
            connection.execute("DROP TABLE favorite_questions")
            connection.execute("DROP TABLE hidden_wrong_questions")
            connection.execute("DROP TABLE daily_practice_activities")
            connection.execute("DELETE FROM schema_migrations WHERE version IN (6, 7, 8)")
            connection.executemany("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)", [(version, "test") for version in range(1, 6)])
        reopened = Service(self.root / "data")
        self.assertEqual(reopened.health({})["schema_version"], 8)
        self.assertEqual(reopened.search_questions({})["total"], 1)
        result = reopened.set_question_favorite({"question_id": imported["question_ids"][0], "favorite": True})
        self.assertTrue(result["changed"])
        with self.assertRaises(ValueError):
            reopened.set_question_favorite({"question_id": imported["question_ids"][0], "favorite": "yes"})


if __name__ == "__main__":
    unittest.main()
