import json
import tempfile
import unittest
from pathlib import Path

from helpers import Service, answer_mock, import_questions, question


class BackupTests(unittest.TestCase):
    def test_private_backup_restores_scores_relations_and_reviews(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = Service(root / "source")
            imported = import_questions(source, root, [question(1), question(2)])
            started = source.start_mock({"count": 2, "time_limit_seconds": 600, "question_ids": imported["question_ids"]})
            answer_mock(source, started["mock_id"], started["items"], ["A", "B"])
            finished = source.finish_mock({"mock_id": started["mock_id"]})
            card = source.save_knowledge_card({
                "concept": "备份卡片", "content": "私人学习内容", "source_name": "原创", "source_ref": "local:backup",
                "author": "Tester", "license": "CC-BY-4.0", "question_ids": [imported["question_ids"][0]],
            })["card"]
            source.save_private_note({"card_id": card["id"], "body": "私人批注"})
            source.submit_review({"card_id": card["id"], "rating": "good", "date": "2026-12-02"})
            backup_path = root / "private-backup.json"
            exported = source.export_private_backup({"output_path": str(backup_path), "confirmed": True})
            self.assertEqual(exported["visibility"], "private")
            target = Service(root / "target")
            restored = target.restore_private_backup({"path": str(backup_path), "confirmation": "RESTORE"})
            self.assertTrue(restored["restored"])
            self.assertEqual(target.get_mock({"mock_id": started["mock_id"]})["score"], finished["score"])
            self.assertEqual(target.search_knowledge({})["total"], 1)
            self.assertEqual(target.search_questions({})["total"], 2)
            self.assertEqual(target.get_due_reviews({"date": "2026-12-03"})["total"], 1)
            with target.db.read() as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 2)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM private_notes").fetchone()[0], 1)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            with self.assertRaises(ValueError):
                target.restore_private_backup({"path": str(backup_path), "confirmation": "RESTORE"})
            self.assertEqual(target.get_mock({"mock_id": started["mock_id"]})["score"], finished["score"])

    def test_restore_requires_explicit_confirmation_and_valid_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = Service(root / "data")
            backup = root / "invalid.json"
            backup.write_text('{"format":"gk-coach-private-backup"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                service.restore_private_backup({"path": str(backup), "confirmation": "RESTORE"})
            with self.assertRaises(ValueError):
                service.restore_private_backup({"path": str(backup), "confirmation": "yes"})
    def test_backup_export_uses_a_consistent_snapshot_during_a_write(self):
        from contextlib import contextmanager
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = Service(root / "source")
            imported = import_questions(source, root, [question(3)])
            original_read = source.db.read
            injected = []
            class ConnectionProxy:
                def __init__(self, connection):
                    self.connection = connection
                def execute(self, sql, *args):
                    cursor = self.connection.execute(sql, *args)
                    if sql == "SELECT * FROM mocks" and not injected:
                        injected.append(True)
                        started = source.start_mock({"count": 1, "time_limit_seconds": 60, "question_ids": imported["question_ids"]})
                        source.submit_answer({"mock_id": started["mock_id"], "question_id": imported["question_ids"][0], "answer": ["A"], "duration_seconds": 1})
                        source.finish_mock({"mock_id": started["mock_id"]})
                    return cursor
            @contextmanager
            def controlled_read(snapshot=False):
                with original_read(snapshot=snapshot) as connection:
                    yield ConnectionProxy(connection)
            output = root / "snapshot.json"
            with patch.object(source.db, "read", controlled_read):
                source.export_private_backup({"output_path": str(output), "confirmed": True})
            self.assertTrue(injected)
            backup = json.loads(output.read_text(encoding="utf-8"))
            mock_ids = {row["id"] for row in backup["tables"]["mocks"]}
            self.assertTrue(all(row["mock_id"] in mock_ids for row in backup["tables"]["attempts"]))


if __name__ == "__main__":
    unittest.main()
