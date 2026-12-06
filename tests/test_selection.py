import tempfile
import unittest
from pathlib import Path

from helpers import Service, answer_mock, import_questions, question


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.service = Service(self.root / "data")

    def tearDown(self):
        self.temporary.cleanup()

    def finish(self, mock, answer="A"):
        answer_mock(self.service, mock["mock_id"], mock["items"], [answer] * len(mock["items"]))
        return self.service.finish_mock({"mock_id": mock["mock_id"]})

    def start(self, ids, count, **overrides):
        arguments = {"count": count, "time_limit_seconds": 600, "question_ids": ids}
        arguments.update(overrides)
        return self.service.start_mock(arguments)

    def test_second_mock_prioritizes_remaining_unseen_then_reports_repeats(self):
        ids = import_questions(self.service, self.root, [question(index) for index in range(6)])["question_ids"]
        first = self.start(ids, 4)
        self.assertEqual(first["selection"]["selected_unseen"], 4)
        first_ids = {item["id"] for item in first["items"]}
        self.finish(first)
        second = self.start(ids, 4)
        self.assertEqual(second["selection"]["selected_unseen"], 2)
        self.assertEqual(second["selection"]["selected_repeated"], 2)
        self.assertEqual({item["id"] for item in second["items"]} - first_ids, set(ids) - first_ids)
        self.assertTrue(any("2 道已作答" in warning for warning in second["warnings"]))

    def test_strict_unseen_reduces_count_then_stops_without_repeats(self):
        ids = import_questions(self.service, self.root, [question(index) for index in range(6)])["question_ids"]
        first = self.start(ids, 4)
        self.finish(first)
        second = self.start(ids, 4, allow_repeat=False)
        self.assertEqual(second["actual_count"], 2)
        self.assertEqual(second["selection"]["selected_repeated"], 0)
        self.finish(second)
        with self.assertRaises(ValueError):
            self.start(ids, 1, allow_repeat=False)

    def test_unseen_and_wrong_review_precede_corrected_questions(self):
        ids = import_questions(self.service, self.root, [question(index) for index in range(4)])["question_ids"]
        first = self.start(ids, 4)
        answer_mock(self.service, first["mock_id"], first["items"], ["B", "A", "A", "A"])
        self.service.finish_mock({"mock_id": first["mock_id"]})
        wrong_id = first["items"][0]["id"]
        new_id = import_questions(self.service, self.root, [question(99)], name="new.json")["question_ids"][0]
        second = self.start(ids + [new_id], 2)
        self.assertEqual({item["id"] for item in second["items"]}, {new_id, wrong_id})
        self.assertEqual(second["selection"]["selected_unseen"], 1)
        self.assertEqual(second["selection"]["selected_review"], 1)

    def test_hidden_wrong_loses_priority_but_remains_in_general_pool(self):
        ids = import_questions(self.service, self.root, [question(1), question(2)])["question_ids"]
        first = self.start(ids, 2)
        answer_mock(self.service, first["mock_id"], first["items"], ["B", "B"])
        self.service.finish_mock({"mock_id": first["mock_id"]})
        self.service.set_wrong_question_hidden({"question_id": ids[0], "hidden": True})
        focused = self.start(ids, 1)
        self.assertEqual(focused["items"][0]["id"], ids[1])
        self.assertEqual(focused["selection"]["selected_review"], 1)
        self.assertEqual(focused["selection"]["selected_hidden_wrong"], 0)
        general = self.start(ids, 2)
        self.assertEqual({item["id"] for item in general["items"]}, set(ids))
        self.assertEqual(general["selection"]["selected_hidden_wrong"], 1)
        self.assertEqual(general["selection"]["selected_review"], 1)
        self.assertTrue(any("不再按错题优先" in warning for warning in general["warnings"]))

    def test_recent_window_prefers_older_finished_mock(self):
        ids = import_questions(self.service, self.root, [question(index) for index in range(4)])["question_ids"]
        first = self.start(ids[:2], 2)
        self.finish(first)
        latest = self.start(ids[2:], 2)
        self.finish(latest)
        selected = self.start(ids, 2, avoid_recent=1)
        self.assertEqual({item["id"] for item in selected["items"]}, set(ids[:2]))
        self.assertEqual(selected["selection"]["selected_recent"], 0)

    def test_material_group_is_not_split_for_repeat_policy(self):
        ids = import_questions(self.service, self.root, [question(1), question(2)])["question_ids"]
        first = self.start([ids[0]], 1)
        self.finish(first)
        with self.service.db.transaction() as connection:
            connection.execute("UPDATE questions SET material_id = 'shared-material'")
        with self.assertRaises(ValueError):
            self.start(ids, 2, allow_repeat=False)
        selected = self.start(ids, 2, allow_repeat=True)
        self.assertEqual(selected["actual_count"], 2)
        self.assertEqual(selected["selection"]["selected_unseen"], 1)
        self.assertEqual(selected["selection"]["selected_repeated"], 1)

    def test_random_strategy_is_reproducible(self):
        ids = import_questions(self.service, self.root, [question(index) for index in range(8)])["question_ids"]
        first = self.start(ids, 4, selection_strategy="random", random_seed=7)
        second = self.start(ids, 4, selection_strategy="random", random_seed=7)
        self.assertEqual([item["id"] for item in first["items"]], [item["id"] for item in second["items"]])


if __name__ == "__main__":
    unittest.main()
