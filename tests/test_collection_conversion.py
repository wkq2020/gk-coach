import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, Service, question
from test_assets import png_bytes


def converted_question(source_id, suffix, image=None):
    picture = f"\n![来源图]({image})" if image else ""
    return f"""## batch-{source_id}-{suffix}
来源文件: {source_id}
题干: 批量转换原创题 {source_id} {suffix}，下列哪项正确？{picture}
A. 甲
B. 乙
答案: A
解析: 仅用于批量任务契约测试。
考试: national
题型: single
答案性质: ai
知识点: xingce.data.growth
真实性: simulated
"""


def set_outcomes(task, outcomes):
    Path(task["source_results_path"]).write_text(json.dumps({"sources": outcomes}, ensure_ascii=False), encoding="utf-8")


class CollectionConversionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.service = Service(self.root / "data")
        self.bank = self.root / "bank"
        self.bank.mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def test_folder_failed_files_keep_sources_images_and_exclude_valid_file(self):
        nested = self.bank / "nested"
        nested.mkdir()
        images = self.bank / "images"
        images.mkdir()
        images.joinpath("picture.png").write_bytes(png_bytes(9, 8, 7))
        markdown = "# 自由格式\n第一题 题干\n![原图](../images/picture.png)\nA. 甲\nB. 乙\n"
        bad_markdown = nested / "same.md"
        bad_markdown.write_text(markdown, encoding="utf-8")
        bad_json = self.bank / "broken.json"
        bad_json.write_text(json.dumps([{"question": "非标准字段", "choices": ["甲", "乙"]}], ensure_ascii=False), encoding="utf-8")
        valid = self.bank / "valid.json"
        valid.write_text(json.dumps([question(800)], ensure_ascii=False), encoding="utf-8")
        arguments = {"path": str(self.bank), "format": "auto", "source_name": "批量文件夹", "usage_note": "原创隔离测试"}
        preview = self.service.preview_question_import(arguments)
        self.assertFalse(preview["can_import"])
        self.assertEqual(preview["conversion_kind"], "collection_normalize")
        self.assertEqual(set(preview["conversion_paths"]), {str(bad_markdown), str(bad_json)})
        self.assertNotIn(str(valid), preview["conversion_paths"])
        task = self.service.create_model_task({**arguments, "kind": "collection_normalize", "errors": preview["errors"], "conversion_paths": preview["conversion_paths"]})
        self.assertEqual(task["source_count"], 2)
        self.assertEqual(len(list(Path(task["task_dir"]).glob("sources/*"))), 2)
        self.assertEqual({item["source_format"] for item in task["chunks"]}, {"markdown", "json"})
        self.assertTrue(all(item.get("source_id") for item in task["chunks"]))
        self.assertEqual(bad_markdown.read_text(encoding="utf-8"), markdown)
        ids = {Path(item["original_path"]): item["id"] for item in task["sources"]}
        inventory = json.loads(Path(task["task_dir"], "source-assets.json").read_text(encoding="utf-8"))
        self.assertEqual(inventory[0]["source_id"], ids[bad_markdown])
        image = inventory[0]["ref"]
        Path(task["result_path"]).write_text(
            converted_question(ids[bad_markdown], "md", image) + "\n" + converted_question(ids[bad_json], "json"),
            encoding="utf-8",
        )
        set_outcomes(task, [{"id": source_id, "status": "converted", "reason": ""} for source_id in ids.values()])
        completed_process = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "model_handoff.py"), "complete", "--task-dir", task["task_dir"]],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(completed_process.returncode, 0, completed_process.stdout + completed_process.stderr)
        completed = json.loads(completed_process.stdout)
        self.assertEqual(completed["import_format"], "json")
        self.assertEqual(completed["conversion_summary"], {"source_count": 2, "converted_sources": 2, "empty_sources": 0, "question_count": 2})
        result_arguments = {"path": completed["import_path"], "format": "json", "source_name": "批量文件夹", "source_ref": str(self.bank), "usage_note": "原创隔离测试"}
        result_preview = self.service.preview_question_import(result_arguments)
        self.assertTrue(result_preview["can_import"], result_preview)
        self.assertEqual(result_preview["new"], 2)
        self.assertEqual(result_preview["asset_count"], 1)
        imported = self.service.import_questions({**result_arguments, "preview_token": result_preview["preview_token"], "confirmed": True})
        self.assertEqual(imported["imported"], 2)
        refs = {source["ref"] for source in self.service.list_question_sources({})["sources"]}
        self.assertEqual(refs, {str(bad_markdown), str(bad_json)})
        self.assertNotIn(str(valid), refs)
        saved = self.service.search_questions({"source_ref": str(bad_markdown)})["questions"][0]
        self.assertEqual(saved["assets"][0]["ref"], image)

    def test_explicit_files_support_custom_drop_references_and_same_names(self):
        first = self.bank / "a" / "same.md"
        second = self.bank / "b" / "same.md"
        first.parent.mkdir()
        second.parent.mkdir()
        first.write_text("自由格式甲", encoding="utf-8")
        second.write_text("自由格式乙", encoding="utf-8")
        source_map = {str(first.resolve()): "drop:folder:a/same.md", str(second.resolve()): "drop:folder:b/same.md"}
        arguments = {"paths": [str(first), str(second)], "format": "auto", "source_ref_map": source_map, "source_name": "同名文件", "usage_note": "原创隔离测试"}
        task = self.service.create_model_task({**arguments, "kind": "collection_normalize", "errors": []})
        self.assertEqual([item["snapshot"] for item in task["sources"]], ["sources/source-001.md", "sources/source-002.md"])
        self.assertEqual({item["source_ref"] for item in task["sources"]}, set(source_map.values()))
        first_id, second_id = [item["id"] for item in task["sources"]]
        Path(task["result_path"]).write_text(converted_question(first_id, "a") + converted_question(second_id, "b"), encoding="utf-8")
        set_outcomes(task, [{"id": first_id, "status": "converted"}, {"id": second_id, "status": "converted"}])
        completed = self.service.complete_model_task({"task_id": task["id"]})
        records = json.loads(Path(completed["import_path"]).read_text(encoding="utf-8"))
        self.assertEqual({record["source_ref"] for record in records}, set(source_map.values()))

    def test_source_coverage_and_no_question_outcomes_are_enforced(self):
        first = self.bank / "one.md"
        second = self.bank / "two.md"
        first.write_text("自由文本甲", encoding="utf-8")
        second.write_text("自由文本乙", encoding="utf-8")
        task = self.service.create_model_task({"paths": [str(first), str(second)], "format": "auto", "kind": "collection_normalize", "source_name": "覆盖测试", "usage_note": "原创测试"})
        first_id, second_id = [item["id"] for item in task["sources"]]
        Path(task["result_path"]).write_text(converted_question(first_id, "one"), encoding="utf-8")
        set_outcomes(task, [{"id": first_id, "status": "converted"}])
        with self.assertRaisesRegex(ValueError, "全部来源"):
            self.service.complete_model_task({"task_id": task["id"]})
        set_outcomes(task, [{"id": first_id, "status": "converted"}, {"id": second_id, "status": "converted"}])
        with self.assertRaisesRegex(ValueError, "没有对应题目"):
            self.service.complete_model_task({"task_id": task["id"]})
        set_outcomes(task, [{"id": first_id, "status": "converted"}, {"id": second_id, "status": "no_questions", "reason": ""}])
        with self.assertRaisesRegex(ValueError, "非空原因"):
            self.service.complete_model_task({"task_id": task["id"]})
        set_outcomes(task, [{"id": first_id, "status": "converted"}, {"id": second_id, "status": "no_questions", "reason": "原文件只有说明文字"}])
        Path(task["result_path"]).write_text(converted_question("source-999", "bad"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "来源文件"):
            self.service.complete_model_task({"task_id": task["id"]})
        Path(task["result_path"]).write_text(converted_question(first_id, "one"), encoding="utf-8")
        completed = self.service.complete_model_task({"task_id": task["id"]})
        self.assertEqual(completed["conversion_summary"]["empty_sources"], 1)

    def test_all_empty_sources_complete_without_import_action(self):
        source = self.bank / "empty.md"
        source.write_text("只有说明，没有题目", encoding="utf-8")
        task = self.service.create_model_task({"paths": [str(source)], "format": "auto", "kind": "collection_normalize", "source_name": "空文件", "usage_note": "原创测试"})
        source_id = task["sources"][0]["id"]
        Path(task["result_path"]).write_text("# 没有题目\n", encoding="utf-8")
        set_outcomes(task, [{"id": source_id, "status": "no_questions", "reason": "没有题干或选项"}])
        completed = self.service.complete_model_task({"task_id": task["id"]})
        self.assertEqual(completed["conversion_outcome"], "no_questions")
        self.assertEqual(json.loads(Path(completed["import_path"]).read_text(encoding="utf-8")), [])

    def test_images_cannot_move_between_sources_and_snapshots_are_immutable(self):
        for name, color in (("one.png", (1, 2, 3)), ("two.png", (4, 5, 6))):
            self.bank.joinpath(name).write_bytes(png_bytes(*color))
        first = self.bank / "one.md"
        second = self.bank / "two.md"
        first.write_text("# 甲\n![甲](one.png)", encoding="utf-8")
        second.write_text("# 乙\n![乙](two.png)", encoding="utf-8")
        task = self.service.create_model_task({"path": str(self.bank), "format": "auto", "kind": "collection_normalize", "source_name": "图片边界", "usage_note": "原创测试"})
        first_id, second_id = [item["id"] for item in task["sources"]]
        inventory = json.loads(Path(task["task_dir"], "source-assets.json").read_text(encoding="utf-8"))
        refs = {item["source_id"]: item["ref"] for item in inventory}
        Path(task["result_path"]).write_text(converted_question(first_id, "one", refs[second_id]) + converted_question(second_id, "two", refs[first_id]), encoding="utf-8")
        set_outcomes(task, [{"id": first_id, "status": "converted"}, {"id": second_id, "status": "converted"}])
        with self.assertRaisesRegex(ValueError, "跨来源文件"):
            self.service.complete_model_task({"task_id": task["id"]})
        Path(task["result_path"]).write_text(converted_question(first_id, "one", refs[first_id]) + converted_question(second_id, "two", refs[second_id]), encoding="utf-8")
        Path(task["task_dir"], task["sources"][0]["snapshot"]).write_text("被修改", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "发生变化"):
            self.service.complete_model_task({"task_id": task["id"]})

    def test_no_questions_snapshot_is_checked_before_completion(self):
        first = self.bank / "one.md"
        second = self.bank / "two.md"
        first.write_text("自由文本甲", encoding="utf-8")
        second.write_text("自由文本乙", encoding="utf-8")
        task = self.service.create_model_task({"paths": [str(first), str(second)], "format": "auto", "kind": "collection_normalize", "source_name": "快照测试", "usage_note": "原创测试"})
        self.assertTrue(task["ok"])
        first_id, second_id = [item["id"] for item in task["sources"]]
        Path(task["result_path"]).write_text(converted_question(first_id, "one"), encoding="utf-8")
        set_outcomes(task, [{"id": first_id, "status": "converted"}, {"id": second_id, "status": "no_questions", "reason": "原文件只有说明文字"}])
        Path(task["task_dir"], task["sources"][1]["snapshot"]).write_text("创建后篡改", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "发生变化"):
            self.service.complete_model_task({"task_id": task["id"]})

    def test_asset_inventory_is_anchored_at_creation(self):
        for name, color in (("one.png", (1, 2, 3)), ("two.png", (4, 5, 6))):
            self.bank.joinpath(name).write_bytes(png_bytes(*color))
        first = self.bank / "one.md"
        second = self.bank / "two.md"
        first.write_text("# 甲\n![甲](one.png)", encoding="utf-8")
        second.write_text("# 乙\n![乙](two.png)", encoding="utf-8")
        task = self.service.create_model_task({"path": str(self.bank), "format": "auto", "kind": "collection_normalize", "source_name": "图片锚点", "usage_note": "原创测试"})
        first_id, second_id = [item["id"] for item in task["sources"]]
        inventory_path = Path(task["task_dir"], "source-assets.json")
        inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
        refs = {item["source_id"]: item["ref"] for item in inventory}
        Path(task["result_path"]).write_text(converted_question(first_id, "one", refs[second_id]) + converted_question(second_id, "two", refs[first_id]), encoding="utf-8")
        set_outcomes(task, [{"id": first_id, "status": "converted"}, {"id": second_id, "status": "converted"}])
        for item in inventory:
            item["source_id"] = second_id if item["source_id"] == first_id else first_id
        inventory_path.write_text(json.dumps(inventory, ensure_ascii=False), encoding="utf-8")
        contract_path = Path(task["task_dir"], "result-contract.json")
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        contract["required_asset_occurrences_by_source"] = {item["source_id"]: {item["sha256"]: 1} for item in inventory}
        contract_path.write_text(json.dumps(contract, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "来源图片清单在任务创建后发生变化"):
            self.service.complete_model_task({"task_id": task["id"]})
        manifest_path = Path(task["task_dir"], "manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key in ("asset_inventory_sha256", "source_asset_occurrences", "asset_occurrences_by_source"):
            manifest.pop(key, None)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "缺少创建时图片锚点"):
            self.service.complete_model_task({"task_id": task["id"]})

    def test_batch_sources_above_old_limit_and_result_contract_are_accepted(self):
        first = self.bank / "first-large.md"
        second = self.bank / "second-large.md"
        first.write_text("free text line\n" * 100000, encoding="utf-8")
        second.write_text("free text line\n" * 100000, encoding="utf-8")
        self.assertGreater(first.stat().st_size + second.stat().st_size, 2 * 1024 * 1024)
        task = self.service.create_model_task({"paths": [str(first), str(second)], "format": "auto", "kind": "collection_normalize", "source_name": "二十兆批量", "usage_note": "原创测试"})
        self.assertEqual(task["source_count"], 2)
        contract = json.loads(Path(task["task_dir"], "result-contract.json").read_text(encoding="utf-8"))
        self.assertEqual(contract["max_result_bytes"], 50 * 1024 * 1024)

    def test_batch_result_above_five_mb_completes_and_previews(self):
        source = self.bank / "large-result.md"
        source.write_text("自由格式原文", encoding="utf-8")
        task = self.service.create_model_task({"paths": [str(source)], "format": "auto", "kind": "collection_normalize", "source_name": "大结果", "usage_note": "原创测试"})
        source_id = task["sources"][0]["id"]
        explanation = "x" * 45000
        blocks = []
        for index in range(120):
            block = converted_question(source_id, f"large-{index}").replace("解析: 仅用于批量任务契约测试。", f"解析: {explanation}")
            blocks.append(block)
        result = "\n".join(blocks)
        self.assertGreater(len(result.encode("utf-8")), 5 * 1024 * 1024)
        Path(task["result_path"]).write_text(result, encoding="utf-8")
        set_outcomes(task, [{"id": source_id, "status": "converted", "reason": ""}])
        completed = self.service.complete_model_task({"task_id": task["id"]})
        self.assertGreater(Path(completed["import_path"]).stat().st_size, 5 * 1024 * 1024)
        self.assertLess(Path(completed["import_path"]).stat().st_size, 50 * 1024 * 1024)
        preview = self.service.preview_question_import({"path": completed["import_path"], "format": "json", "source_name": "大结果", "source_ref": str(source), "usage_note": "原创测试"})
        self.assertTrue(preview["can_import"], preview)
        self.assertEqual(preview["record_count"], 120)
        content = self.service.get_model_task_result({"task_id": task["id"]})
        self.assertGreater(len(content["content"].encode("utf-8")), 5 * 1024 * 1024)

    def test_selection_scope_and_total_source_size_are_bounded(self):
        outside = self.root / "outside.md"
        outside.write_text("外部", encoding="utf-8")
        inside = self.bank / "inside.md"
        inside.write_text("内部", encoding="utf-8")
        arguments = {"path": str(self.bank), "format": "auto", "kind": "collection_normalize", "source_name": "边界", "usage_note": "原创测试", "conversion_paths": [str(outside)]}
        with self.assertRaisesRegex(ValueError, "明确选择"):
            self.service.create_model_task(arguments)
        large_arguments = {"paths": [str(inside), str(outside)], "format": "auto", "kind": "collection_normalize", "source_name": "大小", "usage_note": "原创测试"}
        inside.write_bytes(b"1" * (10 * 1024 * 1024 + 100))
        outside.write_bytes(b"2" * (10 * 1024 * 1024 + 100))
        with self.assertRaisesRegex(ValueError, "合计不得超过 20 MB"):
            self.service.create_model_task(large_arguments)
        self.assertFalse(list((self.root / "data" / "model-tasks").iterdir()))
        document = self.bank / "one.docx"
        document.write_bytes(b"doc")
        with self.assertRaisesRegex(ValueError, "单独"):
            self.service.create_model_task({"paths": [str(inside), str(document)], "format": "auto", "kind": "collection_normalize", "source_name": "文档边界", "usage_note": "原创测试"})


if __name__ == "__main__":
    unittest.main()
