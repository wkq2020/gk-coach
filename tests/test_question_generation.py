import json
import tempfile
import unittest
from pathlib import Path

from helpers import Service


DATA_SOURCE = "2023年某市生产总值为100亿元。\n2024年该市生产总值为120亿元。"
DATA_RESULT = """## q1
题干: 2024年该市生产总值同比增长率是多少？
A. 10%
B. 20%
C. 25%
D. 30%
答案: B
解析: 增长率 =（120－100）÷100 = 20%。
考试: national
题型: single
答案性质: ai
答案版本: generated-v1
知识点: xingce.data.growth
真实性: simulated
材料ID: data-q1
材料: 2023年某市生产总值为100亿元。2024年该市生产总值为120亿元。
"""
DATA_EVIDENCE = {
    "status": "ready",
    "questions": [{
        "external_id": "q1", "test_point": "同比增长率计算", "source_lines": [1, 2],
        "quotes": ["2023年某市生产总值为100亿元。", "2024年该市生产总值为120亿元。"],
        "answer_rationale": "用2024年值120减2023年值100，再除以基期100，得到20%，故选B。",
    }],
}
KNOWLEDGE_SOURCE = "《史记》的作者是司马迁。\n司马迁是西汉时期史学家。"
KNOWLEDGE_RESULT = """## q1
题干: 根据资料，《史记》的作者是谁？
A. 司马光
B. 司马迁
C. 班固
D. 左丘明
答案: B
解析: 资料明确指出《史记》的作者是司马迁。
考试: national
题型: single
答案性质: ai
答案版本: generated-v1
知识点: xingce.common
真实性: simulated
"""
KNOWLEDGE_EVIDENCE = {
    "status": "ready",
    "questions": [{
        "external_id": "q1", "test_point": "《史记》作者", "source_lines": [1],
        "quotes": ["《史记》的作者是司马迁。"],
        "answer_rationale": "原文直接给出《史记》作者为司马迁，故选B。",
    }],
}


def write_result(task, markdown, evidence):
    Path(task["result_path"]).write_text(markdown, encoding="utf-8")
    Path(task["task_dir"], "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")


class QuestionGenerationTests(unittest.TestCase):
    def test_data_analysis_task_ready_and_import(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory) / "data")
            task = service.create_question_generation_task({
                "content": DATA_SOURCE, "mode": "data_analysis", "question_count": 1,
                "source_name": "原创统计资料", "usage_note": "原创隔离测试", "confirmed": True,
            })
            self.assertEqual(task["kind"], "question_generation")
            self.assertEqual(task["generation_mode"], "data_analysis")
            self.assertEqual(task["backend_model_api_calls"], 0)
            self.assertTrue(task["source"]["private"])
            self.assertIn("列式", Path(task["task_dir"], "rules.md").read_text(encoding="utf-8"))
            write_result(task, DATA_RESULT, DATA_EVIDENCE)
            completed = service.complete_model_task({"task_id": task["id"]})
            self.assertEqual(completed["generation_outcome"], "ready")
            arguments = {
                "path": completed["result_path"], "format": "markdown", "source_name": "原创统计资料",
                "source_ref": completed["source_ref"], "usage_note": "原创隔离测试",
            }
            preview = service.preview_question_import(arguments)
            self.assertTrue(preview["can_import"], preview)
            imported = service.import_questions({**arguments, "preview_token": preview["preview_token"], "confirmed": True})
            self.assertEqual(imported["imported"], 1)
            saved = service.search_questions({})["questions"][0]
            self.assertEqual(saved["origin"], "simulated")
            self.assertEqual(saved["answers"][0]["answer_type"], "ai")
            self.assertEqual(saved["material_id"], "data-q1")
            self.assertEqual(saved["sources"][0]["ref"], completed["source_ref"])
            result = service.get_model_task_result({"task_id": task["id"]})
            self.assertEqual(result["evidence"]["questions"][0]["external_id"], "q1")

    def test_knowledge_task_uses_source_and_common_taxonomy(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory) / "data")
            task = service.create_question_generation_task({
                "content": KNOWLEDGE_SOURCE, "mode": "knowledge", "subject": "history",
                "question_count": 1, "source_name": "原创文学资料", "usage_note": "原创隔离测试", "confirmed": True,
            })
            rules = Path(task["task_dir"], "rules.md").read_text(encoding="utf-8")
            self.assertIn("不得补充作者、朝代、年代", rules)
            write_result(task, KNOWLEDGE_RESULT, KNOWLEDGE_EVIDENCE)
            completed = service.complete_model_task({"task_id": task["id"]})
            self.assertEqual(completed["generation_outcome"], "ready")
            preview = service.preview_question_import({
                "path": completed["result_path"], "format": "markdown", "source_name": "原创文学资料",
                "source_ref": completed["source_ref"], "usage_note": "原创隔离测试",
            })
            self.assertTrue(preview["can_import"], preview)
            self.assertEqual(preview["new"], 1)

    def test_insufficient_source_returns_actionable_result(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory) / "data")
            task = service.create_question_generation_task({
                "content": "某指标有所增长。", "mode": "data_analysis", "question_count": 5, "confirmed": True,
            })
            reason = "缺少具体年份、数值和单位，无法形成可复核的计算题"
            write_result(task, f"# 资料不足\n\n{reason}\n", {
                "status": "insufficient", "reason": reason,
                "missing_information": ["年份、数值、单位"],
                "suggestions": ["补充至少两期的指标数值及单位，或减少题量"],
            })
            completed = service.complete_model_task({"task_id": task["id"]})
            self.assertEqual(completed["generation_outcome"], "insufficient")
            self.assertEqual(completed["generated_question_count"], 0)
            result = service.get_model_task_result({"task_id": task["id"]})
            self.assertEqual(result["generation_outcome"], "insufficient")
            self.assertIn(reason, result["content"])

    def test_invalid_results_are_rejected(self):
        cases = {
            "fabricated_quote": (DATA_RESULT, DATA_EVIDENCE, lambda text, evidence: evidence["questions"][0]["quotes"].__setitem__(0, "不存在的引文")),
            "single_character_quote": (DATA_RESULT, DATA_EVIDENCE, lambda text, evidence: evidence["questions"][0].update(quotes=["的"], source_lines=[1])),
            "quote_outside_cited_lines": (DATA_RESULT, DATA_EVIDENCE, lambda text, evidence: evidence["questions"][0].update(quotes=["2024年该市生产总值为120亿元。"], source_lines=[1])),
            "genuine_origin": (DATA_RESULT, DATA_EVIDENCE, lambda text, evidence: None),
            "official_answer": (DATA_RESULT, DATA_EVIDENCE, lambda text, evidence: None),
            "wrong_taxonomy": (DATA_RESULT, DATA_EVIDENCE, lambda text, evidence: None),
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, (name, (_, __, mutate)) in enumerate(cases.items()):
                with self.subTest(case=name):
                    service = Service(root / f"data-{index}")
                    task = service.create_question_generation_task({"content": DATA_SOURCE, "mode": "data_analysis", "question_count": 1, "confirmed": True})
                    evidence = json.loads(json.dumps(DATA_EVIDENCE, ensure_ascii=False))
                    result = DATA_RESULT
                    if name == "genuine_origin":
                        result = result.replace("真实性: simulated", "真实性: genuine")
                    elif name == "official_answer":
                        result = result.replace("答案性质: ai", "答案性质: official")
                    elif name == "wrong_taxonomy":
                        result = result.replace("知识点: xingce.data.growth", "知识点: xingce.common")
                    else:
                        mutate(result, evidence)
                    write_result(task, result, evidence)
                    with self.assertRaises(ValueError):
                        service.complete_model_task({"task_id": task["id"]})
                    self.assertEqual(service.get_model_task({"task_id": task["id"]})["status"], "pending")

    def test_completed_result_tampering_is_invalidated_and_revalidated(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory) / "data")
            task = service.create_question_generation_task({
                "content": DATA_SOURCE, "mode": "data_analysis", "question_count": 1, "confirmed": True,
            })
            write_result(task, DATA_RESULT, DATA_EVIDENCE)
            completed = service.complete_model_task({"task_id": task["id"]})
            self.assertTrue(completed["can_use_result"])
            tampered = DATA_RESULT.replace("真实性: simulated", "真实性: genuine").replace("答案性质: ai", "答案性质: official")
            write_result(task, tampered, DATA_EVIDENCE)
            current = service.get_model_task({"task_id": task["id"]})
            self.assertEqual(current["status"], "invalidated")
            self.assertFalse(current["can_use_result"])
            with self.assertRaisesRegex(ValueError, "结果已变化"):
                service.get_model_task_result({"task_id": task["id"]})
            arguments = {"path": completed["result_path"], "format": "markdown", "source_name": "隔离测试", "usage_note": "原创隔离测试"}
            preview = service.preview_question_import(arguments)
            self.assertFalse(preview["can_import"])
            self.assertIsNone(preview["preview_token"])
            with self.assertRaisesRegex(ValueError, "预览存在错误"):
                service.import_questions({**arguments, "preview_token": "invalid", "confirmed": True})
            with self.assertRaisesRegex(ValueError, "simulated|AI"):
                service.complete_model_task({"task_id": task["id"]})
            write_result(task, DATA_RESULT, DATA_EVIDENCE)
            restored = service.complete_model_task({"task_id": task["id"]})
            self.assertEqual(restored["status"], "completed")
            self.assertTrue(restored["can_use_result"])
            valid_preview = service.preview_question_import(arguments)
            self.assertTrue(valid_preview["can_import"], valid_preview)
            imported = service.import_questions({**arguments, "preview_token": valid_preview["preview_token"], "confirmed": True})
            self.assertEqual(imported["imported"], 1)
            saved = service.search_questions({})["questions"][0]
            self.assertEqual(saved["origin"], "simulated")
            self.assertEqual(saved["answers"][0]["answer_type"], "ai")

    def test_creation_requires_consent_and_valid_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory) / "data")
            with self.assertRaisesRegex(ValueError, "确认"):
                service.create_question_generation_task({"content": DATA_SOURCE, "mode": "data_analysis"})
            with self.assertRaisesRegex(ValueError, "模式"):
                service.create_question_generation_task({"content": DATA_SOURCE, "mode": "unknown", "confirmed": True})
            with self.assertRaisesRegex(ValueError, "学科"):
                service.create_question_generation_task({"content": KNOWLEDGE_SOURCE, "mode": "knowledge", "subject": "medicine", "confirmed": True})


if __name__ == "__main__":
    unittest.main()
