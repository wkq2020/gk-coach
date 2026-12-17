import json
import sqlite3
from pathlib import Path

from . import PLUGIN_VERSION
from .affairs import AffairsMixin
from .backup import BackupMixin
from .daily_practice import DailyPracticeMixin
from .db import Database, SCHEMA_VERSION
from .deletions import DeletionMixin
from .favorites import FavoriteMixin
from .knowledge import KnowledgeMixin
from .learning import LearningMixin
from .model_task_mixin import ModelTaskMixin
from .packs import PackImportMixin, PackMixin
from .question_collections import QuestionCollectionMixin
from .question_generation import QuestionGenerationMixin
from .questions import QuestionsMixin
from .source_metadata import SourceMetadataMixin
from .task_management import TaskManagementMixin
from .taxonomy import EXAM_TYPES, seed_taxonomy
from .tool_schemas import TOOLS
from .util import CoachError, clean_text, default_data_dir, json_value, positive_int, utc_now
from .wrong_analysis import WrongAnalysisMixin


class Service(DailyPracticeMixin, QuestionGenerationMixin, FavoriteMixin, TaskManagementMixin, DeletionMixin, SourceMetadataMixin, WrongAnalysisMixin, QuestionCollectionMixin, QuestionsMixin, LearningMixin, KnowledgeMixin, AffairsMixin, ModelTaskMixin, PackMixin, PackImportMixin, BackupMixin):
    def __init__(self, data_dir=None):
        self.data_dir = default_data_dir() if data_dir is None else Path(data_dir).expanduser()
        self.db = Database(self.data_dir / "learning.db")
        with self.db.transaction() as connection:
            seed_taxonomy(connection)

    def call(self, name, arguments):
        if name not in {tool["name"] for tool in TOOLS}:
            raise CoachError(f"未知工具：{name}")
        return getattr(self, name)(arguments)

    def health(self, arguments):
        with self.db.read() as connection:
            counts = {}
            for table in ("questions", "knowledge_cards", "mocks", "attempts", "favorite_questions", "reviews", "current_affairs", "daily_practice_activities"):
                counts[table] = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        return {
            "ok": integrity == "ok",
            "plugin_version": PLUGIN_VERSION,
            "schema_version": SCHEMA_VERSION,
            "data_dir": str(self.data_dir),
            "integrity": integrity,
            "counts": counts,
            "external_network_required": False,
        }

    def configure_profile(self, arguments):
        allowed = {"exam_type", "exam_name", "syllabus_version", "region", "target_year", "daily_minutes", "stage"}
        exam_type = arguments.get("exam_type")
        if exam_type is not None and exam_type not in EXAM_TYPES:
            raise CoachError("不支持的目标考试类型")
        if exam_type == "other" and not arguments.get("exam_name"):
            raise CoachError("目标考试为 other 时必须明确 exam_name")
        values = {key: value for key, value in arguments.items() if key in allowed}
        for key, maximum in (("exam_name", 200), ("syllabus_version", 100), ("region", 100)):
            if key in values:
                values[key] = clean_text(values[key], {"exam_name": "考试名称", "syllabus_version": "考纲版本", "region": "地区"}[key], required=False, max_length=maximum)
        if "target_year" in values:
            values["target_year"] = positive_int(values["target_year"], "target_year", 2000, 2200)
        if "daily_minutes" in values:
            values["daily_minutes"] = positive_int(values["daily_minutes"], "daily_minutes", 1, 1440)
        if "stage" in values and values["stage"] not in {"foundation", "practice", "sprint"}:
            raise CoachError("stage 仅支持 foundation、practice 或 sprint")
        if exam_type and "exam_name" not in arguments:
            values["exam_name"] = EXAM_TYPES[exam_type]
        if "modules" in arguments:
            if not isinstance(arguments["modules"], list) or not all(isinstance(item, str) for item in arguments["modules"]):
                raise CoachError("modules 必须是字符串数组")
            values["modules_json"] = json.dumps(arguments["modules"], ensure_ascii=False)
        if not values:
            raise CoachError("至少提供一个要修改的档案字段")
        values["updated_at"] = utc_now()
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self.db.transaction() as connection:
            current = connection.execute("SELECT exam_type, exam_name FROM profile WHERE id = 1").fetchone()
            target_type = values.get("exam_type", current["exam_type"])
            target_name = values.get("exam_name", current["exam_name"])
            if target_type == "other" and (not isinstance(target_name, str) or not target_name.strip()):
                raise CoachError("目标考试为 other 时考试名称不能为空")
            connection.execute(
                f"UPDATE profile SET {assignments} WHERE id = 1",
                tuple(values.values()),
            )
        return self.get_profile({})

    def get_profile(self, arguments):
        with self.db.read() as connection:
            row = connection.execute("SELECT * FROM profile WHERE id = 1").fetchone()
        result = dict(row)
        result["modules"] = json_value(result.pop("modules_json"), [])
        result.pop("id", None)
        return {"ok": True, "profile": result}

