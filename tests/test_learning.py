import tempfile
import unittest
from pathlib import Path

from helpers import Service, answer_mock, import_questions, question


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.service = Service(Path(self.temporary.name))

    def tearDown(self):
        self.temporary.cleanup()

    def test_mock_answer_report_retest_and_restart(self):
        imported = import_questions(self.service, self.temporary.name, [question(index) for index in range(6)])
        started = self.service.start_mock({"count": 5, "time_limit_seconds": 1800, "question_ids": imported["question_ids"], "random_seed": 7})
        self.assertEqual(started["actual_count"], 5)
        self.assertNotIn("answers", started["items"][0])
        answer_mock(self.service, started["mock_id"], started["items"], ["A", "A", "A", "A", "B"])
        resumed = self.service.get_mock({"mock_id": started["mock_id"]})
        self.assertNotIn("is_correct", resumed["items"][0]["attempt"])
        finished = self.service.finish_mock({"mock_id": started["mock_id"]})
        self.assertEqual(finished["score"], 80)
        self.assertEqual(finished["scored_count"], 5)
        self.assertEqual(len(finished["review_task_ids"]), 1)
        self.assertEqual(finished["items"][-1]["reference_answer"]["answer"], ["A"])
        reopened = Service(Path(self.temporary.name))
        persisted = reopened.get_mock({"mock_id": started["mock_id"], "include_answers": True})
        self.assertEqual(persisted["score"], 80)
        retest = reopened.start_mock({
            "count": 5, "time_limit_seconds": 1800, "title": "阶段再测",
            "question_ids": [item["id"] for item in started["items"]], "retest_of": started["mock_id"], "random_seed": 7,
        })
        answer_mock(reopened, retest["mock_id"], retest["items"], ["A"] * 5)
        retest_result = reopened.finish_mock({"mock_id": retest["mock_id"]})
        self.assertEqual(retest_result["score"], 100)
        progress = reopened.get_progress({})
        self.assertEqual(progress["retest_retention_rate"], 1)
        self.assertEqual(progress["finished_mocks"], 2)

    def test_unanswered_and_shared_material(self):
        records = [question(index, material_id="material-1", material="同一段原创统计材料") for index in range(3)]
        import_questions(self.service, self.temporary.name, records)
        small = self.service.start_mock({"count": 1, "time_limit_seconds": 600})
        self.assertEqual(small["actual_count"], 3)
        self.assertIn("完整材料题组", small["warnings"][0])
        started = self.service.start_mock({"count": 2, "time_limit_seconds": 600})
        self.assertEqual(started["actual_count"], 3)
        self.assertTrue(all(item["material"] == "同一段原创统计材料" for item in started["items"]))
        answer_mock(self.service, started["mock_id"], started["items"][:1], ["A"])
        finished = self.service.finish_mock({"mock_id": started["mock_id"]})
        statuses = [item["attempt"]["status"] for item in finished["items"]]
        self.assertIn("unanswered", statuses)

    def test_weakness_threshold_repeat_errors_and_plan(self):
        imported = import_questions(self.service, self.temporary.name, [question(index, taxonomy="quantity.growth") for index in range(2)])
        for round_index in range(3):
            started = self.service.start_mock({"count": 2, "time_limit_seconds": 900, "question_ids": imported["question_ids"]})
            answer_mock(self.service, started["mock_id"], started["items"], ["B", "B"])
            self.service.finish_mock({"mock_id": started["mock_id"]})
        report = self.service.get_weakness_report({"create_plan": True})
        weak = next(item for item in report["top_weaknesses"] if item["taxonomy_id"] == "quantity.growth")
        self.assertEqual(weak["attempts"], 6)
        self.assertEqual(weak["repeat_wrong_events"], 4)
        self.assertEqual(weak["accuracy"], 0)
        self.assertTrue(weak["sample_sufficient"])
        self.assertEqual(len(weak["representative_wrong_attempts"]), 3)
        self.assertEqual(len(report["seven_day_plan"]), 7)

    def test_small_sample_is_not_weakness(self):
        imported = import_questions(self.service, self.temporary.name, [question(1, taxonomy="logic.one")])
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        answer_mock(self.service, started["mock_id"], started["items"], ["B"])
        self.service.finish_mock({"mock_id": started["mock_id"]})
        report = self.service.get_weakness_report({})
        self.assertEqual(report["top_weaknesses"], [])
        self.assertEqual(report["knowledge_points"][0]["classification"], "insufficient")
    def test_late_retry_preserves_saved_correct_answer(self):
        imported = import_questions(self.service, self.temporary.name, [question(10)])
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 60, "question_ids": imported["question_ids"]})
        arguments = {"mock_id": started["mock_id"], "question_id": imported["question_ids"][0], "answer": ["A"], "duration_seconds": 2}
        self.service.submit_answer(arguments)
        with self.service.db.transaction() as connection:
            connection.execute("UPDATE mocks SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (started["mock_id"],))
        late = self.service.submit_answer(arguments)
        self.assertFalse(late["saved"])
        self.assertTrue(late["preserved"])
        with self.service.db.read() as connection:
            attempt = connection.execute("SELECT status, is_correct FROM attempts WHERE mock_id = ?", (started["mock_id"],)).fetchone()
        self.assertEqual((attempt["status"], attempt["is_correct"]), ("answered", 1))
        self.assertEqual(self.service.finish_mock({"mock_id": started["mock_id"]})["score"], 100)
        with self.assertRaisesRegex(ValueError, "error_cause"):
            self.service.submit_answer({**arguments, "error_cause": "invalid"})

    def test_abandoned_mock_preserves_attempts_but_excludes_statistics(self):
        imported = import_questions(self.service, self.temporary.name, [question(11)])
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 60, "question_ids": imported["question_ids"]})
        self.service.submit_answer({"mock_id": started["mock_id"], "question_id": imported["question_ids"][0], "answer": ["B"], "duration_seconds": 2})
        result = self.service.finish_mock({"mock_id": started["mock_id"], "abandoned": True})
        self.assertEqual(result["status"], "abandoned")
        self.assertIsNone(result["score"])
        self.assertEqual(result["items"][0]["attempt"]["answer"], ["B"])
        self.assertEqual(result["review_task_ids"], [])
        progress = self.service.get_progress({})
        self.assertEqual(progress["finished_mocks"], 0)
        self.assertEqual(progress["abandoned_mocks"], 1)
        self.assertIsNone(progress["accuracy"])
        self.assertEqual(self.service.get_weakness_report({})["knowledge_points"], [])
        self.assertEqual(self.service.list_wrong_questions({})["total"], 0)
        self.assertEqual(self.service.get_mock({"mock_id": started["mock_id"], "include_answers": True})["status"], "abandoned")

    def test_answer_keys_are_validated_against_mock_snapshot(self):
        imported = import_questions(self.service, self.temporary.name, [question(12)])
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        arguments = {"mock_id": started["mock_id"], "question_id": imported["question_ids"][0], "duration_seconds": 1}
        with self.assertRaisesRegex(ValueError, "选项"):
            self.service.submit_answer({**arguments, "answer": ["Z"]})
        with self.assertRaisesRegex(ValueError, "题型"):
            self.service.submit_answer({**arguments, "answer": ["A", "B"]})
        with self.service.db.read() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)
        unanswered = self.service.submit_answer({**arguments, "answer": []})
        self.assertTrue(unanswered["saved"])
        self.assertEqual(unanswered["status"], "unanswered")

    def test_answer_conflicts_remain_in_mock_report(self):
        record = question(13, answers=[
            {"answer": ["A"], "answer_type": "official", "version": "official-v1", "explanation": "官方版本", "source_name": "官方来源", "source_ref": "source:official"},
            {"answer": ["B"], "answer_type": "institution", "version": "institution-v2", "explanation": "机构版本", "source_name": "机构来源", "source_ref": "source:institution"},
        ])
        imported = import_questions(self.service, self.temporary.name, [record])
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        answer_mock(self.service, started["mock_id"], started["items"], ["A"])
        finished = self.service.finish_mock({"mock_id": started["mock_id"]})
        item = finished["items"][0]
        self.assertEqual(item["reference_answer"]["answer"], ["A"])
        self.assertEqual(len(item["all_answer_versions"]), 2)
        self.assertEqual({tuple(answer["answer"]) for answer in item["all_answer_versions"]}, {("A",), ("B",)})

    def test_read_only_diagnosis_does_not_acquire_write_transaction(self):
        from unittest.mock import patch
        with patch.object(self.service.db, "transaction", side_effect=AssertionError("不应开启写事务")):
            report = self.service.get_weakness_report({"create_plan": False})
        self.assertTrue(report["ok"])


if __name__ == "__main__":
    unittest.main()
