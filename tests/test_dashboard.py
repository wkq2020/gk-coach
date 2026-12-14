import io
import json
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from helpers import ROOT, Service, question
from dashboard import make_server
from gk_coach import PLUGIN_VERSION
from test_documents import VALID_RESULT, write_docx


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temporary.name)
        service = Service(self.data_dir)
        path = ROOT / "examples" / "public-pack"
        preview = service.preview_knowledge_pack_import({"path": str(path)})
        service.import_knowledge_pack({"path": str(path), "preview_token": preview["preview_token"], "confirmed": True})
        self.server = make_server(self.data_dir, port=0, token="test-token")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.temporary.cleanup()

    def request(self, path, method="GET", payload=None, token="test-token", origin=None, host=None, raw=None):
        headers = {}
        if token is not None:
            headers["X-GK-Coach-Token"] = token
        if origin:
            headers["Origin"] = origin
        if host:
            headers["Host"] = host
        data = raw if raw is not None else (json.dumps(payload).encode("utf-8") if payload is not None else None)
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, method=method, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                body = response.read()
                return response.status, response.headers, json.loads(body) if body else None
        except urllib.error.HTTPError as error:
            body = error.read()
            return error.code, error.headers, json.loads(body) if body else None

    def test_invalidated_task_query_is_successful_but_result_read_is_blocked(self):
        source = self.data_dir / "integrity.md"
        source.write_text("## q1\n题干: 完整性隔离题\nA. 甲\nB. 乙\n答案: A\n考试: national\n知识点: xingce.data\n答案性质: ai\n", encoding="utf-8")
        task = self.server.service.create_model_task({"path": str(source), "kind": "markdown_normalize"})
        Path(task["result_path"]).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        self.server.service.complete_model_task({"task_id": task["id"]})
        Path(task["result_path"]).write_text(source.read_text(encoding="utf-8") + "\n事后修改\n", encoding="utf-8")
        status, _, payload = self.request(f"/api/model-tasks/{task['id']}")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["status"], "invalidated")
        self.assertFalse(payload["can_use_result"])
        self.assertIn("变化", payload["integrity_error"])
        status, _, result = self.request(f"/api/model-tasks/{task['id']}/result")
        self.assertEqual(status, 400)
        self.assertFalse(result["ok"])

    def test_static_security_and_authentication(self):
        request = urllib.request.Request(self.base + "/", headers={"X-GK-Coach-Token": "test-token"})
        with urllib.request.urlopen(request, timeout=10) as response:
            html = response.read().decode("utf-8")
            self.assertIn("公考学习助手", html)
            self.assertEqual(html.count('class="confidence-option"'), 5)
            self.assertNotIn('<select id="answer-confidence"', html)
            self.assertIn("不选择代表未记录", html)
            self.assertIn('id="select-import-files"', html)
            self.assertIn('id="theme-toggle"', html)
            self.assertIn('id="app-version"', html)
            self.assertIn('src="/theme.js"', html)
            self.assertIn('id="select-import-folder"', html)
            self.assertIn('id="source-metadata-form"', html)
            self.assertIn('id="mock-exam-name"', html)
            self.assertIn('id="wrong-show-hidden"', html)
            self.assertIn('id="import-drop-zone"', html)
            self.assertEqual(html.count('class="daily-option"'), 8)
            self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        status, _, _ = self.request("/api/dashboard", token=None)
        self.assertEqual(status, 401)
        status, _, _ = self.request("/api/dashboard", token="wrong")
        self.assertEqual(status, 401)
        status, _, _ = self.request("/api/dashboard", host="evil.example")
        self.assertEqual(status, 403)
        status, _, _ = self.request("/api/mocks", "POST", {"count": 2, "time_limit_seconds": 600}, origin="https://evil.example")
        self.assertEqual(status, 403)
        status, _, payload = self.request("/api/dashboard")
        self.assertEqual(status, 200)
        self.assertEqual(payload["progress"]["finished_mocks"], 0)
        status, _, health = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["plugin_version"], PLUGIN_VERSION)

    def test_mock_review_and_dashboard_flow(self):
        status, _, mock = self.request("/api/mocks", "POST", {"count": 2, "time_limit_seconds": 600, "taxonomy_id": "xingce.data.growth"}, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(mock["actual_count"], 2)
        self.assertEqual(mock["selection"]["selected_unseen"], 2)
        for item in mock["items"]:
            self.assertNotIn("answers", item)
            self.assertNotIn("reference_answer", item)
            status, _, saved = self.request(f"/api/mocks/{mock['mock_id']}/answers", "POST", {"question_id": item["id"], "answer": ["A"], "duration_seconds": 20, "confidence": 4}, origin=self.base)
            self.assertTrue(saved["saved"])
        status, _, active = self.request(f"/api/mocks/{mock['mock_id']}")
        self.assertNotIn("is_correct", active["items"][0]["attempt"])
        status, _, result = self.request(f"/api/mocks/{mock['mock_id']}/finish", "POST", {}, origin=self.base)
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["items"][0]["reference_answer"]["answer_type"], "ai")
        status, _, dashboard = self.request("/api/dashboard")
        self.assertEqual(dashboard["progress"]["finished_mocks"], 1)
        self.assertEqual(dashboard["progress"]["accuracy"], 1)
        self.assertEqual(dashboard["due"]["total"], 1)
        card_id = dashboard["due"]["reviews"][0]["card_id"]
        today = date.today()
        status, _, review = self.request(f"/api/reviews/{card_id}", "POST", {"rating": "good", "date": today.isoformat()}, origin=self.base)
        self.assertEqual(review["schedule"]["due_date"], (today + timedelta(days=1)).isoformat())
        status, _, progress = self.request("/api/dashboard")
        self.assertEqual(progress["progress"]["due_reviews"], 0)
        status, _, taxonomy = self.request("/api/taxonomy")
        self.assertGreaterEqual(len(taxonomy["taxonomy"]), 18)

    def test_library_folder_import_and_source_filter(self):
        bank = self.data_dir / "incoming"
        bank.mkdir()
        genuine = bank / "genuine.json"
        genuine.write_text(json.dumps([question(10, origin="genuine")], ensure_ascii=False), encoding="utf-8")
        (bank / "notes.txt").write_text("ignored", encoding="utf-8")
        arguments = {"path": str(bank), "format": "auto", "source_name": "浏览器测试题库", "usage_note": "原创测试内容", "allow_redistribution": False}
        status, _, preview = self.request("/api/imports/preview", "POST", arguments, origin=self.base)
        self.assertEqual(status, 200)
        self.assertTrue(preview["can_import"])
        self.assertEqual(preview["new"], 1)
        status, _, result = self.request("/api/imports", "POST", {**arguments, "preview_token": preview["preview_token"], "confirmed": True}, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(result["imported"], 1)
        status, _, sources = self.request("/api/sources")
        self.assertEqual(sources["total"], 3)
        status, _, questions = self.request(f"/api/questions?origin=genuine&source_ref={genuine}")
        self.assertEqual(questions["total"], 1)
        self.assertEqual(questions["questions"][0]["origin"], "genuine")

    def test_markdown_preview_returns_actionable_errors(self):
        markdown = self.data_dir / "invalid.md"
        markdown.write_text("# 普通标题\nA. 这是一个选项，但没有题目结构", encoding="utf-8")
        arguments = {"path": str(markdown), "format": "markdown", "source_name": "Markdown 测试", "usage_note": "测试", "allow_redistribution": False}
        status, _, preview = self.request("/api/imports/preview", "POST", arguments, origin=self.base)
        self.assertEqual(status, 200)
        self.assertTrue(preview["ok"])
        self.assertFalse(preview["can_import"])
        self.assertGreater(preview["error_count"], 0)
        self.assertIn("##", preview["errors"][0]["error"])
        self.assertIn("题干", preview["errors"][0]["error"])

    def test_markdown_preprocess_then_preview(self):
        source = self.data_dir / "free.md"
        source.write_text("第1题 预处理测试题\nA. 甲\nB. 乙\n答案: B\n考试: 国考\n知识点: 资料分析\n真实性: 模拟题", encoding="utf-8")
        output = self.data_dir / "processed"
        status, _, report = self.request("/api/markdown/preprocess", "POST", {"path": str(source), "output_dir": str(output)}, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(report["ready"], 1)
        arguments = {"path": report["normalized_path"], "format": "markdown", "source_name": "预处理测试", "usage_note": "测试", "allow_redistribution": False}
        status, _, preview = self.request("/api/imports/preview", "POST", arguments, origin=self.base)
        self.assertTrue(preview["can_import"])
        self.assertEqual(preview["new"], 1)

    def test_model_task_created_and_completed_outside_web(self):
        source = self.data_dir / "task.md"
        source.write_text("## q1\n题干: 任务测试\nA. 甲\nB. 乙\n答案: B\n考试: national\n知识点: xingce.data.growth\n真实性: simulated", encoding="utf-8")
        status, _, task = self.request("/api/model-tasks", "POST", {"kind": "markdown_normalize", "path": str(source), "source_name": "任务测试", "usage_note": "测试"}, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(task["status"], "pending")
        self.assertEqual(task["backend_model_api_calls"], 0)
        Path(task["result_path"]).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        completed = self.server.service.complete_model_task({"task_id": task["id"]})
        self.assertEqual(completed["status"], "completed")
        status, _, refreshed = self.request(f"/api/model-tasks/{task['id']}")
        self.assertEqual(refreshed["status"], "completed")
        status, _, _ = self.request(f"/api/model-tasks/{task['id']}/complete", "POST", {}, origin=self.base)
        self.assertEqual(status, 404)

    def test_document_preview_conversion_and_original_source_api(self):
        source = self.data_dir / "web-document.docx"
        write_docx(source)
        arguments = {"path": str(source), "format": "auto", "source_name": "Web 文档测试", "usage_note": "原创测试", "allow_redistribution": False}
        status, _, preview = self.request("/api/imports/preview", "POST", arguments, origin=self.base)
        self.assertEqual(status, 200)
        self.assertTrue(preview["conversion_required"])
        self.assertEqual(preview["conversion_kind"], "document_normalize")
        self.assertEqual(preview["document"]["document_kind"], "word")
        selected_arguments = {key: value for key, value in arguments.items() if key != "path"} | {"paths": [str(source)]}
        status, _, selected_preview = self.request("/api/imports/preview", "POST", selected_arguments, origin=self.base)
        self.assertEqual(status, 200)
        self.assertTrue(selected_preview["conversion_required"])
        self.assertEqual(selected_preview["conversion_kind"], "document_normalize")
        status, _, task = self.request("/api/model-tasks", "POST", {**arguments, "kind": preview["conversion_kind"], "errors": []}, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(task["source_format"], "docx")
        Path(task["result_path"]).write_text(VALID_RESULT, encoding="utf-8")
        completed = self.server.service.complete_model_task({"task_id": task["id"]})
        result_arguments = {"path": completed["result_path"], "format": "markdown", "source_name": "Web 文档测试", "source_ref": str(source), "usage_note": "原创测试", "allow_redistribution": False}
        status, _, result_preview = self.request("/api/imports/preview", "POST", result_arguments, origin=self.base)
        self.assertTrue(result_preview["can_import"], result_preview)
        status, _, imported = self.request("/api/imports", "POST", {**result_arguments, "preview_token": result_preview["preview_token"], "confirmed": True}, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(imported["imported"], 1)
        status, _, questions = self.request(f"/api/questions?source_ref={source}")
        self.assertEqual(questions["total"], 1)

    def test_favorite_api_preserves_confidence_and_starts_favorite_mock(self):
        status, _, mock = self.request("/api/mocks", "POST", {"count": 2, "time_limit_seconds": 600, "taxonomy_id": "xingce.data.growth"}, origin=self.base)
        for item in mock["items"]:
            self.request(f"/api/mocks/{mock['mock_id']}/answers", "POST", {"question_id": item["id"], "answer": ["A"], "duration_seconds": 25, "confidence": 1, "marked": True}, origin=self.base)
        status, _, finished = self.request(f"/api/mocks/{mock['mock_id']}/finish", "POST", {}, origin=self.base)
        self.assertEqual(finished["score"], 100)
        selected = finished["items"][0]["id"]
        self.assertEqual(finished["items"][0]["attempt"]["confidence"], 1)
        self.assertTrue(finished["items"][0]["attempt"]["marked"])
        status, _, toggled = self.request("/api/favorites/toggle", "POST", {"question_id": selected, "favorite": True}, origin=self.base)
        self.assertEqual(status, 200)
        self.assertEqual(toggled["total"], 1)
        status, _, favorites = self.request("/api/favorites?limit=50&include_archived=true")
        self.assertEqual(favorites["total"], 1)
        self.assertEqual(favorites["questions"][0]["latest_attempt"]["confidence"], 1)
        self.assertTrue(favorites["questions"][0]["latest_attempt"]["marked"])
        status, _, favorite_mock = self.request("/api/mocks", "POST", {"favorite_only": True, "count": 1, "time_limit_seconds": 600, "avoid_recent": 0, "allow_repeat": True}, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(favorite_mock["items"][0]["id"], selected)
        self.assertTrue(favorite_mock["filters"]["favorite_only"])

    def test_wrong_history_task_and_result_api(self):
        status, _, mock = self.request("/api/mocks", "POST", {"count": 2, "time_limit_seconds": 600, "taxonomy_id": "xingce.data.growth"}, origin=self.base)
        for item in mock["items"]:
            self.request(f"/api/mocks/{mock['mock_id']}/answers", "POST", {"question_id": item["id"], "answer": ["B"], "duration_seconds": 35, "confidence": 2}, origin=self.base)
        self.request(f"/api/mocks/{mock['mock_id']}/finish", "POST", {}, origin=self.base)
        status, _, history = self.request("/api/wrong-questions?days=0&repeat_only=false")
        self.assertEqual(status, 200)
        self.assertEqual(history["total"], 2)
        self.assertEqual(history["questions"][0]["last_wrong_answer"], ["B"])
        selected = history["questions"][0]["question_id"]
        status, _, error = self.request("/api/wrong-analysis-tasks", "POST", {"question_ids": [selected], "confirmed": False}, origin=self.base)
        self.assertEqual(status, 400)
        self.assertIn("确认", error["error"])
        status, _, task = self.request("/api/wrong-analysis-tasks", "POST", {"question_ids": [selected], "days": 0, "focus": "knowledge", "confirmed": True}, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(task["wrong_attempt_count"], 1)
        status, _, _ = self.request(f"/api/model-tasks/{task['id']}/result")
        self.assertEqual(status, 400)
        contract = json.loads(Path(task["task_dir"], "result-contract.json").read_text(encoding="utf-8"))
        attempt_id = contract["required_attempt_ids"][0]
        sections = "\n\n".join(f"## {name}\n仅用于接口验收的建议。" for name in ("总体结论", "薄弱环节分析", "逐题分析", "针对性建议", "待确认事项", "覆盖记录"))
        Path(task["result_path"]).write_text(f"{sections}\n\nattempt_id={attempt_id}\nquestion_id={selected}", encoding="utf-8")
        self.server.service.complete_model_task({"task_id": task["id"]})
        status, _, result = self.request(f"/api/model-tasks/{task['id']}/result")
        self.assertEqual(status, 200)
        self.assertIn("## 薄弱环节分析", result["content"])
        self.assertIn(attempt_id, result["content"])
        status, _, hidden = self.request("/api/wrong-questions/visibility", "POST", {"question_id": selected, "hidden": True}, origin=self.base)
        self.assertEqual(status, 200)
        self.assertTrue(hidden["changed"])
        _, _, visible = self.request("/api/wrong-questions?days=0&repeat_only=false")
        self.assertEqual(visible["total"], 1)
        _, _, included = self.request("/api/wrong-questions?days=0&include_hidden=true")
        self.assertEqual(included["total"], 2)
        self.assertEqual(included["hidden_total"], 1)
        self.request("/api/wrong-questions/visibility", "POST", {"question_id": selected, "hidden": False}, origin=self.base)

    def test_question_deletion_archive_restore_and_filters(self):
        status, _, questions = self.request("/api/questions?limit=50")
        used_id = questions["questions"][0]["id"]
        unused_path = self.data_dir / "unused-delete.json"
        unused_path.write_text(json.dumps([question(999)], ensure_ascii=False), encoding="utf-8")
        arguments = {"path": str(unused_path), "format": "json", "source_name": "单题删除测试", "usage_note": "原创测试", "allow_redistribution": False}
        status, _, import_preview = self.request("/api/imports/preview", "POST", arguments, origin=self.base)
        status, _, imported = self.request("/api/imports", "POST", {**arguments, "preview_token": import_preview["preview_token"], "confirmed": True}, origin=self.base)
        unused_id = imported["question_ids"][0]
        status, _, preview = self.request("/api/deletions/questions/preview", "POST", {"question_ids": [unused_id]}, origin=self.base)
        self.assertEqual(preview["counts"]["delete"], 1)
        status, _, result = self.request("/api/deletions/questions", "POST", {"question_ids": [unused_id], "preview_token": preview["preview_token"], "confirmed": True}, origin=self.base)
        self.assertEqual(result["counts"]["delete"], 1)
        status, _, active = self.request("/api/questions")
        self.assertEqual(active["total"], 2)
        status, _, mock = self.request("/api/mocks", "POST", {"count": 1, "time_limit_seconds": 600, "question_ids": [used_id]}, origin=self.base)
        self.request(f"/api/mocks/{mock['mock_id']}/finish", "POST", {}, origin=self.base)
        status, _, preview = self.request("/api/deletions/questions/preview", "POST", {"question_ids": [used_id]}, origin=self.base)
        self.assertEqual(preview["counts"]["archive"], 1)
        status, _, result = self.request("/api/deletions/questions", "POST", {"question_ids": [used_id], "preview_token": preview["preview_token"], "confirmed": True}, origin=self.base)
        self.assertEqual(result["counts"]["archive"], 1)
        status, _, active = self.request("/api/questions")
        self.assertEqual(active["total"], 1)
        status, _, archived = self.request("/api/questions?archived_only=true")
        self.assertEqual(archived["total"], 1)
        self.assertIsNotNone(archived["questions"][0]["archived_at"])
        status, _, restored = self.request(f"/api/questions/{used_id}/restore", "POST", {"confirmed": True}, origin=self.base)
        self.assertTrue(restored["restored"])
        status, _, active = self.request("/api/questions")
        self.assertEqual(active["total"], 2)
        request = urllib.request.Request(self.base + "/", headers={"X-GK-Coach-Token": "test-token"})
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertIn("question-page-number", response.read().decode("utf-8"))

    def test_source_metadata_api_and_exact_other_exam_mock(self):
        source = self.data_dir / "metadata.json"
        source.write_text(json.dumps([
            question(810, exam_type="other", exam_name="旧名称甲"),
            question(811, exam_type="other", exam_name="旧名称乙"),
        ], ensure_ascii=False), encoding="utf-8")
        arguments = {"path": str(source), "format": "json", "source_name": "属性编辑 API", "source_ref": str(source), "usage_note": "原创隔离测试"}
        _, _, preview = self.request("/api/imports/preview", "POST", arguments, origin=self.base)
        self.request("/api/imports", "POST", {**arguments, "preview_token": preview["preview_token"], "confirmed": True}, origin=self.base)
        edit = {"source_ref": str(source), "origin": "genuine", "exam_type": "other", "exam_name": "军队文职"}
        status, _, metadata_preview = self.request("/api/sources/metadata/preview", "POST", edit, origin=self.base)
        self.assertEqual(status, 200)
        self.assertTrue(metadata_preview["can_update"])
        status, _, updated = self.request("/api/sources/metadata", "POST", {**edit, "preview_token": metadata_preview["preview_token"], "confirmed": True}, origin=self.base)
        self.assertEqual(status, 200)
        self.assertEqual(updated["updated"], 2)
        _, _, names = self.request("/api/exam-names?exam_type=other")
        self.assertEqual(names["names"], ["军队文职"])
        _, _, mock = self.request("/api/mocks", "POST", {"count": 10, "time_limit_seconds": 600, "exam_type": "other", "exam_name": "军队文职"}, origin=self.base)
        self.assertEqual(mock["actual_count"], 2)
        self.assertTrue(all(item["origin"] == "genuine" for item in mock["items"]))

    def test_native_file_picker_api_and_subprocess_contract(self):
        selected = [str(self.data_dir / "one.json"), str(self.data_dir / "two.jsonl")]
        with patch("dashboard.choose_files", return_value={"ok": True, "paths": selected, "cancelled": False}):
            status, _, result = self.request("/api/system/select-files", "POST", {}, origin=self.base)
        self.assertEqual(status, 200)
        self.assertEqual(result["paths"], selected)
        self.assertFalse(result["cancelled"])
        from gk_coach.file_dialog import choose_files
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps({"ok": True, "paths": selected}), stderr="")
        with patch("gk_coach.file_dialog.subprocess.run", return_value=completed) as run:
            native_result = choose_files()
        self.assertEqual(native_result["paths"], selected)
        self.assertFalse(native_result["cancelled"])
        command = run.call_args.args[0]
        self.assertTrue(command[1].endswith("file_dialog.py"))
        self.assertNotIn("shell", run.call_args.kwargs)
        folder = str(self.data_dir / "bank")
        with patch("dashboard.choose_files", return_value={"ok": True, "paths": [folder], "cancelled": False, "selection": "folder"}):
            status, _, result = self.request("/api/system/select-folder", "POST", {}, origin=self.base)
        self.assertEqual(status, 200)
        self.assertEqual(result["paths"], [folder])
        with patch("gk_coach.file_dialog.subprocess.run", return_value=completed) as run:
            choose_files("folder")
        self.assertEqual(run.call_args.args[0][-1], "--folder")

    def test_staged_upload_http_and_confirmed_import(self):
        status, _, started = self.request("/api/import-staging", "POST", {"kind": "files"}, origin=self.base)
        self.assertEqual(status, 201)
        batch = started["batch_id"]
        data = json.dumps([question(700)], ensure_ascii=False).encode("utf-8")
        status, _, uploaded = self.request(f"/api/import-staging/{batch}/files?path=one.json", "POST", raw=data, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(uploaded["file"]["bytes"], len(data))
        status, _, completed = self.request(f"/api/import-staging/{batch}/complete", "POST", {}, origin=self.base)
        self.assertEqual(status, 200)
        arguments = {**completed["arguments"], "format": "auto", "source_name": "HTTP 拖入测试", "usage_note": "原创隔离测试"}
        status, _, preview = self.request("/api/imports/preview", "POST", arguments, origin=self.base)
        self.assertTrue(preview["can_import"], preview)
        status, _, imported = self.request("/api/imports", "POST", {**arguments, "preview_token": preview["preview_token"], "confirmed": True}, origin=self.base)
        self.assertEqual(imported["imported"], 1)
        saved = self.server.service.search_questions({"query": "样例题 700"})["questions"][0]
        self.assertEqual(saved["sources"][0]["ref"], "drop:file:one.json")
        status, _, _ = self.request(f"/api/import-staging/{batch}/discard", "POST", {}, origin=self.base)
        self.assertEqual(status, 200)

    def test_staged_invalid_files_create_batch_task_before_discard(self):
        status, _, started = self.request("/api/import-staging", "POST", {"kind": "files"}, origin=self.base)
        batch = started["batch_id"]
        invalid = "# 自由格式\n第一题 拖入批量转换原创题\nA. 甲\nB. 乙\n答案: A\n".encode("utf-8")
        valid = json.dumps([question(701)], ensure_ascii=False).encode("utf-8")
        self.request(f"/api/import-staging/{batch}/files?path=bad.md", "POST", raw=invalid, origin=self.base)
        self.request(f"/api/import-staging/{batch}/files?path=valid.json", "POST", raw=valid, origin=self.base)
        _, _, staged = self.request(f"/api/import-staging/{batch}/complete", "POST", {}, origin=self.base)
        arguments = {**staged["arguments"], "format": "auto", "source_name": "拖入批量转换", "usage_note": "原创隔离测试"}
        _, _, preview = self.request("/api/imports/preview", "POST", arguments, origin=self.base)
        self.assertFalse(preview["can_import"])
        self.assertEqual(preview["conversion_kind"], "collection_normalize")
        self.assertEqual(len(preview["conversion_paths"]), 1)
        status, _, task = self.request("/api/model-tasks", "POST", {**arguments, "kind": "collection_normalize", "errors": preview["errors"], "conversion_paths": preview["conversion_paths"]}, origin=self.base)
        self.assertEqual(status, 201)
        self.assertEqual(task["source_count"], 1)
        self.assertEqual(task["sources"][0]["source_ref"], "drop:file:bad.md")
        self.request(f"/api/import-staging/{batch}/discard", "POST", {}, origin=self.base)
        source_id = task["sources"][0]["id"]
        Path(task["result_path"]).write_text(f"""## dropped-batch
来源文件: {source_id}
题干: 拖入批量转换原创题，下列哪项正确？
A. 甲
B. 乙
答案: A
解析: 原创测试解析。
考试: national
答案性质: ai
知识点: xingce.data.growth
真实性: simulated
""", encoding="utf-8")
        Path(task["source_results_path"]).write_text(json.dumps({"sources": [{"id": source_id, "status": "converted", "reason": ""}]}), encoding="utf-8")
        completed = self.server.service.complete_model_task({"task_id": task["id"]})
        result_arguments = {"path": completed["import_path"], "format": "json", "source_name": "拖入批量转换", "source_ref": str(self.data_dir), "usage_note": "原创隔离测试"}
        _, _, result_preview = self.request("/api/imports/preview", "POST", result_arguments, origin=self.base)
        self.assertTrue(result_preview["can_import"], result_preview)
        _, _, imported = self.request("/api/imports", "POST", {**result_arguments, "preview_token": result_preview["preview_token"], "confirmed": True}, origin=self.base)
        self.assertEqual(imported["imported"], 1)
        saved = self.server.service.search_questions({"query": "拖入批量转换原创题"})["questions"][0]
        self.assertEqual(saved["sources"][0]["ref"], "drop:file:bad.md")
        self.assertEqual(self.server.service.search_questions({"query": "样例题 701"})["total"], 0)

    def test_error_responses_and_log_redaction(self):
        status, _, response = self.request("/api/markdown/preprocess", "POST", {}, origin=self.base)
        self.assertEqual(status, 400)
        self.assertIn("path", response["error"])
        status, _, _ = self.request("/api/dashboard", token="é")
        self.assertEqual(status, 401)
        log = io.StringIO()
        with redirect_stderr(log):
            with urllib.request.urlopen(self.base + "/?token=fake-secret-token", timeout=10) as response:
                response.read()
        self.assertNotIn("fake-secret-token", log.getvalue())
        self.assertIn("<redacted>", log.getvalue())

    def test_invalid_requests_are_bounded(self):
        status, _, payload = self.request("/api/mocks", "POST", raw=b"{broken")
        self.assertEqual(status, 400)
        self.assertIn("JSON", payload["error"])
        try:
            status, _, _ = self.request("/api/mocks", "POST", raw=b" " * (1024 * 1024 + 1))
            self.assertEqual(status, 400)
        except (ConnectionAbortedError, ConnectionResetError):
            pass
        except urllib.error.URLError as error:
            if not isinstance(error.reason, (BrokenPipeError, ConnectionAbortedError, ConnectionResetError)):
                raise
        status, _, _ = self.request("/api/not-found")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
