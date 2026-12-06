import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from helpers import Service, answer_mock, import_questions, question


class PackTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.alice = Service(root / "alice")
        self.bob = Service(root / "bob")
        imported = import_questions(self.alice, root, [question(1)], name="pack-source.json")
        self.question_id = imported["question_ids"][0]
        self.card = self.alice.save_knowledge_card({
            "concept": "基期量", "content": "现期量 ÷（1 + 增长率）。", "pitfalls": "注意增长率正负号",
            "source_name": "Alice 原创", "source_ref": "local:alice:base", "author": "Alice",
            "license": "CC-BY-4.0", "taxonomy_ids": ["data.analysis"], "question_ids": [self.question_id],
        })["card"]
        self.alice.save_private_note({"card_id": self.card["id"], "body": "ALICE_PRIVATE_CARD_NOTE"})
        self.alice.save_private_note({"question_id": self.question_id, "body": "ALICE_PRIVATE_QUESTION_NOTE"})

    def tearDown(self):
        self.temporary.cleanup()

    def export_pack(self, version="1.0.0", label="pack", file_format="directory", service=None, card_id=None):
        service = service or self.alice
        arguments = {
            "card_ids": [card_id or self.card["id"]], "question_ids": [self.question_id],
            "include_taxonomy_ids": ["data.analysis"], "pack_name": "资料分析原创包",
            "author": "Alice", "version": version, "license": "CC-BY-4.0",
        }
        with service.db.read() as connection:
            arguments["include_answer_ids"] = [row[0] for row in connection.execute("SELECT id FROM answers WHERE question_id = ?", (self.question_id,))]
        preview = service.preview_knowledge_pack_export(arguments)
        self.assertTrue(preview["can_export"], preview)
        output = Path(self.temporary.name) / f"{label}-{version}.{ 'zip' if file_format == 'zip' else 'dir'}"
        result = service.export_knowledge_pack({**arguments, "output_path": str(output), "format": file_format, "preview_token": preview["preview_token"], "confirmed": True})
        return output, preview, result

    def import_pack(self, service, path, strategy="keep_local"):
        preview = service.preview_knowledge_pack_import({"path": str(path)})
        self.assertTrue(preview["can_import"], preview)
        result = service.import_knowledge_pack({"path": str(path), "preview_token": preview["preview_token"], "confirmed": True, "conflict_strategy": strategy})
        return preview, result

    def test_round_trip_zip_idempotency_and_privacy(self):
        directory, preview, _ = self.export_pack()
        self.assertEqual(preview["private_data_excluded"]["private_notes_total"], 2)
        self.assertIn("possible_local_path", {finding["type"] for finding in preview["sensitive_findings"]})
        all_text = b"".join(path.read_bytes() for path in directory.rglob("*") if path.is_file()).decode("utf-8", errors="ignore")
        self.assertNotIn("ALICE_PRIVATE_CARD_NOTE", all_text)
        self.assertNotIn("ALICE_PRIVATE_QUESTION_NOTE", all_text)
        imported_preview, result = self.import_pack(self.bob, directory)
        self.assertEqual(imported_preview["counts"]["new"], 2)
        self.assertEqual(result["results"]["knowledge_cards"], 1)
        self.assertEqual(result["results"]["questions"], 1)
        self.assertEqual(self.bob.search_knowledge({"query": "基期量"})["total"], 1)
        self.assertEqual(self.bob.search_questions({})["total"], 1)
        self.assertEqual(self.bob.get_due_reviews({})["total"], 1)
        second_preview, second = self.import_pack(self.bob, directory)
        self.assertEqual(second_preview["counts"]["same"], 2)
        self.assertEqual(second["results"]["same"], 2)
        self.assertEqual(self.bob.search_knowledge({})["total"], 1)
        archive, _, _ = self.export_pack(label="zip-pack", file_format="zip")
        self.assertEqual(list(Path(self.temporary.name).glob(".zip-pack-1.0.0.zip.*")), [])
        zip_preview, _ = self.import_pack(self.bob, archive)
        self.assertEqual(zip_preview["counts"]["same"], 2)

    def test_export_token_is_stable_across_seconds(self):
        with patch("gk_coach.packs.utc_now", side_effect=["2026-01-01T00:00:00+00:00", "2026-01-01T00:00:01+00:00"]):
            directory, preview, result = self.export_pack(label="delayed")
        self.assertTrue(result["ok"])
        self.assertTrue((directory / "manifest.json").is_file())

    def test_answer_versions_require_explicit_export_selection(self):
        root = Path(self.temporary.name)
        original = self.alice.search_questions({})["questions"][0]["answers"][0]
        import_questions(
            self.alice, root, [question(1, answer="B", answer_version="private-v2", explanation="仅限本地的第二答案")],
            name="private-answer.json", source_ref="local:private-answer", allow_redistribution=False, license=None,
        )
        arguments = {"question_ids": [self.question_id], "include_taxonomy_ids": ["data.analysis"], "pack_name": "答案授权选择", "author": "Alice"}
        preview = self.alice.preview_knowledge_pack_export(arguments)
        self.assertFalse(preview["can_export"])
        self.assertTrue(preview["answer_selection"]["required"])
        self.assertEqual(preview["answer_selection"]["available"], 2)
        self.assertTrue(all("answer" not in answer and "explanation" not in answer for answer in preview["available_answer_versions"]))
        without_answers = self.alice.preview_knowledge_pack_export({**arguments, "include_answer_ids": []})
        self.assertTrue(without_answers["can_export"], without_answers)
        output = root / "without-answers"
        self.alice.export_knowledge_pack({**arguments, "include_answer_ids": [], "output_path": str(output), "preview_token": without_answers["preview_token"], "confirmed": True})
        exported = json.loads((output / "questions" / "questions.jsonl").read_text(encoding="utf-8").strip())
        self.assertEqual(exported["answers"], [])
        selected = self.alice.preview_knowledge_pack_export({**arguments, "include_answer_ids": [original["id"]]})
        self.assertTrue(selected["can_export"], selected)
        files, _ = self.alice._build_pack({**arguments, "include_answer_ids": [original["id"]]})
        content = files["questions/questions.jsonl"].decode("utf-8")
        self.assertNotIn("仅限本地的第二答案", content)
        with self.assertRaisesRegex(ValueError, "不存在的答案"):
            self.alice.preview_knowledge_pack_export({**arguments, "include_answer_ids": ["missing"]})

    def test_duplicate_import_does_not_raise_share_permission(self):
        root = Path(self.temporary.name)
        first = import_questions(
            self.alice, root, [question(99)], name="private-question.json",
            allow_redistribution=False, license=None,
        )
        question_id = first["question_ids"][0]
        second = import_questions(self.alice, root, [question(99)], name="private-question.json")
        self.assertEqual(second["duplicates"], 1)
        saved = self.alice.search_questions({"query": "样例题 99"})["questions"][0]
        self.assertFalse(saved["share_allowed"])
        self.assertIsNone(saved["license"])
        preview = self.alice.preview_knowledge_pack_export({"question_ids": [question_id], "pack_name": "越权检查", "author": "Alice", "include_answer_ids": []})
        self.assertFalse(preview["can_export"])

    def test_zip_export_never_replaces_a_late_existing_output(self):
        original_link = os.link
        def competing_create(source, target):
            Path(target).write_bytes(b"concurrent-local-file")
            return original_link(source, target)
        with patch("gk_coach.packs.os.link", side_effect=competing_create):
            with self.assertRaisesRegex(ValueError, "输出路径已存在"):
                self.export_pack(label="late-output", file_format="zip")
        output = Path(self.temporary.name) / "late-output-1.0.0.zip"
        self.assertEqual(output.read_bytes(), b"concurrent-local-file")

    def test_explicit_note_export(self):
        arguments = {
            "card_ids": [self.card["id"]], "include_notes_for": [self.card["id"]],
            "include_taxonomy_ids": ["data.analysis"], "pack_name": "明确批注包", "author": "Alice",
        }
        preview = self.alice.preview_knowledge_pack_export(arguments)
        self.assertEqual(preview["personal_notes_explicitly_included"], 1)
        self.assertEqual(preview["question_notes_included"], 0)
        output = Path(self.temporary.name) / "with-note"
        self.alice.export_knowledge_pack({**arguments, "output_path": str(output), "preview_token": preview["preview_token"], "confirmed": True})
        text = (output / "knowledge" / f"{self.card['id']}.md").read_text(encoding="utf-8")
        self.assertIn("ALICE_PRIVATE_CARD_NOTE", text)
        self.assertNotIn("ALICE_PRIVATE_QUESTION_NOTE", text)

    def test_pack_import_preserves_existing_share_permission(self):
        root = Path(self.temporary.name)
        import_questions(
            self.bob, root, [question(1, id=self.question_id, answer="B", answer_version="private-local")],
            name="private-local.json", source_ref="local:private", allow_redistribution=False, license=None,
        )
        pack, _, _ = self.export_pack(label="permission-preservation")
        preview = self.bob.preview_knowledge_pack_import({"path": str(pack)})
        record = next(item for item in preview["records"] if item["type"] == "question")
        self.assertTrue(record["share_permission_preserved"])
        self.assertEqual(preview["share_permission_policy"], "existing_questions_keep_local")
        self.import_pack(self.bob, pack, "import")
        saved = self.bob.search_questions({})["questions"][0]
        self.assertFalse(saved["share_allowed"])
        self.assertEqual(saved["license"], "CC-BY-4.0")
        self.assertEqual([answer["version"] for answer in saved["answers"]], ["v1"])

    def test_local_conflict_keep_copy_and_adopt(self):
        base, _, _ = self.export_pack(version="1.0.0", label="base")
        self.import_pack(self.bob, base)
        common = {
            "concept": "基期量", "pitfalls": "注意符号", "source_name": "原创", "source_ref": "local:edit",
            "author": "Editor", "license": "CC-BY-4.0", "taxonomy_ids": ["data.analysis"],
        }
        self.bob.save_knowledge_card({**common, "id": self.card["id"], "content": "Bob 的本地修改"})
        self.alice.save_knowledge_card({**common, "id": self.card["id"], "content": "Alice 的新版本", "question_ids": [self.question_id]})
        updated, _, _ = self.export_pack(version="1.0.1", label="updated")
        preview = self.bob.preview_knowledge_pack_import({"path": str(updated)})
        statuses = {item["type"]: item["status"] for item in preview["records"]}
        self.assertEqual(statuses["knowledge_card"], "conflict")
        self.import_pack(self.bob, updated, "keep_local")
        self.assertEqual(self.bob.search_knowledge({})["cards"][0]["content"], "Bob 的本地修改")
        self.import_pack(self.bob, updated, "keep_both")
        self.assertEqual(self.bob.search_knowledge({})["total"], 2)
        self.import_pack(self.bob, updated, "keep_both")
        self.assertEqual(self.bob.search_knowledge({})["total"], 2)
        self.import_pack(self.bob, updated, "import")
        cards = self.bob.search_knowledge({"query": "Alice 的新版本"})["cards"]
        self.assertEqual(len(cards), 2)

    def test_same_card_import_adds_explicit_notes_idempotently(self):
        pack, _, _ = self.export_pack(label="card-without-notes")
        self.import_pack(self.bob, pack)
        with self.bob.db.read() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM private_notes WHERE card_id = ?", (self.card["id"],)).fetchone()[0], 0)
        arguments = {
            "card_ids": [self.card["id"]], "question_ids": [self.question_id],
            "include_answer_ids": [self.alice.search_questions({})["questions"][0]["answers"][0]["id"]],
            "include_notes_for": [self.card["id"]],
            "include_taxonomy_ids": ["data.analysis"], "pack_name": "同卡片补批注", "author": "Alice",
        }
        preview = self.alice.preview_knowledge_pack_export(arguments)
        self.assertTrue(preview["can_export"], preview)
        output = Path(self.temporary.name) / "same-card-notes"
        self.alice.export_knowledge_pack({**arguments, "output_path": str(output), "preview_token": preview["preview_token"], "confirmed": True})
        imported_preview, _ = self.import_pack(self.bob, output)
        self.assertEqual(next(item["status"] for item in imported_preview["records"] if item["type"] == "knowledge_card"), "same")
        self.import_pack(self.bob, output)
        with self.bob.db.read() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM private_notes WHERE card_id = ?", (self.card["id"],)).fetchone()[0], 1)

    def test_keep_both_same_content_merges_sources_and_answers(self):
        root = Path(self.temporary.name)
        local_id = "66666666-6666-4666-8666-666666666666"
        import_questions(
            self.bob, root, [question(1, id=local_id, answer="B", answer_version="local-version")],
            name="same-content-local.json", source_ref="local:merge-source",
        )
        pack, _, _ = self.export_pack(label="same-content-pack")
        preview = self.bob.preview_knowledge_pack_import({"path": str(pack)})
        record = next(item for item in preview["records"] if item["type"] == "question")
        self.assertEqual(record["status"], "conflict")
        self.assertEqual(record["keep_both_action"], "merge")
        _, result = self.import_pack(self.bob, pack, "keep_both")
        self.assertEqual(result["results"]["merged"], 1)
        saved = self.bob.search_questions({})["questions"]
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["id"], local_id)
        self.assertEqual({answer["version"] for answer in saved[0]["answers"]}, {"v1", "local-version"})
        self.assertIn("local:merge-source", {source["ref"] for source in saved[0]["sources"]})
        self.assertTrue(any(source["ref"].startswith("pack:") for source in saved[0]["sources"]))
        self.import_pack(self.bob, pack, "keep_both")
        self.assertEqual(len(self.bob.search_questions({})["questions"][0]["answers"]), 2)

    def test_path_traversal_zip_bomb_and_secret_are_rejected(self):
        malicious = Path(self.temporary.name) / "traversal.zip"
        with zipfile.ZipFile(malicious, "w") as archive:
            archive.writestr("../outside.md", "bad")
        with self.assertRaises(ValueError):
            self.bob.preview_knowledge_pack_import({"path": str(malicious)})
        valid, _, _ = self.export_pack(label="bomb-base")
        bomb = Path(self.temporary.name) / "bomb.zip"
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in valid.rglob("*"):
                if path.is_file():
                    archive.write(path, path.relative_to(valid).as_posix())
            archive.writestr("knowledge/huge.md", b"0" * (11 * 1024 * 1024))
        with self.assertRaises(ValueError):
            self.bob.preview_knowledge_pack_import({"path": str(bomb)})
        secret_card = self.alice.save_knowledge_card({
            "concept": "危险内容", "content": 'api_key = "abcdefghijklmn"', "source_name": "测试",
            "source_ref": "local:secret", "author": "Alice", "license": "CC-BY-4.0",
        })["card"]
        preview = self.alice.preview_knowledge_pack_export({"card_ids": [secret_card["id"]], "pack_name": "secret", "author": "Alice"})
        self.assertFalse(preview["can_export"])

    def test_transaction_rolls_back_after_partial_work(self):
        pack, _, _ = self.export_pack(label="rollback")
        preview = self.bob.preview_knowledge_pack_import({"path": str(pack)})
        with patch.object(self.bob, "_store_card", side_effect=RuntimeError("simulated failure")):
            with self.assertRaises(RuntimeError):
                self.bob.import_knowledge_pack({"path": str(pack), "preview_token": preview["preview_token"], "confirmed": True})
        self.assertEqual(self.bob.search_knowledge({})["total"], 0)
        self.assertEqual(self.bob.search_questions({})["total"], 0)
    def test_question_local_answers_survive_default_reimport(self):
        pack, _, _ = self.export_pack(label="question-conflict")
        self.import_pack(self.bob, pack)
        root = Path(self.temporary.name)
        import_questions(self.bob, root, [question(1, answer="B", answer_type="official", answer_version="local-check")], name="local-answer.json", source_ref="local:bob-check")
        preview, result = self.import_pack(self.bob, pack)
        question_record = next(item for item in preview["records"] if item["type"] == "question")
        self.assertEqual(question_record["status"], "conflict")
        self.assertEqual(result["results"]["kept_local"], 1)
        saved = self.bob.search_questions({"query": "样例题 1"})["questions"][0]
        self.assertEqual(len(saved["answers"]), 2)
        self.assertIn("local:bob-check", {source["ref"] for source in saved["sources"]})
        self.import_pack(self.bob, pack, "import")
        overwritten = self.bob.search_questions({"query": "样例题 1"})["questions"][0]
        self.assertEqual(len(overwritten["answers"]), 1)

    def test_pack_version_only_change_does_not_rewrite_question(self):
        base, _, _ = self.export_pack(version="1.0.0", label="version-base")
        self.import_pack(self.bob, base)
        updated, _, _ = self.export_pack(version="1.0.1", label="version-next")
        preview, result = self.import_pack(self.bob, updated)
        self.assertEqual(next(item["status"] for item in preview["records"] if item["type"] == "question"), "same")
        self.assertEqual(result["results"]["same"], 2)
        root = Path(self.temporary.name)
        import_questions(self.bob, root, [question(1, answer="B", answer_version="local-check")], name="version-local.json", source_ref="local:version-check")
        preview, result = self.import_pack(self.bob, updated)
        self.assertEqual(next(item["status"] for item in preview["records"] if item["type"] == "question"), "conflict")
        self.assertEqual(result["results"]["kept_local"], 1)
        self.assertEqual(len(self.bob.search_questions({"query": "样例题 1"})["questions"][0]["answers"]), 2)


if __name__ == "__main__":
    unittest.main()
