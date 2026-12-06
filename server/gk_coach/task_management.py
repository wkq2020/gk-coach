from datetime import date

from .actions import _active_question_ids, _enrich_tasks, _taxonomy_names
from .util import CoachError, clean_text

MAX_TASK_IDS = 200


def _task_ids(arguments):
    values = arguments.get("task_ids")
    if not isinstance(values, list) or not values or len(values) > MAX_TASK_IDS or not all(isinstance(item, str) and item for item in values):
        raise CoachError(f"请明确选择 1–{MAX_TASK_IDS} 项待办任务")
    return list(dict.fromkeys(values))


def _confirmed(arguments):
    if arguments.get("confirmed") is not True:
        raise CoachError("此操作必须明确 confirmed=true")


def _pending_tasks(connection, task_ids):
    placeholders = ",".join("?" for _ in task_ids)
    rows = [dict(row) for row in connection.execute(f"SELECT * FROM study_tasks WHERE id IN ({placeholders})", task_ids)]
    if len(rows) != len(task_ids) or any(row["status"] != "pending" for row in rows):
        raise CoachError("待办任务不存在或已完成，请刷新后重试")
    by_id = {row["id"]: row for row in rows}
    return [by_id[task_id] for task_id in task_ids]


class TaskManagementMixin:
    def edit_study_tasks(self, arguments):
        _confirmed(arguments)
        task_ids = _task_ids(arguments)
        title = arguments.get("title")
        task_date = arguments.get("task_date")
        if title is None and task_date is None:
            raise CoachError("至少提供新的标题或日期")
        if title is not None:
            title = clean_text(title, "任务标题", max_length=200)
        if task_date is not None:
            if not isinstance(task_date, str):
                raise CoachError("task_date 必须是 YYYY-MM-DD")
            try:
                task_date = date.fromisoformat(task_date).isoformat()
            except ValueError as error:
                raise CoachError("task_date 必须是有效的 YYYY-MM-DD 日期") from error
        with self.db.transaction() as connection:
            _pending_tasks(connection, task_ids)
            assignments = []
            values = []
            if title is not None:
                assignments.extend(["title = ?", "custom_title = 1"])
                values.append(title)
            if task_date is not None:
                assignments.append("task_date = ?")
                values.append(task_date)
            placeholders = ",".join("?" for _ in task_ids)
            cursor = connection.execute(
                f"UPDATE study_tasks SET {', '.join(assignments)} WHERE id IN ({placeholders}) AND status = 'pending'",
                values + task_ids,
            )
        return {"ok": True, "updated": cursor.rowcount, "task_ids": task_ids, "history_modified": False}

    def delete_study_tasks(self, arguments):
        _confirmed(arguments)
        task_ids = _task_ids(arguments)
        with self.db.transaction() as connection:
            _pending_tasks(connection, task_ids)
            placeholders = ",".join("?" for _ in task_ids)
            cursor = connection.execute(f"DELETE FROM study_tasks WHERE id IN ({placeholders}) AND status = 'pending'", task_ids)
            if cursor.rowcount != len(task_ids):
                raise CoachError("待办状态已变化，删除已回滚")
        return {
            "ok": True, "deleted": len(task_ids), "task_ids": task_ids,
            "history_modified": False, "message": "仅移除待办，模考、作答和错题历史未改变",
        }

    def convert_study_tasks_to_practice(self, arguments):
        _confirmed(arguments)
        task_ids = _task_ids(arguments)
        custom_title = arguments.get("title")
        if custom_title is not None:
            custom_title = clean_text(custom_title, "任务标题", max_length=200)
        with self.db.transaction() as connection:
            tasks = _pending_tasks(connection, task_ids)
            if any(task["task_type"] != "retake" for task in tasks):
                raise CoachError("只有错题重做待办可以转为同类练习")
            active_ids = _active_question_ids(connection, [task["question_id"] for task in tasks if task.get("question_id")])
            if any(task.get("question_id") in active_ids for task in tasks):
                raise CoachError("原题仍在当前题库中，不能解除原题关联；请直接使用原题练习")
            enriched = _enrich_tasks(connection, tasks, _taxonomy_names(connection))
            for task in enriched:
                if custom_title is not None:
                    title, custom = custom_title, 1
                elif task.get("custom_title"):
                    title, custom = task["title"], 1
                else:
                    title, custom = f"{task['taxonomy_name']}同类练习", 0
                connection.execute(
                    """UPDATE study_tasks SET task_type = 'practice', question_id = NULL,
                    taxonomy_id = ?, source_mock_id = NULL, title = ?, custom_title = ? WHERE id = ?""",
                    (task.get("taxonomy_id"), title, custom, task["id"]),
                )
        return {
            "ok": True, "converted": len(task_ids), "task_ids": task_ids,
            "history_modified": False, "message": "已解除失效原题关联，保留知识点和日期，改为 smart 同类练习",
        }
