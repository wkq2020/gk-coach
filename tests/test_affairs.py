import tempfile
import unittest
from pathlib import Path

from helpers import Service


class AffairsTests(unittest.TestCase):
    def test_versions_offline_search_and_card_conversion(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory))
            record = {
                "title": "原创示例政策摘要", "summary": "某示例部门发布示例政策。",
                "url": "https://example.gov.cn/policy/1", "publisher": "示例发布机构",
                "published_at": "2026-12-01T09:00:00+08:00", "event_at": "2026-12-01",
                "keywords": ["示例政策"], "taxonomy_ids": ["politics.policy"],
            }
            created = service.ingest_current_affairs({"records": [record]})
            affair_id = created["affair_ids"][0]
            duplicate = service.ingest_current_affairs({"records": [record]})
            self.assertEqual(duplicate["duplicates"], 1)
            updated = service.ingest_current_affairs({"records": [{**record, "id": affair_id, "summary": "某示例部门发布示例政策，并公布实施日期。"}]})
            self.assertEqual(updated["new_versions"], 1)
            second_source = service.ingest_current_affairs({"records": [{**record, "id": affair_id, "url": "https://example.cn/other-report", "publisher": "另一示例来源", "summary": "另一来源对同一示例事件的原创摘要。"}]})
            self.assertEqual(second_source["new_versions"], 1)
            found = service.search_current_affairs({"query": "示例政策"})
            self.assertEqual(found["total"], 1)
            self.assertEqual(len(found["records"][0]["versions"]), 3)
            self.assertIsNone(found["records"][0]["background_explanation"])
            card = service.affair_to_knowledge_card({
                "affair_id": affair_id, "concept": "示例政策要点", "author": "测试用户",
                "license": "CC-BY-4.0", "taxonomy_ids": ["politics.policy"],
            })
            self.assertEqual(card["source_url"], "https://example.cn/other-report")
            self.assertEqual(service.search_knowledge({"query": "示例政策"})["total"], 1)
            self.assertEqual(service.get_due_reviews({})["total"], 1)
            self.assertFalse(created["network_accessed"])

    def test_invalid_record_rolls_back_batch(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory))
            valid = {"title": "有效", "summary": "有效摘要", "url": "https://example.com/valid", "publisher": "示例"}
            invalid = {"title": "无效", "summary": "无效链接", "url": "file:///secret", "publisher": "示例"}
            with self.assertRaises(ValueError):
                service.ingest_current_affairs({"records": [valid, invalid]})
            self.assertEqual(service.search_current_affairs({})["total"], 0)


if __name__ == "__main__":
    unittest.main()
