import tempfile
import unittest
from pathlib import Path

from helpers import Service, answer_mock, import_questions, question


class ActionGroupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.service = Service(self.root / "data")

    def tearDown(self):
        self.temporary.cleanup()

    def make_wrong_mock(self, count, taxonomy="data.analysis"):
        imported = import_questions(self.service, self.root, [question(index, taxonomy=taxonomy) for index in range(count)], name=f"questions-{count}-{self.service.health({})['counts']['mocks']}.json")
        mock = self.service.start_mock({"count": count, "time_limit_seconds": 900, "question_ids": imported["question_ids"]})
        answer_mock(self.service, mock["mock_id"], mock["items"], ["B"] * count)
        self.service.finish_mock({"mock_id": mock["mock_id"]})
        return imported["question_ids"]

    def test_retake_group_starts_mock_and_finishes_linked_tasks(self):
        self.make_wrong_mock(3)
        progress = self.service.get_progress({})
        group = next(item for item in progress["action_groups"] if item["task_type"] == "retake")
        self.assertIn("错题", group["title"])
        self.assertNotIn("33333333", group["title"])
        self.assertEqual(group["count"], 3)
        started = self.service.start_mock({
            "count": group["count"], "time_limit_seconds": 600,
            "question_ids": group["question_ids"], "study_task_ids": group["task_ids"],
        })
        answer_mock(self.service, started["mock_id"], started["items"], ["A"] * 3)
        finished = self.service.finish_mock({"mock_id": started["mock_id"]})
        self.assertEqual(finished["completed_study_tasks"], 3)
        self.assertFalse(any(item["task_type"] == "retake" for item in self.service.get_progress({})["action_groups"]))
        with self.assertRaises(ValueError):
            self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": group["question_ids"], "study_task_ids": group["task_ids"]})

    def test_retake_groups_are_chunked_into_small_batches(self):
        self.make_wrong_mock(12)
        groups = [item for item in self.service.get_progress({})["action_groups"] if item["task_type"] == "retake"]
        self.assertEqual([group["count"] for group in groups], [10, 2])
        self.assertEqual([group["parts"] for group in groups], [2, 2])
        self.assertEqual([len(group["task_ids"]) for group in groups], [10, 2])
        self.assertTrue(all("（" in group["title"] for group in groups))

    def test_new_priority_reports_unseen_and_allows_review(self):
        imported = import_questions(self.service, self.root, [question(index) for index in range(6)])
        started = self.service.start_mock({"count": 4, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        answer_mock(self.service, started["mock_id"], started["items"], ["A"] * 4)
        self.service.finish_mock({"mock_id": started["mock_id"]})
        group = next(item for item in self.service.get_progress({})["action_groups"] if item["task_type"] == "new_priority")
        self.assertEqual(group["unseen_count"], 2)
        self.assertEqual(group["available_count"], 6)
        self.assertTrue(group["allow_repeat"])
        self.assertEqual(group["selection_strategy"], "smart")

    def test_retake_taxonomy_survives_archiving(self):
        question_ids = self.make_wrong_mock(1, taxonomy="xingce.data.growth")
        preview = self.service.preview_question_deletion({"question_ids": question_ids})
        self.service.delete_questions({"question_ids": question_ids, "preview_token": preview["preview_token"], "confirmed": True})
        group = next(item for item in self.service.get_progress({})["action_groups"] if item["task_type"] == "retake")
        self.assertEqual(group["taxonomy_id"], "xingce.data.growth")
        self.assertEqual(group["taxonomy_name"], "增长量与增长率")

    def test_hidden_retake_groups_disappear_restore_and_reject_stale_start(self):
        first_id, second_id = self.make_wrong_mock(2)
        self.service.set_wrong_question_hidden({"question_id": first_id, "hidden": True})
        progress = self.service.get_progress({})
        group = next(item for item in progress["action_groups"] if item["task_type"] == "retake")
        self.assertEqual(group["question_ids"], [second_id])
        self.assertEqual(group["count"], 1)
        with self.assertRaisesRegex(ValueError, "已隐藏错题"):
            self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [first_id], "exclude_hidden_wrong": True})
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": group["question_ids"], "study_task_ids": group["task_ids"], "exclude_hidden_wrong": True})
        self.assertEqual(started["actual_count"], 1)
        self.service.set_wrong_question_hidden({"question_id": second_id, "hidden": True})
        self.assertFalse(any(item["task_type"] == "retake" for item in self.service.get_progress({})["action_groups"]))
        self.service.set_wrong_question_hidden({"question_id": first_id, "hidden": False})
        self.service.set_wrong_question_hidden({"question_id": second_id, "hidden": False})
        restored = next(item for item in self.service.get_progress({})["action_groups"] if item["task_type"] == "retake")
        self.assertEqual(restored["count"], 2)

    def test_hidden_material_group_is_excluded_as_a_whole(self):
        records = [
            question(20, material_id="shared-hidden", material="同一材料"),
            question(21, material_id="shared-hidden", material="同一材料"),
            question(22),
        ]
        imported = import_questions(self.service, self.root, records, name="hidden-material.json")
        hidden_id, grouped_id, independent_id = imported["question_ids"]
        mock = self.service.start_mock({"count": 3, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        answer_mock(self.service, mock["mock_id"], mock["items"], ["B", "B", "B"])
        self.service.finish_mock({"mock_id": mock["mock_id"]})
        self.service.set_wrong_question_hidden({"question_id": hidden_id, "hidden": True})
        visible = self.service.list_wrong_questions({})
        self.assertEqual(visible["total"], 1)
        self.assertEqual([item["question_id"] for item in visible["questions"]], [independent_id])
        included = self.service.list_wrong_questions({"include_hidden": True})
        self.assertEqual(included["total"], 3)
        self.assertEqual(included["hidden_total"], 1)
        with self.assertRaisesRegex(ValueError, "没有历史错题"):
            self.service.create_wrong_analysis_task({"question_ids": [grouped_id], "confirmed": True})
        groups = [item for item in self.service.get_progress({})["action_groups"] if item["task_type"] == "retake"]
        self.assertEqual([question_id for group in groups for question_id in group["question_ids"]], [independent_id])
        with self.assertRaisesRegex(ValueError, "整组退出"):
            self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [grouped_id], "exclude_hidden_wrong": True})
        focused = self.service.start_mock({"count": 2, "time_limit_seconds": 600, "question_ids": [grouped_id, independent_id], "exclude_hidden_wrong": True})
        self.assertEqual([item["id"] for item in focused["items"]], [independent_id])
        self.assertIn("整组排除", focused["warnings"][-1])
        general = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [grouped_id]})
        self.assertEqual({item["id"] for item in general["items"]}, {hidden_id, grouped_id})

    def test_hidden_wrong_in_general_mock_does_not_create_new_retake_task(self):
        question_id = self.make_wrong_mock(1)[0]
        self.service.set_wrong_question_hidden({"question_id": question_id, "hidden": True})
        mock = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [question_id]})
        answer_mock(self.service, mock["mock_id"], mock["items"], ["B"])
        finished = self.service.finish_mock({"mock_id": mock["mock_id"]})
        self.assertEqual(finished["review_task_ids"], [])
        self.assertFalse(any(item["task_type"] == "retake" for item in self.service.get_progress({})["action_groups"]))
        self.service.set_wrong_question_hidden({"question_id": question_id, "hidden": False})
        restored = [item for item in self.service.get_progress({})["action_groups"] if item["task_type"] == "retake"]
        self.assertEqual(len(restored), 1)
        self.assertEqual(restored[0]["count"], 1)

    def test_abandoned_mock_does_not_complete_tasks(self):
        self.make_wrong_mock(1)
        group = next(item for item in self.service.get_progress({})["action_groups"] if item["task_type"] == "retake")
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": group["question_ids"], "study_task_ids": group["task_ids"]})
        result = self.service.finish_mock({"mock_id": started["mock_id"], "abandoned": True})
        self.assertEqual(result["completed_study_tasks"], 0)
        self.assertTrue(any(item["task_type"] == "retake" for item in self.service.get_progress({})["action_groups"]))


if __name__ == "__main__":
    unittest.main()
