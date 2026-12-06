from .questions import question_dict
from .taxonomy import EXAM_TYPES
from .util import CoachError, json_value, positive_int, require_bool, utc_now


def latest_attempts(connection, question_ids):
    if not question_ids:
        return {}
    placeholders = ",".join("?" for _ in question_ids)
    rows = connection.execute(
        f"""SELECT a.*, m.title AS mock_title FROM attempts a
        JOIN mocks m ON m.id = a.mock_id AND m.status = 'finished'
        WHERE a.question_id IN ({placeholders})
        ORDER BY a.question_id, a.submitted_at, a.rowid""",
        question_ids,
    ).fetchall()
    latest = {}
    for row in rows:
        latest[row["question_id"]] = {
            "attempt_id": row["id"], "mock_id": row["mock_id"], "mock_title": row["mock_title"],
            "answer": json_value(row["answer_json"], []), "status": row["status"],
            "is_correct": None if row["is_correct"] is None else bool(row["is_correct"]),
            "duration_seconds": row["duration_seconds"], "confidence": row["confidence"],
            "marked": bool(row["marked"]), "error_cause": row["error_cause"],
            "submitted_at": row["submitted_at"],
        }
    return latest


class FavoriteMixin:
    def set_question_favorite(self, arguments):
        question_id = arguments.get("question_id")
        favorite = arguments.get("favorite")
        if not isinstance(question_id, str) or not question_id:
            raise CoachError("question_id 必须是非空字符串")
        if not isinstance(favorite, bool):
            raise CoachError("favorite 必须是布尔值")
        now = utc_now()
        with self.db.transaction() as connection:
            if not connection.execute("SELECT 1 FROM questions WHERE id = ?", (question_id,)).fetchone():
                raise CoachError("题目不存在")
            changed = False
            if favorite:
                if not connection.execute("SELECT 1 FROM favorite_questions WHERE question_id = ?", (question_id,)).fetchone():
                    connection.execute(
                        "INSERT INTO favorite_questions(question_id, created_at, updated_at) VALUES (?, ?, ?)",
                        (question_id, now, now),
                    )
                    changed = True
            else:
                cursor = connection.execute("DELETE FROM favorite_questions WHERE question_id = ?", (question_id,))
                changed = cursor.rowcount == 1
            total = connection.execute("SELECT COUNT(*) FROM favorite_questions").fetchone()[0]
        return {
            "ok": True, "question_id": question_id, "favorite": favorite,
            "changed": changed, "total": total,
            "message": "收藏只用于手动练习，不改变答错记录、成绩或薄弱点诊断",
        }

    def list_favorite_questions(self, arguments):
        include_archived = require_bool(arguments.get("include_archived", True), "include_archived")
        limit = positive_int(arguments.get("limit", 50), "limit", 1, 100)
        offset = positive_int(arguments.get("offset", 0), "offset", 0, 1000000)
        clauses = [] if include_archived else ["q.archived_at IS NULL"]
        values = []
        query = arguments.get("query")
        if query:
            if not isinstance(query, str):
                raise CoachError("query 必须是字符串")
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("(q.stem LIKE ? ESCAPE '\\' OR q.material LIKE ? ESCAPE '\\')")
            values.extend([f"%{escaped}%", f"%{escaped}%"])
        exam_type = arguments.get("exam_type")
        if exam_type is not None:
            if exam_type not in EXAM_TYPES:
                raise CoachError("不支持的考试类型")
            clauses.append("q.exam_type = ?")
            values.append(exam_type)
        if arguments.get("origin") is not None:
            clauses.append("q.origin = ?")
            values.append(arguments["origin"])
        if arguments.get("taxonomy_id"):
            clauses.append("EXISTS (SELECT 1 FROM question_tags qt WHERE qt.question_id = q.id AND qt.taxonomy_id = ?)")
            values.append(arguments["taxonomy_id"])
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        with self.db.read() as connection:
            summary = connection.execute(
                f"""SELECT COUNT(*) AS total,
                COUNT(CASE WHEN q.archived_at IS NULL THEN 1 END) AS available_count
                FROM questions q JOIN favorite_questions f ON f.question_id = q.id {where}""",
                values,
            ).fetchone()
            rows = connection.execute(
                f"""SELECT q.*, f.created_at AS favorite_created_at, f.updated_at AS favorite_updated_at
                FROM questions q JOIN favorite_questions f ON f.question_id = q.id {where}
                ORDER BY f.created_at DESC, q.id LIMIT ? OFFSET ?""",
                [*values, limit, offset],
            ).fetchall()
            questions = []
            for row in rows:
                item = question_dict(connection, row)
                item.update({
                    "is_favorite": True, "available": row["archived_at"] is None,
                    "favorite_created_at": row["favorite_created_at"],
                    "favorite_updated_at": row["favorite_updated_at"],
                })
                questions.append(item)
            attempts = latest_attempts(connection, [item["id"] for item in questions])
            for item in questions:
                item["latest_attempt"] = attempts.get(item["id"])
        return {
            "ok": True, "total": summary["total"], "available_count": summary["available_count"],
            "limit": limit, "offset": offset, "questions": questions,
            "include_archived": include_archived,
            "message": "收藏是独立的手动练习范围，不计入答错记录；归档题恢复后才能组卷",
        }
