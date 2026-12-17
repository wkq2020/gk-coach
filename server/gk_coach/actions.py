from datetime import date

from .util import json_value

TASK_ORDER = {"retake": 0, "retest": 1, "knowledge": 2, "practice": 3}
TITLE_PARTS = {
    "retake": "错题",
    "retest": "阶段再测",
    "knowledge": "知识复习",
    "practice": "针对练习",
}


def _taxonomy_names(connection):
    return {row["id"]: row["name"] for row in connection.execute("SELECT id, name FROM taxonomy GROUP BY id")}


def _enrich_tasks(connection, tasks, names):
    for task in tasks:
        if not task.get("taxonomy_id") and task.get("source_mock_id") and task.get("question_id"):
            row = connection.execute(
                "SELECT snapshot_json FROM mock_items WHERE mock_id = ? AND question_id = ?",
                (task["source_mock_id"], task["question_id"]),
            ).fetchone()
            if row:
                tags = json_value(row["snapshot_json"], {}).get("taxonomy", [])
                primary = next((tag for tag in tags if tag.get("is_primary")), None) or (tags[0] if tags else None)
                if primary:
                    task["taxonomy_id"] = primary["taxonomy_id"]
        task["taxonomy_name"] = names.get(task.get("taxonomy_id"), task.get("taxonomy_id") or "综合")
    return tasks


def _group_title(task_type, taxonomy_name, part, parts, custom_title=None):
    title = custom_title or f"{taxonomy_name}{TITLE_PARTS.get(task_type, '练习')}"
    return f"{title}（{part}/{parts}）" if parts > 1 else title


def _active_question_ids(connection, question_ids):
    if not question_ids:
        return set()
    placeholders = ",".join("?" for _ in question_ids)
    return {row["id"] for row in connection.execute(f"SELECT id FROM questions WHERE archived_at IS NULL AND id IN ({placeholders})", question_ids)}


def build_action_groups(connection, tasks, profile):
    tasks = _enrich_tasks(connection, tasks, _taxonomy_names(connection))
    hidden_wrong = {row[0] for row in connection.execute("SELECT question_id FROM hidden_wrong_questions")}
    tasks = [task for task in tasks if task["task_type"] != "retake" or task.get("question_id") not in hidden_wrong]
    retake_ids = [task["question_id"] for task in tasks if task["task_type"] == "retake" and task.get("question_id")]
    if retake_ids:
        hidden_materials = {row[0] for row in connection.execute(
            """SELECT DISTINCT q.material_id FROM questions q
            JOIN hidden_wrong_questions h ON h.question_id = q.id
            WHERE q.archived_at IS NULL AND q.material_id IS NOT NULL AND q.material_id <> ''""",
        )}
        if hidden_materials:
            placeholders = ",".join("?" for _ in retake_ids)
            materials = {row["id"]: row["material_id"] for row in connection.execute(
                f"SELECT id, material_id FROM questions WHERE id IN ({placeholders})", retake_ids,
            )}
            tasks = [task for task in tasks if task["task_type"] != "retake" or materials.get(task.get("question_id")) not in hidden_materials]
    grouped = {}
    for task in tasks:
        if task["status"] != "pending":
            continue
        key = (task["task_date"], task["task_type"], task.get("taxonomy_id"))
        grouped.setdefault(key, []).append(task)
    groups = []
    for (task_date, task_type, taxonomy_id), items in grouped.items():
        items.sort(key=lambda item: (item["created_at"], item["id"]))
        taxonomy_name = items[0]["taxonomy_name"]
        question_ids = list(dict.fromkeys(task["question_id"] for task in items if task.get("question_id")))
        source_mock_ids = list(dict.fromkeys(task["source_mock_id"] for task in items if task.get("source_mock_id")))
        if task_type == "retest" and len(source_mock_ids) == 1:
            question_ids = [row["question_id"] for row in connection.execute("SELECT question_id FROM mock_items WHERE mock_id = ? ORDER BY position", (source_mock_ids[0],))]
        active_question_ids = _active_question_ids(connection, question_ids)
        parts = [question_ids[index:index + 10] for index in range(0, len(question_ids), 10)] if task_type == "retake" else [question_ids]
        if not parts:
            parts = [[]]
        for index, chunk in enumerate(parts, 1):
            if task_type == "retake":
                task_ids = [task["id"] for task in items if task.get("question_id") in chunk or not task.get("question_id")]
            else:
                task_ids = [task["id"] for task in items]
            count = len(chunk) if chunk else (5 if task_type != "retest" else 0)
            unavailable_ids = [question_id for question_id in chunk if question_id not in active_question_ids]
            groups.append({
                "task_date": task_date, "task_type": task_type,
                "taxonomy_id": taxonomy_id, "taxonomy_name": taxonomy_name,
                "title": _group_title(task_type, taxonomy_name, index, len(parts), items[0]["title"] if items[0].get("custom_title") else None),
                "count": count, "task_count": len(items), "part": index, "parts": len(parts),
                "question_ids": chunk, "task_ids": task_ids,
                "source_mock_ids": source_mock_ids,
                "retest_of": source_mock_ids[0] if task_type == "retest" and len(source_mock_ids) == 1 else None,
                "startable": bool(count) and not unavailable_ids,
                "available_count": len(chunk) - len(unavailable_ids), "unavailable_count": len(unavailable_ids),
                "unavailable_question_ids": unavailable_ids,
                "unavailable_task_ids": [task["id"] for task in items if task_type == "retake" and task.get("question_id") in unavailable_ids],
            })
    groups.sort(key=lambda group: (group["task_date"], TASK_ORDER.get(group["task_type"], 9), -group["task_count"], group["title"], group["part"]))
    exam_type = profile["exam_type"]
    exam_name = profile["exam_name"] if exam_type == "other" else None
    exam_filter = " AND q.exam_name = ?" if exam_type == "other" else ""
    exam_values = [exam_type] + ([exam_name] if exam_type == "other" else [])
    available = connection.execute(
        f"SELECT COUNT(*) FROM questions q WHERE q.archived_at IS NULL AND q.exam_type = ?{exam_filter}", exam_values,
    ).fetchone()[0]
    seen = connection.execute(
        f"""SELECT COUNT(DISTINCT a.question_id) FROM attempts a
        JOIN mocks m ON m.id = a.mock_id AND m.status = 'finished'
        JOIN questions q ON q.id = a.question_id AND q.archived_at IS NULL AND q.exam_type = ?{exam_filter}""",
        exam_values,
    ).fetchone()[0]
    unseen = max(0, available - seen)
    if available or groups:
        groups.append({
            "task_date": date.today().isoformat(), "task_type": "new_priority",
            "taxonomy_id": None, "taxonomy_name": "新题优先",
            "title": "新题优先练习", "count": min(5, available), "task_count": 0,
            "part": 1, "parts": 1, "question_ids": [], "task_ids": [],
            "source_mock_ids": [], "retest_of": None,
            "available_count": available, "unseen_count": unseen,
            "selection_strategy": "smart", "avoid_recent": 3, "allow_repeat": True,
            "exam_type": exam_type, "exam_name": exam_name,
        })
    return tasks, groups
