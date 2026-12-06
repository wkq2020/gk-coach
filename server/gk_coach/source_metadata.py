from .taxonomy import EXAM_TYPES
from .questions import ORIGINS
from .util import CoachError, clean_text, json_text, json_value, question_hash, sha256_text, tokens_match, utc_now

MAX_SOURCE_METADATA_UPDATE = 10000


def _metadata_arguments(arguments):
    source_ref = clean_text(arguments.get("source_ref"), "source_ref", max_length=2000)
    origin = arguments.get("origin") or None
    if origin is not None and origin not in ORIGINS:
        raise CoachError("题目性质仅支持 genuine/simulated/adapted/unknown")
    exam_type = arguments.get("exam_type") or None
    if exam_type is not None and exam_type not in EXAM_TYPES:
        raise CoachError("不支持的考试类型")
    raw_name = arguments.get("exam_name")
    exam_name = clean_text(raw_name, "具体考试名称", max_length=200) if raw_name else None
    if exam_name and not exam_type:
        raise CoachError("填写具体考试名称时必须同时选择考试类型")
    if exam_type == "other" and not exam_name:
        raise CoachError("考试类型为其他时必须填写具体考试名称")
    if origin is None and exam_type is None:
        raise CoachError("至少选择一项要批量修改的属性")
    return {"source_ref": source_ref, "origin": origin, "exam_type": exam_type, "exam_name": exam_name}


def _updated_hash(row, exam_type, exam_name):
    if row["exam_type"] == exam_type and (row["exam_name"] or EXAM_TYPES[row["exam_type"]]) == exam_name:
        return row["content_hash"]
    return question_hash({
        "stem": row["stem"],
        "options": json_value(row["options_json"], []),
        "assets": json_value(row["assets_json"], []),
        "question_type": row["question_type"],
        "material": row["material"],
        "exam_type": exam_type,
        "exam_name": exam_name,
    })


def _metadata_preview(connection, arguments):
    requested = _metadata_arguments(arguments)
    rows = connection.execute(
        """SELECT q.*, (SELECT COUNT(DISTINCT ref) FROM question_sources all_sources WHERE all_sources.question_id = q.id) AS source_count
        FROM questions q WHERE q.id IN (SELECT question_id FROM question_sources WHERE ref = ?)
        ORDER BY q.created_at, q.id""",
        (requested["source_ref"],),
    ).fetchall()
    active = [row for row in rows if row["archived_at"] is None]
    archived = len(rows) - len(active)
    if not active:
        raise CoachError("该来源没有可编辑的当前题目")
    if len(active) > MAX_SOURCE_METADATA_UPDATE:
        raise CoachError(f"每次按来源最多编辑 {MAX_SOURCE_METADATA_UPDATE} 道题，请分批管理")
    records = []
    for row in active:
        exam_type = requested["exam_type"] or row["exam_type"]
        if requested["exam_type"]:
            if requested["exam_name"]:
                exam_name = requested["exam_name"]
            elif row["exam_type"] == exam_type and row["exam_name"]:
                exam_name = row["exam_name"]
            else:
                exam_name = EXAM_TYPES[exam_type]
        else:
            exam_name = row["exam_name"] or EXAM_TYPES[exam_type]
        origin = requested["origin"] or row["origin"]
        new_hash = _updated_hash(row, exam_type, exam_name)
        changed = origin != row["origin"] or exam_type != row["exam_type"] or exam_name != (row["exam_name"] or EXAM_TYPES[row["exam_type"]])
        status = "shared" if row["source_count"] > 1 else ("update" if changed else "unchanged")
        records.append({
            "question_id": row["id"], "stem": row["stem"], "old_hash": row["content_hash"], "new_hash": new_hash,
            "old_origin": row["origin"], "new_origin": origin,
            "old_exam_type": row["exam_type"], "new_exam_type": exam_type,
            "old_exam_name": row["exam_name"] or EXAM_TYPES[row["exam_type"]], "new_exam_name": exam_name,
            "source_count": row["source_count"], "status": status, "conflict_with": None,
        })
    planned = {}
    for record in records:
        if record["status"] != "update" or record["new_hash"] == record["old_hash"]:
            continue
        new_hash = record["new_hash"]
        if new_hash in planned:
            other = planned[new_hash]
            record["status"] = "conflict"
            record["conflict_with"] = other["question_id"]
            other["status"] = "conflict"
            other["conflict_with"] = record["question_id"]
            continue
        planned[new_hash] = record
        existing = connection.execute("SELECT id FROM questions WHERE content_hash = ? AND id <> ?", (new_hash, record["question_id"])).fetchone()
        if existing:
            record["status"] = "conflict"
            record["conflict_with"] = existing["id"]
    counts = {status: sum(record["status"] == status for record in records) for status in ("update", "shared", "unchanged", "conflict")}
    can_update = counts["update"] > 0 and counts["conflict"] == 0
    token_payload = {
        "requested": requested,
        "archived": archived,
        "records": [[record[key] for key in ("question_id", "old_hash", "new_hash", "new_origin", "new_exam_type", "new_exam_name", "status")] for record in records],
    }
    return {
        "ok": True, "can_update": can_update, **requested,
        "total": len(active), "archived": archived, "counts": counts,
        "records": records,
        "preview_token": sha256_text(json_text(token_payload)) if can_update else None,
        "message": "默认跳过多来源题；分类冲突会阻止整批修改。历史试卷快照和原始文件不变",
    }


def _public_metadata_preview(preview):
    return {**preview, "records": preview["records"][:100], "records_truncated": max(0, len(preview["records"]) - 100)}


class SourceMetadataMixin:
    def preview_source_metadata_update(self, arguments):
        with self.db.read() as connection:
            return _public_metadata_preview(_metadata_preview(connection, arguments))

    def update_source_metadata(self, arguments):
        if arguments.get("confirmed") is not True:
            raise CoachError("批量编辑来源属性必须明确 confirmed=true")
        with self.db.transaction() as connection:
            preview = _metadata_preview(connection, arguments)
            if not preview["can_update"]:
                raise CoachError("批量编辑预览存在分类冲突或没有可更新题目")
            if not tokens_match(arguments.get("preview_token") or "", preview["preview_token"] or ""):
                raise CoachError("批量编辑预览令牌无效或题目状态已变化，请重新预览")
            now = utc_now()
            updated = []
            for record in preview["records"]:
                if record["status"] != "update":
                    continue
                cursor = connection.execute(
                    """UPDATE questions SET origin=?, exam_type=?, exam_name=?, content_hash=?, updated_at=?
                    WHERE id=? AND archived_at IS NULL AND content_hash=?""",
                    (record["new_origin"], record["new_exam_type"], record["new_exam_name"], record["new_hash"], now, record["question_id"], record["old_hash"]),
                )
                if cursor.rowcount != 1:
                    raise CoachError(f"题目状态在确认后发生变化，已回滚：{record['question_id']}")
                updated.append(record["question_id"])
            return {
                "ok": True, "source_ref": preview["source_ref"], "updated": len(updated),
                "shared_skipped": preview["counts"]["shared"], "unchanged": preview["counts"]["unchanged"],
                "archived_skipped": preview["archived"], "question_ids": updated,
                "original_files_modified": False, "history_snapshots_modified": False,
                "message": "来源属性已批量更新；多来源题未修改，历史试卷与原始文件保持不变",
            }
