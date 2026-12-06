import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from helpers import Service, import_questions, question
from gk_coach.questions import normalize_question, question_hash


V1_SCHEMA = """
CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE profile(
 id INTEGER PRIMARY KEY CHECK(id=1), exam_type TEXT NOT NULL DEFAULT 'national' CHECK(exam_type IN('national','provincial')),
 region TEXT, target_year INTEGER, daily_minutes INTEGER NOT NULL DEFAULT 60,
 stage TEXT NOT NULL DEFAULT 'foundation', modules_json TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL);
CREATE TABLE taxonomy(
 id TEXT NOT NULL, version TEXT NOT NULL, parent_id TEXT, name TEXT NOT NULL, module TEXT NOT NULL,
 aliases_json TEXT NOT NULL, source TEXT NOT NULL, license TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(id, version));
CREATE TABLE questions(
 id TEXT PRIMARY KEY, stem TEXT NOT NULL, options_json TEXT NOT NULL,
 question_type TEXT NOT NULL, exam_type TEXT NOT NULL CHECK(exam_type IN('national','provincial')),
 year INTEGER, region TEXT, session TEXT, material_id TEXT, material TEXT, difficulty INTEGER,
 origin TEXT NOT NULL, assets_json TEXT NOT NULL, usage_note TEXT NOT NULL, license TEXT,
 share_allowed INTEGER NOT NULL, content_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE question_sources(
 id TEXT PRIMARY KEY, question_id TEXT NOT NULL REFERENCES questions(id), name TEXT NOT NULL,
 ref TEXT NOT NULL, usage_note TEXT NOT NULL, license TEXT, recorded_at TEXT NOT NULL);
CREATE TABLE answers(
 id TEXT PRIMARY KEY, question_id TEXT NOT NULL REFERENCES questions(id), answer_json TEXT NOT NULL,
 explanation TEXT NOT NULL, answer_type TEXT NOT NULL, version TEXT NOT NULL, credibility_note TEXT NOT NULL,
 source_name TEXT NOT NULL, source_ref TEXT NOT NULL, recorded_at TEXT NOT NULL, answer_hash TEXT NOT NULL UNIQUE);
CREATE TABLE question_tags(question_id TEXT NOT NULL REFERENCES questions(id), taxonomy_id TEXT NOT NULL, is_primary INTEGER NOT NULL);
CREATE TABLE mocks(
 id TEXT PRIMARY KEY, title TEXT NOT NULL, status TEXT NOT NULL, filters_json TEXT NOT NULL,
 time_limit_seconds INTEGER NOT NULL, started_at TEXT NOT NULL, expires_at TEXT NOT NULL,
 finished_at TEXT, correct_count INTEGER, scored_count INTEGER, score REAL);
CREATE TABLE mock_items(
 mock_id TEXT NOT NULL REFERENCES mocks(id), question_id TEXT NOT NULL REFERENCES questions(id),
 position INTEGER NOT NULL, snapshot_json TEXT NOT NULL, answer_snapshot_json TEXT);
CREATE TABLE attempts(
 id TEXT PRIMARY KEY, mock_id TEXT NOT NULL REFERENCES mocks(id), question_id TEXT NOT NULL REFERENCES questions(id),
 answer_json TEXT, status TEXT NOT NULL, is_correct INTEGER, duration_seconds INTEGER NOT NULL,
 confidence INTEGER, marked INTEGER NOT NULL, error_cause TEXT, answer_version TEXT,
 created_at TEXT NOT NULL, submitted_at TEXT NOT NULL);
"""


class ExamTypeTests(unittest.TestCase):
    def test_v1_migration_preserves_history_and_expands_types(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "learning.db"
            connection = sqlite3.connect(path)
            connection.executescript(V1_SCHEMA)
            connection.execute("INSERT INTO schema_migrations VALUES(1, '2026-01-01')")
            connection.execute("INSERT INTO profile(id, exam_type, updated_at) VALUES(1, 'national', '2026-01-01')")
            connection.execute(
                """INSERT INTO questions(id, stem, options_json, question_type, exam_type, year, origin,
                assets_json, usage_note, share_allowed, content_hash, created_at, updated_at)
                VALUES('q1', '历史题', '[{"key":"A","text":"甲"}]', 'single', 'national', 2025,
                'simulated', '[]', '测试', 0, 'legacy-hash', '2026-01-01', '2026-01-01')"""
            )
            connection.execute("INSERT INTO mocks(id, title, status, filters_json, time_limit_seconds, started_at, expires_at, finished_at, correct_count, scored_count, score) VALUES('m1', '历史模考', 'finished', '{}', 600, '2026-01-01', '2026-01-01', '2026-01-01', 1, 1, 100)")
            connection.execute("INSERT INTO mock_items VALUES('m1', 'q1', 1, '{\"id\":\"q1\",\"stem\":\"历史题\",\"taxonomy\":[]}', '{\"id\":\"a1\",\"answer_json\":\"[\\\"A\\\"]\",\"explanation\":\"\",\"answer_type\":\"official\",\"version\":\"1\",\"credibility_note\":\"\",\"source_name\":\"旧题源\",\"source_ref\":\"old\",\"recorded_at\":\"2026-01-01\"}')")
            connection.execute("INSERT INTO attempts(id, mock_id, question_id, answer_json, status, is_correct, duration_seconds, marked, created_at, submitted_at) VALUES('at1', 'm1', 'q1', '[\"A\"]', 'answered', 1, 30, 0, '2026-01-01', '2026-01-01')")
            connection.commit()
            connection.close()

            service = Service(Path(directory))
            history = service.get_mock({"mock_id": "m1", "include_answers": True})
            self.assertEqual(history["score"], 100)
            self.assertEqual(service.search_questions({})["questions"][0]["exam_name"], "国考")
            with service.db.read() as migrated:
                self.assertEqual(migrated.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(migrated.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 7)
                self.assertIsNone(migrated.execute("SELECT archived_at FROM questions WHERE id = 'q1'").fetchone()[0])

            other = question(2, exam_type="other", exam_name="军队文职", syllabus_version="2026")
            result = import_questions(service, directory, [other], name="other.json")
            self.assertEqual(result["imported"], 1)
            found = service.search_questions({"exam_type": "other"})
            self.assertEqual(found["total"], 1)
            self.assertEqual(found["questions"][0]["exam_name"], "军队文职")
            self.assertEqual(found["questions"][0]["syllabus_version"], "2026")
            with self.assertRaises(ValueError):
                service.configure_profile({"exam_type": "other"})
            profile = service.configure_profile({"exam_type": "other", "exam_name": "公务员遴选（中央机关）", "syllabus_version": "2026"})
            self.assertEqual(profile["profile"]["exam_name"], "公务员遴选（中央机关）")

    def test_other_requires_name_and_hash_separates_exam_families(self):
        base = question(1, exam_name="同名考试", syllabus_version="2026")
        with self.assertRaises(ValueError):
            normalize_question({**base, "exam_type": "other", "exam_name": None}, {"source_name": "测试", "source_ref": "test", "usage_note": "测试"})
        linxuan = normalize_question({**base, "exam_type": "linxuan"}, {"source_name": "测试", "source_ref": "test", "usage_note": "测试"})
        public = normalize_question({**base, "exam_type": "public_institution"}, {"source_name": "测试", "source_ref": "test", "usage_note": "测试"})
        self.assertNotEqual(linxuan["content_hash"], public["content_hash"])
        self.assertNotEqual(question_hash(linxuan), question_hash(public))


if __name__ == "__main__":
    unittest.main()
