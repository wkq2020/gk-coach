import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, Service, answer_mock, import_questions, question
from gk_coach.wrong_analysis import ANALYSIS_SECTIONS
from gk_coach.util import new_id, utc_now
from test_assets import image_question, png_bytes


def create_history(service, directory):
    imported = import_questions(service, directory, [
        question(1, taxonomy="quantity.growth"),
        question(2, taxonomy="logic.one"),
    ])
    first = service.start_mock({"count": 2, "time_limit_seconds": 900, "question_ids": imported["question_ids"]})
    answer_mock(service, first["mock_id"], first["items"], ["B", "B"])
    service.finish_mock({"mock_id": first["mock_id"]})
    second = service.start_mock({"count": 2, "time_limit_seconds": 900, "question_ids": imported["question_ids"]})
    answers = ["A" if item["id"] == imported["question_ids"][0] else "B" for item in second["items"]]
    answer_mock(service, second["mock_id"], second["items"], answers)
    service.finish_mock({"mock_id": second["mock_id"]})
    return imported["question_ids"]


class WrongAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.service = Service(self.root / "data")

    def tearDown(self):
        self.temporary.cleanup()

    def test_history_keeps_repeated_errors_and_later_success(self):
        first_id, second_id = create_history(self.service, self.root)
        result = self.service.list_wrong_questions({"days": 0})
        self.assertEqual(result["total"], 2)
        questions = {item["question_id"]: item for item in result["questions"]}
        self.assertEqual(questions[first_id]["wrong_attempts"], 1)
        self.assertEqual(questions[first_id]["correct_after_last_wrong"], 1)
        self.assertEqual(questions[first_id]["latest_result"], "correct")
        self.assertEqual(questions[second_id]["wrong_attempts"], 2)
        self.assertEqual(questions[second_id]["repeat_wrong_events"], 1)
        self.assertEqual(questions[second_id]["reference_answer"], ["A"])
        repeated = self.service.list_wrong_questions({"repeat_only": True})
        self.assertEqual([item["question_id"] for item in repeated["questions"]], [second_id])
        filtered = self.service.list_wrong_questions({"taxonomy_id": "quantity.growth"})
        self.assertEqual(filtered["total"], 1)
        self.assertEqual(filtered["questions"][0]["question_id"], first_id)

    def test_snapshot_handoff_and_result_contract(self):
        question_ids = create_history(self.service, self.root)
        before = self.service.health({})["counts"]["attempts"]
        with self.assertRaises(ValueError):
            self.service.create_wrong_analysis_task({"question_ids": question_ids})
        task = self.service.create_wrong_analysis_task({
            "question_ids": question_ids, "days": 0, "focus": "comprehensive",
            "user_context": "知道公式但计算易错", "confirmed": True,
        })
        self.assertEqual(task["question_count"], 2)
        self.assertEqual(task["wrong_attempt_count"], 3)
        self.assertEqual(task["backend_model_api_calls"], 0)
        self.assertTrue(task["private_learning_data"])
        self.assertIsNone(task["source"]["path"])
        records = [json.loads(line) for path in sorted(Path(task["task_dir"], "chunks").glob("*.md")) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(records[0]["record_type"], "header")
        self.assertEqual(records[0]["user_context"], "知道公式但计算易错")
        self.assertEqual(len(records), 3)
        self.assertEqual(self.service.health({})["counts"]["attempts"], before)
        claimed = self.service.claim_model_task({"task_id": task["id"]})
        self.assertEqual(claimed["status"], "in_progress")
        Path(task["result_path"]).write_text("## 总体结论\n证据不足。", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.service.complete_model_task({"task_id": task["id"]})
        attempt_ids = [attempt["attempt_id"] for record in records[1:] for attempt in record["attempts"] if attempt["is_correct"] is False]
        sections = "\n\n".join(f"## {section}\n基于所选快照的建议，仍需用户确认。" for section in ANALYSIS_SECTIONS)
        coverage = "\n".join(f"- attempt_id={attempt_id}；question_id={question_ids[0]}；候选错因待确认。" for attempt_id in attempt_ids)
        Path(task["result_path"]).write_text(sections + "\n\n" + coverage, encoding="utf-8")
        completed_process = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "model_handoff.py"), "complete", "--task-dir", task["task_dir"]],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(completed_process.returncode, 0, completed_process.stdout + completed_process.stderr)
        self.assertEqual(json.loads(completed_process.stdout)["status"], "completed")
        result = self.service.get_model_task_result({"task_id": task["id"]})
        self.assertIn("## 针对性建议", result["content"])
        self.assertIn(attempt_ids[0], result["content"])
        contract_path = Path(task["task_dir"], "result-contract.json")
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        contract["required_sections"] = []
        contract["required_attempt_ids"] = []
        contract_path.write_text(json.dumps(contract, ensure_ascii=False), encoding="utf-8")
        Path(task["result_path"]).write_text("# 没有任何必需章节或错误记录\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "校验锚点不一致"):
            self.service.complete_model_task({"task_id": task["id"]})
        invalidated = self.service.get_model_task({"task_id": task["id"]})
        self.assertEqual(invalidated["status"], "invalidated")
        self.assertFalse(invalidated["can_use_result"])

    def test_wrong_attempt_cap_is_explicit(self):
        _, question_id = create_history(self.service, self.root)
        now = utc_now()
        with self.service.db.transaction() as connection:
            template = connection.execute("SELECT snapshot_json, answer_snapshot_json FROM mock_items WHERE question_id = ? LIMIT 1", (question_id,)).fetchone()
            for _ in range(199):
                mock_id = new_id()
                connection.execute(
                    "INSERT INTO mocks(id, title, status, filters_json, time_limit_seconds, started_at, expires_at, finished_at, correct_count, scored_count, score) VALUES (?, ?, 'finished', '{}', 600, ?, ?, ?, 0, 1, 0)",
                    (mock_id, "重复错误边界测试", now, now, now),
                )
                connection.execute(
                    "INSERT INTO mock_items(mock_id, question_id, position, snapshot_json, answer_snapshot_json) VALUES (?, ?, 1, ?, ?)",
                    (mock_id, question_id, template["snapshot_json"], template["answer_snapshot_json"]),
                )
                connection.execute(
                    "INSERT INTO attempts(id, mock_id, question_id, answer_json, status, is_correct, duration_seconds, marked, created_at, submitted_at) VALUES (?, ?, ?, '[\"B\"]', 'answered', 0, 60, 0, ?, ?)",
                    (new_id(), mock_id, question_id, now, now),
                )
        with self.assertRaisesRegex(ValueError, "201.*200"):
            self.service.create_wrong_analysis_task({"question_ids": [question_id], "confirmed": True})

    def test_image_bundle_and_visual_result_contract(self):
        bank = self.root / "incoming"
        images = bank / "images"
        images.mkdir(parents=True)
        (images / "stem.png").write_bytes(png_bytes(10, 20, 30))
        (images / "a.png").write_bytes(png_bytes(40, 50, 60))
        (images / "c.png").write_bytes(png_bytes(70, 80, 90))
        imported = import_questions(self.service, bank, [image_question(200)], name="wrong-image.json")
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        answer_mock(self.service, started["mock_id"], started["items"], ["B"])
        self.service.finish_mock({"mock_id": started["mock_id"]})
        task = self.service.create_wrong_analysis_task({"question_ids": imported["question_ids"], "confirmed": True})
        self.assertTrue(task["multimodal_required"])
        self.assertEqual(task["unique_assets"], 3)
        self.assertEqual(task["analysis_preview"]["image_occurrences"], 4)
        inventory = json.loads(Path(task["task_dir"], "source-assets.json").read_text(encoding="utf-8"))
        self.assertEqual({asset["role"] for item in inventory for asset in item["occurrences"]}, {"stem", "option", "explanation"})
        for item in inventory:
            self.assertNotIn("data", item)
            self.assertTrue((Path(task["task_dir"]) / item["ref"]).is_file())
        contract = json.loads(Path(task["task_dir"], "result-contract.json").read_text(encoding="utf-8"))
        self.assertIn("图片分析", contract["required_sections"])
        self.assertIn("支持图像处理", Path(task["task_dir"], "rules.md").read_text(encoding="utf-8"))
        attempt_ids = contract["required_attempt_ids"]
        refs = contract["required_asset_refs"]
        coverage = "\n".join(f"{attempt_id} {ref}" for attempt_id in attempt_ids for ref in refs)
        Path(task["result_path"]).write_text("\n\n".join(f"## {section}\n文本分析" for section in ANALYSIS_SECTIONS) + "\n" + coverage, encoding="utf-8")
        with self.assertRaises(ValueError):
            self.service.complete_model_task({"task_id": task["id"]})
        sections = contract["required_sections"]
        Path(task["result_path"]).write_text("\n\n".join(f"## {section}\n已读取图片并分析" + (f"\n{coverage}" if section == "图片分析" else "") for section in sections), encoding="utf-8")
        missing = Path(task["task_dir"], refs[0])
        original = missing.read_bytes()
        missing.unlink()
        with self.assertRaises(ValueError):
            self.service.complete_model_task({"task_id": task["id"]})
        missing.write_bytes(original)
        completed = self.service.complete_model_task({"task_id": task["id"]})
        self.assertEqual(completed["status"], "completed")

    def test_missing_image_resource_blocks_task_creation(self):
        bank = self.root / "incoming"
        images = bank / "images"
        images.mkdir(parents=True)
        (images / "stem.png").write_bytes(png_bytes(10, 20, 30))
        (images / "a.png").write_bytes(png_bytes(40, 50, 60))
        (images / "c.png").write_bytes(png_bytes(70, 80, 90))
        imported = import_questions(self.service, bank, [image_question(201)], name="missing-wrong-image.json")
        started = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
        answer_mock(self.service, started["mock_id"], started["items"], ["B"])
        self.service.finish_mock({"mock_id": started["mock_id"]})
        for path in (self.service.data_dir / "assets" / "objects").iterdir():
            path.unlink()
        with self.assertRaises(ValueError):
            self.service.create_wrong_analysis_task({"question_ids": imported["question_ids"], "confirmed": True})

    def test_hide_restore_preserves_history_mock_eligibility_and_backup(self):
        first_id, second_id = create_history(self.service, self.root)
        attempts_before = self.service.health({})["counts"]["attempts"]
        hidden = self.service.set_wrong_question_hidden({"question_id": second_id, "hidden": True})
        self.assertTrue(hidden["changed"])
        self.assertEqual(hidden["hidden_total"], 1)
        visible = self.service.list_wrong_questions({})
        self.assertEqual([item["question_id"] for item in visible["questions"]], [first_id])
        included = self.service.list_wrong_questions({"include_hidden": True})
        self.assertEqual(included["total"], 2)
        self.assertEqual(included["hidden_total"], 1)
        self.assertEqual(self.service.list_wrong_questions({"taxonomy_id": "quantity.growth"})["hidden_total"], 0)
        self.assertEqual(self.service.list_wrong_questions({"taxonomy_id": "logic.one"})["hidden_total"], 1)
        self.assertTrue(next(item for item in included["questions"] if item["question_id"] == second_id)["is_hidden"])
        self.assertEqual(self.service.search_questions({})["total"], 2)
        mock = self.service.start_mock({"count": 1, "time_limit_seconds": 600, "question_ids": [second_id]})
        self.assertEqual(mock["actual_count"], 1)
        with self.assertRaisesRegex(ValueError, "没有历史错题"):
            self.service.create_wrong_analysis_task({"question_ids": [second_id], "confirmed": True})
        task = self.service.create_wrong_analysis_task({"question_ids": [second_id], "include_hidden": True, "confirmed": True})
        self.assertEqual(task["question_count"], 1)
        self.assertEqual(self.service.health({})["counts"]["attempts"], attempts_before)
        backup = self.root / "hidden-wrong-backup.json"
        self.service.export_private_backup({"output_path": str(backup), "confirmed": True})
        restored = Service(self.root / "restored")
        restored.restore_private_backup({"path": str(backup), "confirmation": "RESTORE"})
        self.assertEqual(restored.list_wrong_questions({})["total"], 1)
        self.assertEqual(restored.list_wrong_questions({"include_hidden": True})["hidden_total"], 1)
        unhidden = restored.set_wrong_question_hidden({"question_id": second_id, "hidden": False})
        self.assertTrue(unhidden["changed"])
        self.assertEqual(restored.list_wrong_questions({})["total"], 2)
        with self.assertRaisesRegex(ValueError, "题目不存在"):
            restored.set_wrong_question_hidden({"question_id": "missing", "hidden": True})

    def test_empty_and_selection_bounds(self):
        self.assertEqual(self.service.list_wrong_questions({})["total"], 0)
        with self.assertRaises(ValueError):
            self.service.create_wrong_analysis_task({"confirmed": True})
        with self.assertRaises(ValueError):
            self.service.create_wrong_analysis_task({"question_ids": [f"q{index}" for index in range(51)], "confirmed": True})


if __name__ == "__main__":
    unittest.main()
