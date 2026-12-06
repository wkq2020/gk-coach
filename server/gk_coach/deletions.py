import secrets

from .util import CoachError, clean_text, json_text, sha256_text, tokens_match, utc_now

MAX_QUESTION_DELETE = 100
MAX_SOURCE_DELETE = 1000


def _question_ids(arguments):
    values = arguments.get("question_ids")
    if not isinstance(values, list) or not values or len(values) > MAX_QUESTION_DELETE or not all(isinstance(item, str) and item for item in values):
        raise CoachError(f"请明确选择 1–{MAX_QUESTION_DELETE} 道题目")
    return list(dict.fromkeys(values))


def _usage(connection, question_id):
    return {
        "attempts": connection.execute("SELECT COUNT(*) FROM attempts WHERE question_id = ?", (question_id,)).fetchone()[0],
        "mock_items": connection.execute("SELECT COUNT(*) FROM mock_items WHERE question_id = ?", (question_id,)).fetchone()[0],
        "study_tasks": connection.execute("SELECT COUNT(*) FROM study_tasks WHERE question_id = ?", (question_id,)).fetchone()[0],
        "private_notes": connection.execute("SELECT COUNT(*) FROM private_notes WHERE question_id = ?", (question_id,)).fetchone()[0],
        "card_links": connection.execute("SELECT COUNT(*) FROM card_question_links WHERE question_id = ?", (question_id,)).fetchone()[0],
        "favorites": connection.execute("SELECT COUNT(*) FROM favorite_questions WHERE question_id = ?", (question_id,)).fetchone()[0],
        "hidden_wrong_questions": connection.execute("SELECT COUNT(*) FROM hidden_wrong_questions WHERE question_id = ?", (question_id,)).fetchone()[0],
    }


def _preview(connection, question_ids, scope, source_ref=None):
    records = []
    for question_id in question_ids:
        row = connection.execute("SELECT * FROM questions WHERE id = ? AND archived_at IS NULL", (question_id,)).fetchone()
        if not row:
            raise CoachError(f"题目不存在、已被删除或不在当前来源中：{question_id}")
        sources = [item["ref"] for item in connection.execute("SELECT ref FROM question_sources WHERE question_id = ? ORDER BY ref", (question_id,))]
        usage = _usage(connection, question_id)
        if source_ref and any(ref != source_ref for ref in sources):
            action = "unlink"
        elif any(usage.values()):
            action = "archive"
        else:
            action = "delete"
        records.append({
            "question_id": question_id, "stem": row["stem"], "content_hash": row["content_hash"],
            "action": action, "source_count": len(sources), **usage,
        })
    counts = {action: sum(record["action"] == action for record in records) for action in ("delete", "archive", "unlink")}
    token_payload = {
        "scope": scope, "source_ref": source_ref,
        "records": [[record["question_id"], record["action"], record["content_hash"]] for record in records],
    }
    return {
        "ok": True, "can_delete": True, "scope": scope, "source_ref": source_ref,
        "total": len(records), "counts": counts, "records": records,
        "preview_token": sha256_text(json_text(token_payload)),
        "message": "未被试卷、作答、任务、批注、卡片或收藏引用的题目将物理删除；其他题目归档并可恢复；多来源题目只移除当前来源关联",
    }


def _public_preview(preview):
    return {
        **preview, "records": preview["records"][:100],
        "records_truncated": max(0, len(preview["records"]) - 100),
    }


class DeletionMixin:
    def preview_question_deletion(self, arguments):
        question_ids = _question_ids(arguments)
        with self.db.read() as connection:
            return _public_preview(_preview(connection, question_ids, "questions"))

    def preview_source_deletion(self, arguments):
        source_ref = clean_text(arguments.get("source_ref"), "source_ref", max_length=2000)
        with self.db.read() as connection:
            rows = connection.execute(
                "SELECT DISTINCT q.id, q.created_at FROM questions q JOIN question_sources qs ON qs.question_id = q.id WHERE qs.ref = ? AND q.archived_at IS NULL ORDER BY q.created_at, q.id",
                (source_ref,),
            ).fetchall()
            if not rows:
                raise CoachError("该来源没有可删除的当前题目")
            if len(rows) > MAX_SOURCE_DELETE:
                raise CoachError(f"每次按来源最多处理 {MAX_SOURCE_DELETE} 道题，请分批管理")
            return _public_preview(_preview(connection, [row["id"] for row in rows], "source", source_ref))

    def delete_questions(self, arguments):
        if arguments.get("confirmed") is not True:
            raise CoachError("删除题目必须明确 confirmed=true")
        question_ids = _question_ids(arguments)
        with self.db.transaction() as connection:
            preview = _preview(connection, question_ids, "questions")
            return self._execute_deletion(connection, preview, arguments.get("preview_token"))

    def delete_question_source(self, arguments):
        if arguments.get("confirmed") is not True:
            raise CoachError("删除来源必须明确 confirmed=true")
        source_ref = clean_text(arguments.get("source_ref"), "source_ref", max_length=2000)
        with self.db.transaction() as connection:
            rows = connection.execute(
                "SELECT DISTINCT q.id, q.created_at FROM questions q JOIN question_sources qs ON qs.question_id = q.id WHERE qs.ref = ? AND q.archived_at IS NULL ORDER BY q.created_at, q.id",
                (source_ref,),
            ).fetchall()
            if not rows:
                raise CoachError("该来源没有可删除的当前题目")
            if len(rows) > MAX_SOURCE_DELETE:
                raise CoachError(f"每次按来源最多处理 {MAX_SOURCE_DELETE} 道题，请分批管理")
            preview = _preview(connection, [row["id"] for row in rows], "source", source_ref)
            return self._execute_deletion(connection, preview, arguments.get("preview_token"))

    def _execute_deletion(self, connection, preview, token):
        if not tokens_match(token or "", preview["preview_token"]):
            raise CoachError("删除预览令牌无效或题目状态已变化，请重新预览")
        now = utc_now()
        result_ids = {"delete": [], "archive": [], "unlink": []}
        for record in preview["records"]:
            question_id = record["question_id"]
            action = record["action"]
            if action == "unlink":
                cursor = connection.execute("DELETE FROM question_sources WHERE question_id = ? AND ref = ?", (question_id, preview["source_ref"]))
            elif action == "archive":
                cursor = connection.execute("UPDATE questions SET archived_at = ? WHERE id = ? AND archived_at IS NULL", (now, question_id))
            else:
                cursor = connection.execute("DELETE FROM questions WHERE id = ? AND archived_at IS NULL", (question_id,))
            if (action == "unlink" and cursor.rowcount < 1) or (action != "unlink" and cursor.rowcount != 1):
                raise CoachError(f"题目状态在确认后发生变化，已回滚：{question_id}")
            result_ids[action].append(question_id)
        return {
            "ok": True, "scope": preview["scope"], "source_ref": preview["source_ref"],
            "counts": {action: len(ids) for action, ids in result_ids.items()},
            "question_ids": result_ids, "assets_deleted": False, "original_files_modified": False,
            "message": "处理完成；归档题目可在“只看已删除”中恢复，原文件和受控图片资源未删除",
        }

    def restore_question(self, arguments):
        if arguments.get("confirmed") is not True:
            raise CoachError("恢复题目必须明确 confirmed=true")
        question_id = arguments.get("question_id")
        if not isinstance(question_id, str) or not question_id:
            raise CoachError("question_id 必须是非空字符串")
        with self.db.transaction() as connection:
            cursor = connection.execute("UPDATE questions SET archived_at = NULL WHERE id = ? AND archived_at IS NOT NULL", (question_id,))
            if cursor.rowcount != 1:
                raise CoachError("题目不存在或未被删除")
        return {"ok": True, "question_id": question_id, "restored": True, "archived_at": None}
