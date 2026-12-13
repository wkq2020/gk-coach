import json
from pathlib import Path

from . import PLUGIN_VERSION
from .db import SCHEMA_VERSION
from .util import CoachError, atomic_write_text, utc_now


TABLES = [
    "profile", "taxonomy", "questions", "question_sources", "answers", "question_tags",
    "knowledge_cards", "card_tags", "card_revisions", "card_question_links", "private_notes",
    "reviews", "review_events", "mocks", "mock_items", "attempts", "hidden_wrong_questions", "favorite_questions", "study_tasks",
    "current_affairs", "affair_versions", "affair_tags", "imported_packages", "imported_objects", "daily_practice_activities",
]

PRIVATE_TABLES = [
    "questions", "question_sources", "answers", "question_tags", "knowledge_cards", "card_tags",
    "card_revisions", "card_question_links", "private_notes", "reviews", "review_events", "mocks",
    "mock_items", "attempts", "hidden_wrong_questions", "favorite_questions", "study_tasks", "current_affairs", "affair_versions", "affair_tags",
    "imported_packages", "imported_objects", "daily_practice_activities",
]


class BackupMixin:
    def export_private_backup(self, arguments):
        if arguments.get("confirmed") is not True:
            raise CoachError("私人备份包含成绩、笔记和排程，必须 confirmed=true")
        output = Path(arguments["output_path"]).expanduser()
        if output.exists():
            raise CoachError("备份路径已存在；为避免覆盖，请选择新路径")
        with self.db.read(snapshot=True) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise CoachError(f"数据库完整性检查失败：{integrity}")
            tables = {}
            for table in TABLES:
                tables[table] = [dict(row) for row in connection.execute(f"SELECT * FROM {table}")]
        backup = {
            "format": "gk-coach-private-backup", "format_version": "1.0",
            "plugin_version": PLUGIN_VERSION, "schema_version": SCHEMA_VERSION, "exported_at": utc_now(),
            "visibility": "private", "warning": "包含私人学习数据，不得作为公开知识包分享；不包含 assets/objects 中的图片二进制，迁移时需另外保留资源目录",
            "asset_files_included": False,
            "counts": {table: len(rows) for table, rows in tables.items()}, "tables": tables,
        }
        atomic_write_text(output, json.dumps(backup, ensure_ascii=False, indent=2) + "\n")
        return {"ok": True, "output_path": str(output), "visibility": "private", "counts": backup["counts"], "asset_files_included": False, "uploaded": False}

    def restore_private_backup(self, arguments):
        if arguments.get("confirmation") != "RESTORE":
            raise CoachError("恢复必须准确提供 confirmation=RESTORE")
        source = Path(arguments["path"]).expanduser()
        if not source.is_file():
            raise FileNotFoundError(f"备份文件不存在：{source}")
        if source.stat().st_size > 200 * 1024 * 1024:
            raise CoachError("私人备份文件超过 200 MB 限制")
        try:
            backup = json.loads(source.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as error:
            raise CoachError("私人备份 JSON 损坏") from error
        if not isinstance(backup, dict) or backup.get("format") != "gk-coach-private-backup" or backup.get("format_version") != "1.0":
            raise CoachError("不是受支持的 gk-coach 私人备份")
        if backup.get("schema_version") != SCHEMA_VERSION:
            raise CoachError(f"备份 schema 版本 {backup.get('schema_version')} 与当前 {SCHEMA_VERSION} 不一致，请先使用对应版本迁移")
        tables = backup.get("tables")
        if not isinstance(tables, dict) or set(tables) != set(TABLES):
            raise CoachError("备份表清单不完整或包含未知表")
        for table in TABLES:
            if not isinstance(tables[table], list) or not all(isinstance(row, dict) for row in tables[table]):
                raise CoachError(f"备份表数据无效：{table}")
            if backup.get("counts", {}).get(table) != len(tables[table]):
                raise CoachError(f"备份记录计数不一致：{table}")
        with self.db.transaction() as connection:
            for table in PRIVATE_TABLES:
                count = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                if count:
                    raise CoachError(f"目标数据库不是空库（{table} 有 {count} 条），已拒绝覆盖；请配置新的 GK_COACH_DATA_DIR 后恢复")
            for table in TABLES:
                expected_columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
                for row in tables[table]:
                    if set(row) != expected_columns:
                        raise CoachError(f"备份列与当前 schema 不一致：{table}")
                    if any(isinstance(value, (dict, list)) for value in row.values()):
                        raise CoachError(f"备份包含非法嵌套值：{table}")
                if table == "profile":
                    connection.execute("DELETE FROM profile")
                if table == "taxonomy":
                    connection.execute("DELETE FROM taxonomy")
                for row in tables[table]:
                    columns = list(row)
                    placeholders = ",".join("?" for _ in columns)
                    connection.execute(
                        f"INSERT INTO {table} ({','.join(columns)}) VALUES ({placeholders})",
                        [row[column] for column in columns],
                    )
            for table in TABLES:
                actual = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                if actual != len(tables[table]):
                    raise CoachError(f"恢复后计数校验失败：{table}")
            foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
            if foreign_keys:
                raise CoachError("恢复后关联关系校验失败，事务已回滚")
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise CoachError("恢复后数据库完整性检查失败，事务已回滚")
        return {"ok": True, "restored": True, "counts": backup["counts"], "foreign_keys": "ok", "integrity": integrity, "message": "私人数据库备份已恢复到空数据库；图片资源文件不在 JSON 中，需另外保留资源目录"}
