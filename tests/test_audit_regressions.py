import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import helpers
from helpers import Service, import_questions, question
from gk_coach.markdown_normalizer import normalize_markdown_file
from gk_coach.question_quality import evaluate_logic, near_duplicate_reason, parse_fraction, validate_arithmetic, validate_quality_entries
from gk_coach.questions import normalize_question
from gk_coach.util import CoachError
from test_daily_activity_history import activity, write_result
from test_question_generation import DATA_EVIDENCE, DATA_RESULT, DATA_SOURCE, write_result as write_generation


class AuditRegressionTests(unittest.TestCase):
    def test_structured_null_fields_create_incomplete_inventory_task(self):
        base = question(1)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for field in ("assets", "options", "answers", "explanation_assets"):
                with self.subTest(field=field):
                    record = dict(base)
                    record[field] = None
                    source = root / f"{field}.json"
                    source.write_text(json.dumps([record], ensure_ascii=False), encoding="utf-8")
                    service = Service(root / f"data-{field}")
                    task = service.create_model_task({"kind": "structured_normalize", "path": str(source)})
                    self.assertEqual(task["kind"], "structured_normalize")
                    self.assertTrue(task["asset_inventory_incomplete"])

    def test_other_new_priority_respects_specific_exam_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = Service(root / "data")
            import_questions(service, root, [
                question(1, exam_type="other", exam_name="目标考试"),
                question(2, exam_type="other", exam_name="目标考试"),
                question(3, exam_type="other", exam_name="另一考试"),
            ], name="other.json")
            service.configure_profile({"exam_type": "other", "exam_name": "目标考试"})
            group = next(item for item in service.get_progress({})["action_groups"] if item["task_type"] == "new_priority")
            self.assertEqual(group["available_count"], 2)
            self.assertEqual(group["unseen_count"], 2)
            self.assertEqual(group["exam_name"], "目标考试")
            mock = service.start_mock({
                "count": group["count"], "time_limit_seconds": 600, "exam_type": group["exam_type"],
                "exam_name": group["exam_name"], "selection_strategy": "smart", "allow_repeat": True,
            })
            self.assertEqual(mock["actual_count"], 2)
            self.assertEqual({item["exam_name"] for item in mock["items"]}, {"目标考试"})

    def test_daily_recompletion_synchronizes_update_and_delete(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory) / "data")
            task = service.create_daily_practice_task({"practice_type": "vocabulary", "confirmed": True})
            write_result(task, [activity("a1", "旧标签", "旧题干"), activity("a2", "待删除", "第二组材料")])
            service.complete_model_task({"task_id": task["id"]})
            write_result(task, [activity("a1", "新标签", "新题干")])
            completed = service.complete_model_task({"task_id": task["id"]})
            self.assertEqual(completed["activity_count"], 1)
            history = service.list_daily_practice_history({})
            self.assertEqual(history["total"], 1)
            self.assertEqual(history["activities"][0]["label"], "新标签")
            self.assertIn("新题干", history["activities"][0]["summary"])
            self.assertEqual(service.get_model_task_result({"task_id": task["id"]})["activities"][0]["label"], "新标签")
            service.complete_model_task({"task_id": task["id"]})
            self.assertEqual(service.list_daily_practice_history({})["total"], 1)

    def test_generation_recompletion_clears_ready_quality_state(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory) / "data")
            task = service.create_question_generation_task({"content": DATA_SOURCE, "mode": "data_analysis", "question_count": 1, "confirmed": True})
            write_generation(task, DATA_RESULT, DATA_EVIDENCE)
            self.assertEqual(service.complete_model_task({"task_id": task["id"]})["generation_outcome"], "ready")
            reason = "资料发生变化，无法继续核对原始计算依据"
            write_generation(task, f"# 资料不足\n\n{reason}\n", {
                "status": "insufficient", "reason": reason,
                "missing_information": ["原始依据"], "suggestions": ["补充资料后重新生成"],
            })
            completed = service.complete_model_task({"task_id": task["id"]})
            self.assertEqual(completed["generation_outcome"], "insufficient")
            self.assertNotIn("quality_report", completed)
            self.assertNotIn("generation_message", completed)

    def test_collection_recompletion_clears_no_questions_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "bad.json"
            source.write_text(json.dumps([question(1, answer="E")], ensure_ascii=False), encoding="utf-8")
            service = Service(root / "data")
            task = service.create_model_task({"kind": "collection_normalize", "path": str(source), "format": "json", "source_name": "隔离测试", "usage_note": "原创隔离测试"})
            results_path = Path(task["task_dir"], "source-results.json")
            source_id = json.loads(results_path.read_text(encoding="utf-8"))["sources"][0]["id"]
            Path(task["result_path"]).write_text("# 无题目\n\n该文件没有可提取题目。\n", encoding="utf-8")
            results_path.write_text(json.dumps({"sources": [{"id": source_id, "status": "no_questions", "reason": "没有题目"}]}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(service.complete_model_task({"task_id": task["id"]})["conversion_outcome"], "no_questions")
            Path(task["result_path"]).write_text(f"""## q1
题干: 补充后的原创题，哪项正确？
A. 甲
B. 乙
C. 丙
D. 丁
答案: A
解析: 隔离测试解析。
考试: national
题型: single
答案性质: ai
答案版本: 1
知识点: xingce.data.growth
真实性: simulated
来源文件: {source_id}
""", encoding="utf-8")
            results_path.write_text(json.dumps({"sources": [{"id": source_id, "status": "converted", "reason": ""}]}, ensure_ascii=False), encoding="utf-8")
            completed = service.complete_model_task({"task_id": task["id"]})
            self.assertNotIn("conversion_outcome", completed)
            self.assertEqual(len(json.loads(Path(task["task_dir"], "completed.json").read_text(encoding="utf-8"))), 1)

    def test_quality_metric_difference_and_input_boundaries(self):
        left = "2024年上半年某省规模以上工业企业利润同比增长率约为多少？"
        right = "2024年上半年某省规模以上工业企业营业收入同比增长率约为多少？"
        self.assertIsNone(near_duplicate_reason(left, right))
        source = {"kind": "source_review", "reason": "同材料不同指标分别核对原文和计算口径"}
        entries = [
            {"id": "q1", "stem": left, "generation_mode": "data_analysis", "material_id": "m1", "test_point": "利润增长率", "quality_check": source},
            {"id": "q2", "stem": right, "generation_mode": "data_analysis", "material_id": "m1", "test_point": "营业收入增长率", "quality_check": source},
        ]
        self.assertEqual(validate_quality_entries(entries)["total"], 2)
        entries[1]["stem"] = left
        entries[1]["test_point"] = "利润增长率"
        with self.assertRaisesRegex(ValueError, "近似重复"):
            validate_quality_entries(entries)
        with self.assertRaisesRegex(ValueError, "expected_value"):
            validate_arithmetic({"kind": "arithmetic", "expression": "4382.6/1.143", "expected_value": "3834.26", "rounding": {"places": 1, "mode": "half_up"}}, None, False)
        validate_arithmetic({"kind": "arithmetic", "expression": "4382.6/1.143", "expected_value": "3834.3", "rounding": {"places": 1, "mode": "half_up"}}, None, False)
        with self.assertRaisesRegex(ValueError, "指数绝对值"):
            parse_fraction("1e1000000")
        variables = {"b": [False, True], "n": [0, 1]}
        self.assertTrue(evaluate_logic({"all_different": ["b", "n"]}, {"b": True, "n": 1}, variables))
        with self.assertRaisesRegex(ValueError, "相同类型"):
            evaluate_logic({"compare": ["<", {"var": "b"}, {"var": "n"}]}, {"b": False, "n": 1}, variables)

    def test_pack_target_hash_conflict_is_actionable_and_keep_local_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = Service(root / "target")
            source = Service(root / "source")
            fixed = str(uuid.uuid4())
            import_questions(target, root, [question(1, id=fixed), question(2)], name="target.json")
            imported = import_questions(source, root, [question(2, id=fixed)], name="source.json")
            question_id = imported["question_ids"][0]
            arguments = {"question_ids": [question_id], "include_answer_ids": [], "include_taxonomy_ids": ["data.analysis"], "pack_name": "冲突回归原创包", "author": "隔离测试", "license": "CC-BY-4.0"}
            export_preview = source.preview_knowledge_pack_export(arguments)
            self.assertTrue(export_preview["can_export"], export_preview)
            output = root / "pack"
            source.export_knowledge_pack({**arguments, "output_path": str(output), "format": "directory", "preview_token": export_preview["preview_token"], "confirmed": True})
            preview = target.preview_knowledge_pack_import({"path": str(output)})
            record = next(item for item in preview["records"] if item["type"] == "question")
            self.assertTrue(record["target_content_conflict_id"])
            with self.assertRaisesRegex(ValueError, "不能直接覆盖"):
                target.import_knowledge_pack({"path": str(output), "preview_token": preview["preview_token"], "confirmed": True, "conflict_strategy": "import"})
            kept = target.import_knowledge_pack({"path": str(output), "preview_token": preview["preview_token"], "confirmed": True, "conflict_strategy": "keep_local"})
            self.assertEqual(kept["results"]["kept_local"], 1)
            self.assertEqual(target.search_questions({})["total"], 2)

    def test_profile_and_question_fields_validate_before_write(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(str(Path(directory) / "data"))
            service.configure_profile({"exam_type": "other", "exam_name": "有效名称"})
            for arguments in ({"exam_name": "   "}, {"daily_minutes": 0}, {"stage": "invalid-stage"}, {"target_year": True}):
                with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                    service.configure_profile(arguments)
            profile = service.get_profile({})["profile"]
            self.assertEqual(profile["exam_name"], "有效名称")
            self.assertEqual(profile["daily_minutes"], 60)
            self.assertEqual(profile["stage"], "foundation")
            for field in ("year", "difficulty"):
                record = question(1)
                record[field] = True
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "布尔值"):
                    normalize_question(record, {"source_name": "测试", "source_ref": "test", "usage_note": "原创测试"})

    def test_markdown_preprocessor_rejects_symlink_before_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.md"
            source.write_text("## q1", encoding="utf-8")
            with patch.object(Path, "is_symlink", return_value=True), self.assertRaisesRegex(ValueError, "符号链接"):
                normalize_markdown_file(source, root / "output")


if __name__ == "__main__":
    unittest.main()
