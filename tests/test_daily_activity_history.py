import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, Service


VALID_RESULT = """## 练习类型
词语与成语辨析 / 适中（medium）

## 已完成活动
完成两组近义词辨析。

## 用户原始作答
用户秘密作答，不应进入新任务摘要。

## 反馈与证据
结合语境和搭配对象核对。

## 后续建议
后续按需要复习，不自动修改排期。
"""


def activity(activity_id, label, prompt, focus="语境辨析", source_ref="", source_date=""):
    return {
        "activity_id": activity_id, "label": label, "prompt": prompt, "focus": focus,
        "source_ref": source_ref, "source_date": source_date,
    }


def write_result(task, activities, content=VALID_RESULT):
    Path(task["result_path"]).write_text(content, encoding="utf-8")
    Path(task["task_dir"], "activities.json").write_text(json.dumps({"activities": activities}, ensure_ascii=False), encoding="utf-8")


class DailyActivityHistoryTests(unittest.TestCase):
    def test_cli_completion_history_avoidance_idempotency_and_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = Service(root / "data")
            task = service.create_daily_practice_task({"practice_type": "vocabulary", "difficulty": "medium", "confirmed": True})
            entries = [
                activity("a1", "收集 / 搜集", "在散落资料的语境中辨析收集与搜集"),
                activity("a2", "颁布 / 颁发", "在正式公布办法的语境中辨析颁布与颁发", "搭配对象", "SIM-VOCAB-1", "2026-12-14"),
            ]
            write_result(task, entries)
            env = dict(os.environ)
            env["PYTHONUTF8"] = "1"
            process = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "model_handoff.py"), "complete", "--task-dir", task["task_dir"]],
                capture_output=True, text=True, encoding="utf-8", env=env,
            )
            self.assertEqual(process.returncode, 0, (process.stdout or "") + (process.stderr or ""))
            completed = json.loads(process.stdout)
            self.assertEqual(completed["activity_count"], 2)
            self.assertTrue(completed["activity_indexed"])
            self.assertEqual(service.health({})["schema_version"], 8)

            repeated = service.complete_model_task({"task_id": task["id"]})
            self.assertEqual(repeated["activity_count"], 2)
            history = service.list_daily_practice_history({"practice_type": "vocabulary", "difficulty": "medium"})
            self.assertEqual(history["total"], 2)
            self.assertFalse(history["raw_answers_included"])
            self.assertEqual(service.list_daily_practice_history({"query": "收集"})["total"], 1)
            self.assertEqual(service.list_daily_practice_history({"practice_type": "main_idea"})["total"], 0)
            result = service.get_model_task_result({"task_id": task["id"]})
            self.assertEqual(result["activity_count"], 2)
            self.assertEqual(len(result["activities"]), 2)

            second = service.create_daily_practice_task({"practice_type": "vocabulary", "difficulty": "medium", "confirmed": True})
            self.assertEqual(second["recent_activity_count"], 2)
            source = Path(second["task_dir"], "chunks", "001.md").read_text(encoding="utf-8")
            self.assertIn("收集 / 搜集", source)
            self.assertIn("颁布 / 颁发", source)
            self.assertNotIn("用户秘密作答", source)
            self.assertNotIn("收集 / 搜集", Path(second["task_dir"], "rules.md").read_text(encoding="utf-8"))
            self.assertIn("优先设计不同活动", Path(second["task_dir"], "rules.md").read_text(encoding="utf-8"))

            write_result(second, [activity("a1", "收集 / 搜集", "在散落资料的语境中辨析收集与搜集")])
            service.complete_model_task({"task_id": second["id"]})
            self.assertEqual(service.list_daily_practice_history({"practice_type": "vocabulary"})["total"], 3)
            third = service.create_daily_practice_task({"practice_type": "vocabulary", "difficulty": "medium", "confirmed": True})
            self.assertEqual(third["recent_activity_count"], 2)
            paged = service.list_daily_practice_history({"practice_type": "vocabulary", "limit": 2, "offset": 2})
            self.assertEqual(paged["total"], 3)
            self.assertEqual(paged["count"], 1)

            backup_path = root / "private-backup.json"
            exported = service.export_private_backup({"output_path": str(backup_path), "confirmed": True})
            self.assertEqual(exported["counts"]["daily_practice_activities"], 3)
            backup = json.loads(backup_path.read_text(encoding="utf-8"))
            self.assertEqual(backup["schema_version"], 8)
            restored = Service(root / "restored")
            restored.restore_private_backup({"path": str(backup_path), "confirmation": "RESTORE"})
            self.assertEqual(restored.list_daily_practice_history({"practice_type": "vocabulary"})["total"], 3)

    def test_activity_validation_integrity_and_one_sided_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory) / "data")
            task = service.create_daily_practice_task({"practice_type": "vocabulary", "confirmed": True})
            Path(task["result_path"]).write_text(VALID_RESULT, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "activities.json"):
                service.complete_model_task({"task_id": task["id"]})
            entries = [activity("a1", "第一组", "第一组材料"), activity("a1", "第二组", "第二组材料")]
            Path(task["task_dir"], "activities.json").write_text(json.dumps({"activities": entries}, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "无效或重复"):
                service.complete_model_task({"task_id": task["id"]})
            write_result(task, [activity("a1", "来源不完整", "只有来源引用", source_ref="SIM-1")])
            with self.assertRaisesRegex(ValueError, "同时填写"):
                service.complete_model_task({"task_id": task["id"]})
            entries = [activity("a1", "收集 / 搜集", "在散落资料的语境中辨析收集与搜集")]
            write_result(task, entries)
            completed = service.complete_model_task({"task_id": task["id"]})
            self.assertTrue(completed["activity_indexed"])
            original = Path(task["task_dir"], "activities.json").read_text(encoding="utf-8")
            Path(task["task_dir"], "activities.json").write_text(json.dumps({"activities": [activity("a1", "被改写", "被改写的材料")]}, ensure_ascii=False), encoding="utf-8")
            current = service.get_model_task({"task_id": task["id"]})
            self.assertEqual(current["status"], "invalidated")
            self.assertFalse(current["can_use_result"])
            with self.assertRaisesRegex(ValueError, "结果已变化"):
                service.get_model_task_result({"task_id": task["id"]})
            Path(task["task_dir"], "activities.json").write_text(original, encoding="utf-8")
            self.assertEqual(service.complete_model_task({"task_id": task["id"]})["status"], "completed")

            partial = service.create_daily_practice_task({"practice_type": "vocabulary", "confirmed": True})
            write_result(partial, entries)
            manifest_path = Path(partial["task_dir"], "manifest.json")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest.pop("activity_history_version")
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "活动历史契约的锚点不一致"):
                service.complete_model_task({"task_id": partial["id"]})


if __name__ == "__main__":
    unittest.main()
