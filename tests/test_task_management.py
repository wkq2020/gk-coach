import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from helpers import Service, answer_mock, import_questions, question


class TaskManagementTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.service = Service(self.root / "data")

    def tearDown(self):
        self.temporary.cleanup()

    def make_wrong(self, count=1):
        imported = import_questions(self.service, self.root, [question(index, taxonomy="xingce.data.growth") for index in range(count)], name=f"wrong-{count}.json")
        mock = self.service.start_mock({"count": count, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        answer_mock(self.service, mock["mock_id"], mock["items"], ["B"] * count)
        finished = self.service.finish_mock({"mock_id": mock["mock_id"]})
        return imported["question_ids"], finished

    def archive(self, question_ids):
        preview = self.service.preview_question_deletion({"question_ids": question_ids})
        self.service.delete_questions({"question_ids": question_ids, "preview_token": preview["preview_token"], "confirmed": True})

    def retake_group(self):
        return next(item for item in self.service.get_progress({})["action_groups"] if item["task_type"] == "retake")

    def test_deleted_question_can_convert_to_smart_practice(self):
        question_ids, original = self.make_wrong()
        self.archive(question_ids)
        group = self.retake_group()
        self.assertFalse(group["startable"])
        self.assertEqual(group["unavailable_count"], 1)
        self.assertEqual(group["unavailable_task_ids"], group["task_ids"])
        import_questions(self.service, self.root, [question(99, taxonomy="xingce.data.growth")], name="new.json")
        result = self.service.convert_study_tasks_to_practice({"task_ids": group["task_ids"], "confirmed": True})
        self.assertEqual(result["converted"], 1)
        practice = next(item for item in self.service.get_progress({})["action_groups"] if item["task_type"] == "practice")
        self.assertTrue(practice["startable"])
        self.assertEqual(practice["question_ids"], [])
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "taxonomy_id": practice["taxonomy_id"], "study_task_ids": practice["task_ids"]})
        self.assertNotEqual(started["items"][0]["id"], question_ids[0])
        answer_mock(self.service, started["mock_id"], started["items"], ["A"])
        self.service.finish_mock({"mock_id": started["mock_id"]})
        self.assertEqual(self.service.get_mock({"mock_id": original["mock_id"]})["score"], 0)
        self.assertFalse(any(item["task_type"] == "retake" for item in self.service.get_progress({})["action_groups"]))

    def test_active_retake_cannot_be_converted(self):
        self.make_wrong()
        group = self.retake_group()
        with self.assertRaises(ValueError):
            self.service.convert_study_tasks_to_practice({"task_ids": group["task_ids"], "confirmed": True})

    def test_edit_task_title_and_date_preserves_history(self):
        _, original = self.make_wrong()
        group = self.retake_group()
        target_date = (date.today() + timedelta(days=1)).isoformat()
        result = self.service.edit_study_tasks({"task_ids": group["task_ids"], "title": "周末同类复习", "task_date": target_date, "confirmed": True})
        self.assertEqual(result["updated"], 1)
        updated = self.retake_group()
        self.assertEqual(updated["title"], "周末同类复习")
        self.assertEqual(updated["task_date"], target_date)
        self.assertEqual(self.service.get_mock({"mock_id": original["mock_id"]})["score"], 0)

    def test_delete_pending_task_preserves_mock_and_attempts(self):
        _, original = self.make_wrong()
        group = self.retake_group()
        result = self.service.delete_study_tasks({"task_ids": group["task_ids"], "confirmed": True})
        self.assertEqual(result["deleted"], 1)
        self.assertFalse(any(item["task_type"] == "retake" for item in self.service.get_progress({})["action_groups"]))
        self.assertEqual(self.service.get_mock({"mock_id": original["mock_id"]})["score"], 0)
        with self.assertRaises(ValueError):
            self.service.delete_study_tasks({"task_ids": group["task_ids"], "confirmed": True})

    def test_mixed_group_only_converts_unavailable_items(self):
        question_ids, _ = self.make_wrong(2)
        self.archive(question_ids[:1])
        group = self.retake_group()
        self.assertFalse(group["startable"])
        self.assertEqual(group["unavailable_count"], 1)
        self.assertEqual(len(group["unavailable_task_ids"]), 1)
        result = self.service.convert_study_tasks_to_practice({"task_ids": group["unavailable_task_ids"], "confirmed": True})
        self.assertEqual(result["converted"], 1)
        remaining = self.retake_group()
        self.assertTrue(remaining["startable"])
        self.assertEqual(remaining["question_ids"], [question_ids[1]])
        self.service.delete_study_tasks({"task_ids": result["task_ids"], "confirmed": True})


if __name__ == "__main__":
    unittest.main()
