import json
from pathlib import Path

from .conversion_rules import DOCUMENT_FORMATS, STRUCTURED_FORMATS, conversion_rules, default_conversion_kind, source_format
from .model_tasks import MAX_COLLECTION_RESULT_BYTES, MAX_RESULT_BYTES, ModelTaskStore
from .util import CoachError


class ModelTaskMixin:
    @property
    def model_tasks(self):
        if not hasattr(self, "_model_task_store"):
            self._model_task_store = ModelTaskStore(self.data_dir)
        return self._model_task_store

    def create_model_task(self, arguments):
        kind = arguments.get("kind")
        if kind == "collection_normalize":
            rules = arguments.get("rules")
            if rules is None:
                rules = conversion_rules(kind, "mixed")
            return self.model_tasks.create_collection(arguments, rules)
        source_path = arguments.get("path")
        if not source_path:
            raise CoachError("模型任务必须提供明确的源文件路径")
        format_name = source_format(source_path)
        kind = kind or default_conversion_kind(source_path)
        if kind == "structured_normalize" and format_name not in STRUCTURED_FORMATS:
            raise CoachError("structured_normalize 仅支持 .json/.jsonl/.csv 源文件")
        if kind == "document_normalize" and format_name not in DOCUMENT_FORMATS:
            raise CoachError("document_normalize 仅支持 .doc/.docx/.pdf 源文件")
        rules = arguments.get("rules")
        if rules is None:
            rules = conversion_rules(kind, format_name) if kind in {"markdown_normalize", "structured_normalize", "document_normalize"} else (Path(__file__).resolve().parents[2] / "docs" / "data-spec.md").read_text(encoding="utf-8")
        errors = arguments.get("errors") or []
        if not isinstance(errors, list) or len(errors) > 50:
            raise CoachError("任务错误列表无效或超过 50 条")
        return self.model_tasks.create(
            kind=kind,
            title=arguments.get("title") or Path(source_path).name,
            source_path=source_path,
            rules=rules,
            errors=errors,
            source_name=arguments.get("source_name"),
            usage_note=arguments.get("usage_note"),
            source_ref=arguments.get("source_ref"),
        )

    def list_model_tasks(self, arguments):
        return {"ok": True, "tasks": self.model_tasks.list(arguments.get("limit", 50)), "backend_model_api_calls": 0}

    def get_model_task(self, arguments):
        return self.model_tasks.get(arguments["task_id"])

    def claim_model_task(self, arguments):
        return self.model_tasks.claim(arguments["task_id"])

    def complete_model_task(self, arguments):
        return self.model_tasks.complete(arguments["task_id"])

    def get_model_task_result(self, arguments):
        task = self.model_tasks.get(arguments["task_id"])
        if task["status"] != "completed" or not task.get("can_use_result"):
            raise CoachError("模型任务尚未完成或结果已变化，请先重新执行 complete 校验")
        path = Path(task["result_path"])
        result_limit = MAX_COLLECTION_RESULT_BYTES if task["kind"] == "collection_normalize" else MAX_RESULT_BYTES
        if not path.is_file() or path.is_symlink() or path.stat().st_size > result_limit:
            raise CoachError("模型任务结果不存在或超过大小限制")
        result = {"ok": True, "task_id": task["id"], "status": task["status"], "content": path.read_text(encoding="utf-8-sig")}
        if task["kind"] == "question_generation":
            evidence_path = path.parent / "evidence.json"
            if evidence_path.is_file():
                result["evidence"] = json.loads(evidence_path.read_text(encoding="utf-8-sig"))
            result["generation_outcome"] = task.get("generation_outcome")
        if task["kind"] == "daily_practice" and task.get("activity_indexed"):
            activities_path = path.parent / "activities.json"
            if activities_path.is_file() and not activities_path.is_symlink():
                result["activities"] = json.loads(activities_path.read_text(encoding="utf-8-sig"))["activities"]
            result["activity_count"] = task.get("activity_count", 0)
        return result
