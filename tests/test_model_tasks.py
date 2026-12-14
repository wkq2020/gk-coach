import base64
import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from helpers import ROOT, Service
from gk_coach.model_tasks import make_chunks
from test_assets import png_bytes


def markdown_with_images(stem_image, explanation_image):
    return f"""## q1
题干: 图片转换测试
![题干图]({stem_image})
A. 甲
B. 乙
答案: B
解析: 解析附图
![解析图]({explanation_image})
考试: national
知识点: xingce.judgment.graphic
真实性: simulated
答案性质: ai
"""


class ModelTaskTests(unittest.TestCase):
    def test_reusable_task_lifecycle_and_contract_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.md"
            original = "## q1\n题干: 预处理任务题\nA. 甲\nB. 乙\n答案: B\n考试: national\n知识点: xingce.data.growth\n真实性: simulated"
            source.write_text(original, encoding="utf-8")
            service = Service(root / "data")
            task = service.create_model_task({"kind": "markdown_normalize", "path": str(source), "source_name": "任务测试", "usage_note": "测试", "errors": []})
            self.assertEqual(task["status"], "pending")
            self.assertEqual(task["backend_model_api_calls"], 0)
            self.assertTrue(Path(task["task_dir"], "rules.md").is_file())
            self.assertTrue(Path(task["task_dir"], "chunks", "001.md").is_file())
            claimed = service.claim_model_task({"task_id": task["id"]})
            self.assertEqual(claimed["status"], "in_progress")
            with self.assertRaises(ValueError):
                service.complete_model_task({"task_id": task["id"]})
            Path(task["result_path"]).write_text(original, encoding="utf-8")
            completed_process = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "model_handoff.py"), "complete", "--task-dir", task["task_dir"]],
                check=False, capture_output=True, text=True,
            )
            self.assertEqual(completed_process.returncode, 0, completed_process.stdout + completed_process.stderr)
            completed = json.loads(completed_process.stdout)
            self.assertEqual(completed["status"], "completed")
            preview = service.preview_question_import({"path": completed["result_path"], "format": "markdown", "source_name": "任务测试", "usage_note": "测试"})
            self.assertTrue(preview["can_import"])
            self.assertEqual(source.read_text(encoding="utf-8"), original)
            listed = service.list_model_tasks({})
            self.assertEqual(len(listed["tasks"]), 1)

    def test_handoff_uses_current_backend_outside_plugin_directory(self):
        with tempfile.TemporaryDirectory(prefix="gk handoff ") as directory:
            root = Path(directory)
            source = root / "source.md"
            original = "## q1\n题干: 跨目录校验测试\nA. 甲\nB. 乙\n答案: A\n考试: national\n知识点: xingce.data\n答案性质: ai\n"
            source.write_text(original, encoding="utf-8")
            service = Service(root / "data")
            task = service.create_model_task({"path": str(source), "kind": "markdown_normalize"})
            script = Path(task["handoff_script"])
            self.assertTrue(script.is_absolute())
            self.assertTrue(script.is_file())
            self.assertEqual(script, ROOT / "scripts" / "model_handoff.py")
            instructions = Path(task["task_dir"], "TASK.md").read_text(encoding="utf-8")
            self.assertIn(str(script), instructions)
            self.assertIn(str(Path(task["task_dir"])), instructions)
            for name in ("gk-model-handoff", "gk-question-generator", "gk-daily-practice"):
                skill = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn('${KIMI_SKILL_DIR}/../../scripts/model_handoff.py', skill)
                self.assertNotIn("python scripts/model_handoff.py", skill)
            Path(task["result_path"]).write_text(original, encoding="utf-8")
            elsewhere = root / "elsewhere"
            elsewhere.mkdir()
            command = shlex.split(task["handoff_command"])
            self.assertEqual(command[1], str(script))
            process = subprocess.run(
                command, cwd=elsewhere, capture_output=True, text=True, encoding="utf-8",
                env={**os.environ, "PYTHONUTF8": "1"},
            )
            self.assertEqual(process.returncode, 0, (process.stdout or "") + (process.stderr or ""))
            self.assertEqual(json.loads(process.stdout)["status"], "completed")

    def test_task_creation_decodes_base64_and_preserves_answer_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stem = "data:image/png;base64," + base64.b64encode(png_bytes(1, 2, 3)).decode("ascii")
            explanation = "data:image/png;base64," + base64.b64encode(png_bytes(4, 5, 6)).decode("ascii")
            original = markdown_with_images(stem, explanation)
            source = root / "base64.md"
            source.write_text(original, encoding="utf-8")
            service = Service(root / "data")
            task = service.create_model_task({"kind": "markdown_normalize", "path": str(source), "source_name": "Base64 测试", "usage_note": "原创测试"})
            self.assertEqual(task["asset_occurrences"], 2)
            self.assertEqual(task["unique_assets"], 2)
            chunk = Path(task["task_dir"], "chunks", "001.md").read_text(encoding="utf-8")
            self.assertNotIn("base64", chunk)
            self.assertIn("assets/", chunk)
            inventory = json.loads(Path(task["task_dir"], "source-assets.json").read_text(encoding="utf-8"))
            self.assertTrue(all(item["original"] == "inline_base64" for item in inventory))
            instructions = Path(task["task_dir"], "TASK.md").read_text(encoding="utf-8")
            self.assertIn("解析中的全部图片", instructions)
            Path(task["result_path"]).write_text(chunk, encoding="utf-8")
            completed = service.complete_model_task({"task_id": task["id"]})
            preview = service.preview_question_import({"path": completed["result_path"], "format": "markdown", "source_name": "Base64 测试", "usage_note": "原创测试"})
            self.assertTrue(preview["can_import"], preview)
            service.import_questions({"path": completed["result_path"], "format": "markdown", "source_name": "Base64 测试", "usage_note": "原创测试", "preview_token": preview["preview_token"], "confirmed": True})
            saved = service.search_questions({})["questions"][0]
            self.assertEqual(saved["answers"][0]["assets"][0]["role"], "explanation")
            self.assertEqual(source.read_text(encoding="utf-8"), original)

    def test_missing_explanation_image_fails_asset_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "stem.png").write_bytes(png_bytes(1, 2, 3))
            (root / "explanation.png").write_bytes(png_bytes(4, 5, 6))
            source = root / "source.md"
            source.write_text(markdown_with_images("stem.png", "explanation.png"), encoding="utf-8")
            service = Service(root / "data")
            task = service.create_model_task({"kind": "markdown_normalize", "path": str(source), "source_name": "漏图测试", "usage_note": "原创测试"})
            chunk = Path(task["task_dir"], "chunks", "001.md").read_text(encoding="utf-8")
            inventory = json.loads(Path(task["task_dir"], "source-assets.json").read_text(encoding="utf-8"))
            explanation_ref = next(item["ref"] for item in inventory if item["alt"] == "解析图")
            Path(task["result_path"]).write_text(chunk.replace(f"![解析图]({explanation_ref})", ""), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing_occurrences"):
                service.complete_model_task({"task_id": task["id"]})
            self.assertEqual(service.get_model_task({"task_id": task["id"]})["status"], "pending")

    def test_unexpected_asset_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "stem.png").write_bytes(png_bytes(1, 2, 3))
            (root / "explanation.png").write_bytes(png_bytes(4, 5, 6))
            (root / "extra.png").write_bytes(png_bytes(7, 8, 9))
            source = root / "source.md"
            source.write_text(markdown_with_images("stem.png", "explanation.png"), encoding="utf-8")
            service = Service(root / "data")
            task = service.create_model_task({"kind": "markdown_normalize", "path": str(source), "source_name": "额外图片", "usage_note": "原创测试"})
            chunk = Path(task["task_dir"], "chunks", "001.md").read_text(encoding="utf-8")
            Path(task["result_path"]).write_text(chunk.replace("解析: 解析附图", "解析: 解析附图\n![额外图片](extra.png)"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected_assets"):
                service.complete_model_task({"task_id": task["id"]})

    def test_invalid_base64_is_rejected_without_partial_task(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "invalid.md"
            source.write_text(markdown_with_images("data:image/png;base64,not-valid", "data:image/png;base64,also-invalid"), encoding="utf-8")
            service = Service(root / "data")
            with self.assertRaises(ValueError):
                service.create_model_task({"kind": "markdown_normalize", "path": str(source), "source_name": "无效图片", "usage_note": "原创测试"})
            self.assertFalse(list((root / "data" / "model-tasks").iterdir()))

    def test_chunks_preserve_line_ranges(self):
        text = "\n".join(f"第 {index} 行" for index in range(1, 1001))
        chunks = make_chunks(text)
        self.assertEqual(chunks[0]["start_line"], 1)
        self.assertEqual(chunks[-1]["end_line"], 1000)
        self.assertEqual("".join(chunk["text"] for chunk in chunks).splitlines(), text.splitlines())

    def test_source_size_is_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "large.md"
            source.write_bytes(b"0" * (2 * 1024 * 1024 + 1))
            service = Service(root / "data")
            with self.assertRaises(ValueError):
                service.create_model_task({"kind": "custom", "path": str(source)})
    def test_manifest_paths_are_controlled_and_claim_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.md"
            source.write_text("## q1\n题干: 并发任务测试\nA. 甲\nB. 乙\n答案: A\n考试: national\n知识点: xingce.data.growth\n真实性: simulated", encoding="utf-8")
            service = Service(root / "data")
            task = service.create_model_task({"kind": "markdown_normalize", "path": str(source), "source_name": "任务测试", "usage_note": "测试"})
            manifest_path = Path(task["task_dir"], "manifest.json")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for unsafe in ("../../outside.md", str(root / "outside.md")):
                manifest["result_file"] = unsafe
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "任务文件字段无效"):
                    service.get_model_task({"task_id": task["id"]})
            manifest["result_file"] = "completed.md"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            workers = 8
            barrier = threading.Barrier(workers)
            successes = []
            failures = []
            def claim():
                barrier.wait(timeout=5)
                try:
                    service.claim_model_task({"task_id": task["id"]})
                    successes.append(1)
                except ValueError:
                    failures.append(1)
            threads = [threading.Thread(target=claim) for _ in range(workers)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=15)
            self.assertFalse(any(thread.is_alive() for thread in threads))
            self.assertEqual(len(successes), 1)
            self.assertEqual(len(failures), workers - 1)


if __name__ == "__main__":
    unittest.main()
