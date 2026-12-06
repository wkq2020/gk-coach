import csv
import json
import tempfile
import unittest
from pathlib import Path

from helpers import Service, question
from test_assets import png_bytes


RESULT = """## structured-{format_name}
题干: {format_name} 转换原创样例题 {index}，下列哪项正确？
A. 甲
B. 乙
答案: A
解析: 仅用于软件流程测试。
考试: national
题型: single
答案性质: ai
知识点: xingce.data.growth
真实性: simulated
"""


class StructuredConversionTests(unittest.TestCase):
    def test_json_jsonl_and_csv_direct_import_contracts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, format_name in enumerate(("json", "jsonl", "csv"), 1):
                with self.subTest(format=format_name):
                    service = Service(root / f"data-{format_name}")
                    record = question(index)
                    path = root / f"questions.{format_name}"
                    if format_name == "json":
                        record["options"] = {option["key"]: option["text"] for option in record["options"]}
                        path.write_text(json.dumps({"questions": [record]}, ensure_ascii=False), encoding="utf-8")
                    elif format_name == "jsonl":
                        path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
                    else:
                        with path.open("w", encoding="utf-8-sig", newline="") as stream:
                            writer = csv.DictWriter(stream, fieldnames=["stem", "options_json", "answer", "answer_type", "explanation", "exam_type", "year", "question_type", "origin", "difficulty", "taxonomy_ids"])
                            writer.writeheader()
                            writer.writerow({
                                "stem": record["stem"], "options_json": json.dumps(record["options"], ensure_ascii=False),
                                "answer": "A", "answer_type": "ai", "explanation": record["explanation"],
                                "exam_type": "national", "year": 2026, "question_type": "single",
                                "origin": "simulated", "difficulty": 2, "taxonomy_ids": "data.analysis|xingce.data.growth",
                            })
                    arguments = {"path": str(path), "format": format_name, "source_name": f"{format_name} 测试", "source_ref": str(path), "usage_note": "原创测试"}
                    preview = service.preview_question_import(arguments)
                    self.assertTrue(preview["can_import"], preview)
                    imported = service.import_questions({**arguments, "preview_token": preview["preview_token"], "confirmed": True})
                    self.assertEqual(imported["imported"], 1)
                    saved = service.search_questions({})["questions"][0]
                    self.assertEqual(len(saved["options"]), 4)
                    self.assertEqual(saved["answers"][0]["answer"], ["A"])

    def test_structured_failures_create_format_specific_tasks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = {
                "json": json.dumps({"items": [{"question": "非标准字段", "choices": {"A": "甲"}}]}, ensure_ascii=False),
                "jsonl": json.dumps({"question": "非标准 JSONL", "choices": ["甲", "乙"]}, ensure_ascii=False) + "\n",
                "csv": "stem,option_a,option_b,answer\n非标准 CSV,甲,乙,A\n",
            }
            for index, (format_name, content) in enumerate(sources.items(), 1):
                with self.subTest(format=format_name):
                    service = Service(root / f"task-data-{format_name}")
                    source = root / f"invalid.{format_name}"
                    source.write_text(content, encoding="utf-8")
                    arguments = {"path": str(source), "format": format_name, "source_name": f"{format_name} 转换", "source_ref": str(source), "usage_note": "原创测试"}
                    preview = service.preview_question_import(arguments)
                    self.assertFalse(preview["can_import"])
                    self.assertEqual(preview["conversion_kind"], "structured_normalize")
                    task = service.create_model_task({"path": str(source), "source_name": f"{format_name} 转换", "usage_note": "原创测试", "errors": preview["errors"]})
                    self.assertEqual(task["kind"], "structured_normalize")
                    self.assertEqual(task["source_format"], format_name)
                    rules = Path(task["task_dir"], "rules.md").read_text(encoding="utf-8")
                    self.assertIn(f"{format_name.upper()} 专用映射", rules)
                    if format_name == "csv":
                        self.assertIn("options_json", rules)
                        self.assertIn("引号内逗号", rules)
                    else:
                        self.assertIn("taxonomy_ids", rules)
                    Path(task["result_path"]).write_text(RESULT.format(format_name=format_name, index=index), encoding="utf-8")
                    completed = service.complete_model_task({"task_id": task["id"]})
                    result_preview = service.preview_question_import({"path": completed["result_path"], "format": "markdown", "source_name": f"{format_name} 转换", "source_ref": str(source), "usage_note": "原创测试"})
                    self.assertTrue(result_preview["can_import"], result_preview)

    def test_json_conversion_packages_and_requires_all_images(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, color in (("stem.png", (1, 2, 3)), ("option.png", (4, 5, 6)), ("explanation.png", (7, 8, 9))):
                (root / name).write_bytes(png_bytes(*color))
            record = question(91)
            record["assets"] = [{"path": "stem.png", "alt": "题干图"}]
            record["options"][0]["assets"] = [{"path": "option.png", "alt": "选项图"}]
            record["explanation_assets"] = [{"path": "explanation.png", "alt": "解析图", "role": "explanation"}]
            source = root / "images.json"
            source.write_text(json.dumps([record], ensure_ascii=False), encoding="utf-8")
            service = Service(root / "image-data")
            task = service.create_model_task({"path": str(source), "source_name": "JSON 图片转换", "usage_note": "原创测试"})
            self.assertEqual(task["kind"], "structured_normalize")
            self.assertEqual(task["asset_occurrences"], 3)
            inventory = json.loads(Path(task["task_dir"], "source-assets.json").read_text(encoding="utf-8"))
            refs = {item["original"]: item["ref"] for item in inventory}
            result = f"""## json-image
题干: JSON 图片转换原创题
![题干图]({refs['stem.png']})
A. 甲 ![选项图]({refs['option.png']})
B. 乙
答案: A
解析: 解析文字
![解析图]({refs['explanation.png']})
考试: national
答案性质: ai
知识点: xingce.judgment.graphic
真实性: simulated
"""
            Path(task["result_path"]).write_text(result.replace(f"![解析图]({refs['explanation.png']})", ""), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing_occurrences"):
                service.complete_model_task({"task_id": task["id"]})
            Path(task["result_path"]).write_text(result, encoding="utf-8")
            completed = service.complete_model_task({"task_id": task["id"]})
            preview = service.preview_question_import({"path": completed["result_path"], "format": "markdown", "source_name": "JSON 图片转换", "source_ref": str(source), "usage_note": "原创测试"})
            self.assertTrue(preview["can_import"], preview)
            self.assertEqual(preview["asset_count"], 3)

    def test_explicit_wrong_structured_task_type_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "questions.md"
            source.write_text("## q1", encoding="utf-8")
            service = Service(root / "data")
            with self.assertRaisesRegex(ValueError, "仅支持"):
                service.create_model_task({"kind": "structured_normalize", "path": str(source)})


if __name__ == "__main__":
    unittest.main()
