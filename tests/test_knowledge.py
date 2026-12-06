import tempfile
import unittest
from datetime import date
from pathlib import Path

from helpers import Service
from gk_coach.scheduler import schedule


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.service = Service(Path(self.temporary.name))

    def tearDown(self):
        self.temporary.cleanup()

    def create_card(self):
        return self.service.save_knowledge_card({
            "concept": "增长率公式", "content": "增长量 ÷ 基期量。", "pitfalls": "不要把现期量当基期量",
            "source_name": "个人原创总结", "source_ref": "local:original:growth", "author": "测试用户",
            "license": "CC-BY-4.0", "taxonomy_ids": ["data.analysis"],
        })["card"]

    def test_revision_search_private_note_and_due_review(self):
        card = self.create_card()
        self.service.save_private_note({"card_id": card["id"], "body": "私人易错记录，不应公开"})
        found = self.service.search_knowledge({"query": "增长率"})
        self.assertEqual(found["total"], 1)
        self.assertFalse(found["private_notes_included"])
        self.assertNotIn("private_notes", found["cards"][0])
        revised = self.service.save_knowledge_card({
            "id": card["id"], "concept": "增长率公式", "content": "增长量 ÷ 基期量；注意同比与环比。",
            "pitfalls": "区分基期", "source_name": "个人原创总结", "source_ref": "local:original:growth",
            "author": "测试用户", "license": "CC-BY-4.0", "taxonomy_ids": ["data.analysis"],
        })
        self.assertEqual(revised["revision"], 2)
        due = self.service.get_due_reviews({"date": date.today().isoformat()})
        self.assertEqual(due["total"], 1)
        reviewed = self.service.submit_review({"card_id": card["id"], "rating": "good", "date": "2026-12-02"})
        self.assertEqual(reviewed["schedule"]["due_date"], "2026-12-03")
        forgotten = self.service.submit_review({"card_id": card["id"], "rating": "forgot", "date": "2026-12-03"})
        self.assertEqual(forgotten["schedule"]["state"], "learning")
        self.assertEqual(forgotten["schedule"]["repetitions"], 0)

    def test_scheduler_is_deterministic_and_forgot_resets(self):
        first = schedule(None, "good", "2026-01-01")
        self.assertEqual(first["due_date"], "2026-01-02")
        second = schedule(first, "good", "2026-01-02")
        self.assertEqual(second["interval_days"], 6)
        third = schedule(second, "easy", "2026-01-08")
        self.assertGreater(third["interval_days"], 6)
        forgotten = schedule(third, "forgot", "2026-02-01")
        self.assertEqual(forgotten["repetitions"], 0)
        self.assertEqual(forgotten["state"], "learning")
        self.assertEqual(forgotten["due_date"], "2026-02-02")


if __name__ == "__main__":
    unittest.main()
