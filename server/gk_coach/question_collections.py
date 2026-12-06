import secrets
from pathlib import Path

from .assets import iter_question_assets, validate_asset_budget
from .documents import DOCUMENT_SUFFIXES, inspect_document
from .questions import _classification_change, _classification_policy, _cross_source_classification_matches, _cross_source_duplicate_policy, _same_question_except_classification, _source_classification_match, normalize_question, read_records
from .util import CoachError, clean_text, json_text, sha256_text, tokens_match

SUPPORTED_SUFFIXES = {".json": "json", ".jsonl": "jsonl", ".csv": "csv", ".md": "markdown"}
MAX_FILES = 100
MAX_TOTAL_BYTES = 50 * 1024 * 1024


def file_format(path, requested=None):
    if requested and requested != "auto":
        return requested
    return SUPPORTED_SUFFIXES.get(Path(path).suffix.lower(), "json")


def explicit_file_paths(arguments):
    values = arguments.get("paths")
    if values is None:
        return None
    if arguments.get("path"):
        raise CoachError("path 与 paths 只能选择一种输入方式")
    if not isinstance(values, list) or not 1 <= len(values) <= MAX_FILES or not all(isinstance(value, str) and value.strip() for value in values):
        raise CoachError(f"paths 必须是 1–{MAX_FILES} 个文件路径")
    paths = []
    for value in values:
        path = Path(value).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"题库文件不存在：{path}")
        if path.is_symlink() or not path.is_file():
            raise CoachError(f"多文件选择仅接受普通文件，不接受文件夹或符号链接：{path}")
        paths.append(path.resolve())
    return list(dict.fromkeys(paths))


def import_files(arguments):
    requested = arguments.get("format")
    selected = explicit_file_paths(arguments)
    if selected is not None:
        files = selected
        ignored = []
    else:
        raw_path = arguments.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise CoachError("请填写文件/文件夹路径，或通过资源管理器选择文件")
        source = Path(raw_path).expanduser()
        if not source.exists():
            raise FileNotFoundError(f"题库路径不存在：{source}")
        if source.is_file():
            if requested in {None, "auto"} and source.suffix.lower() not in {*SUPPORTED_SUFFIXES, *DOCUMENT_SUFFIXES}:
                raise CoachError("文件格式仅支持 .json/.jsonl/.csv/.md/.doc/.docx/.pdf")
            files = [source]
            ignored = []
        else:
            if not source.is_dir():
                raise CoachError("题库路径必须是文件或文件夹")
            files = []
            ignored = []
            for item in sorted(source.rglob("*")):
                if not item.is_file():
                    continue
                if item.is_symlink():
                    ignored.append(str(item.relative_to(source)))
                    continue
                suffix = item.suffix.lower()
                if requested and requested != "auto":
                    expected = {value: key for key, value in SUPPORTED_SUFFIXES.items()}.get(requested)
                    if suffix != expected:
                        ignored.append(str(item.relative_to(source)))
                        continue
                elif suffix not in SUPPORTED_SUFFIXES:
                    ignored.append(str(item.relative_to(source)))
                    continue
                files.append(item)
    total = sum(path.stat().st_size for path in files)
    if len(files) > MAX_FILES:
        raise CoachError("单次最多选择或导入 100 个题库文件")
    if total > MAX_TOTAL_BYTES:
        raise CoachError("本次题库文件总大小不得超过 50 MB")
    if not files:
        if any(Path(item).suffix.lower() in DOCUMENT_SUFFIXES for item in ignored):
            raise CoachError("检测到 DOC/DOCX/PDF 文档；这些文件需单独选择并生成 AI 转换任务，不能随文件夹批量转换")
        raise CoachError("没有可导入的 JSON/JSONL/CSV/Markdown 文件")
    return files, ignored


def source_reference_map(arguments):
    raw_source_map = arguments.get("source_ref_map") or {}
    if not isinstance(raw_source_map, dict) or len(raw_source_map) > 10000:
        raise CoachError("source_ref_map 必须是文件路径到来源引用的对象")
    source_ref_map = {}
    for key, value in raw_source_map.items():
        if not isinstance(key, str) or not key:
            raise CoachError("source_ref_map 的键必须是文件路径")
        source_ref_map[str(Path(key).expanduser().resolve())] = clean_text(value, "映射来源引用", max_length=2000)
    return source_ref_map


def prepare_preview(service, arguments):
    from .model_tasks import require_valid_task_result

    selected_mode = arguments.get("paths") is not None
    root = None if selected_mode else Path(arguments.get("path", "")).expanduser()
    allow = arguments.get("allow_redistribution", False)
    if not isinstance(allow, bool):
        raise CoachError("allow_redistribution 必须是布尔值")
    classification_policy = _classification_policy(arguments)
    cross_source_duplicate_policy = _cross_source_duplicate_policy(arguments)
    source_name = clean_text(arguments.get("source_name"), "source_name", max_length=500)
    usage_note = clean_text(arguments.get("usage_note"), "usage_note", max_length=5000)
    source_ref_map = source_reference_map(arguments)
    if allow and not arguments.get("license"):
        raise CoachError("允许再分发时必须明确提供 license")
    files, ignored = import_files(arguments)
    is_directory = root is not None and root.is_dir()
    document_files = [path for path in files if path.suffix.lower() in DOCUMENT_SUFFIXES]
    if document_files:
        if len(files) != 1:
            raise CoachError("DOC/DOCX/PDF 每次请单独选择一个；JSON/JSONL/CSV/Markdown 可以混合多选")
        source = files[0]
        document_format = DOCUMENT_SUFFIXES[source.suffix.lower()]
        requested = arguments.get("format")
        if requested not in {None, "auto", document_format}:
            raise CoachError(f"选择的格式与 {source.suffix} 文件不一致")
        report = inspect_document(source)
        return {
            "ok": True, "can_import": False, "conversion_required": True,
            "conversion_kind": "document_normalize", "path": str(source),
            "paths": [str(path) for path in files],
            "is_directory": False, "is_multi_file": False, "file_count": 1, "record_count": 0,
            "asset_count": report.get("unique_assets", 0) or report.get("visual_pages", 0),
            "new": 0, "duplicates": 0,
            "files": [{"path": str(source), "format": document_format, "records": 0}],
            "ignored_files": [], "errors": [], "error_count": 0, "warnings": [],
            "allow_redistribution": allow, "preview_token": None, "document": report,
            "message": "Word/PDF 需先生成模型转换任务，结果通过契约校验后再次预览并确认导入",
        }
    normalized = []
    errors = []
    file_results = []
    for path in files:
        multi_source = is_directory or (selected_mode and len(files) > 1)
        defaults = {
            "source_name": source_name,
            "source_ref": source_ref_map.get(str(path.resolve()), str(path) if multi_source else (arguments.get("source_ref") or str(path))),
            "usage_note": usage_note,
            "license": clean_text(arguments.get("license"), "license", required=False, max_length=500),
            "base_dir": str(path.parent.resolve()),
            "import_root": str(root.resolve() if is_directory else path.parent.resolve()),
            "share_allowed": allow,
        }
        current_format = file_format(path, arguments.get("format"))
        count = 0
        try:
            require_valid_task_result(service.data_dir, path)
            records = read_records(path, current_format)
            for index, record in enumerate(records):
                try:
                    normalized.append(normalize_question(record, defaults))
                    count += 1
                except (CoachError, ValueError, TypeError) as error:
                    errors.append({"file": str(path), "index": index + 1, "error": str(error)})
        except (CoachError, ValueError, TypeError, FileNotFoundError) as error:
            errors.append({"file": str(path), "error": str(error)})
        file_results.append({"path": str(path), "format": current_format, "records": count, "source_ref": defaults["source_ref"]})
    if len(normalized) > 10000:
        raise CoachError("单次最多导入 10000 道题")
    try:
        validate_asset_budget(normalized)
    except (CoachError, ValueError, TypeError) as error:
        errors.append({"file": str(root) if root is not None else "所选文件", "error": str(error)})
    token_payload = {"files": [str(path.resolve()) for path in files], "allow": allow, "classification_policy": classification_policy, "cross_source_duplicate_policy": cross_source_duplicate_policy, "records": normalized}
    conversion_kind = None
    if is_directory or len(files) > 1:
        conversion_kind = "collection_normalize"
    elif len(files) == 1:
        conversion_kind = "markdown_normalize" if file_format(files[0], arguments.get("format")) == "markdown" else "structured_normalize"
    file_paths = {str(path) for path in files}
    failed_paths = {error.get("file") for error in errors}
    conversion_paths = [str(path) for path in files if str(path) in failed_paths]
    if failed_paths - file_paths:
        conversion_paths = [str(path) for path in files]
    result = {
        "ok": True,
        "can_import": not errors,
        "conversion_required": False,
        "conversion_kind": conversion_kind,
        "conversion_paths": conversion_paths,
        "path": str(root) if root is not None else (str(files[0]) if len(files) == 1 else ""),
        "paths": [str(path) for path in files],
        "is_directory": is_directory,
        "is_multi_file": selected_mode and len(files) > 1,
        "file_count": len(files),
        "record_count": len(normalized),
        "asset_count": len({asset["sha256"] for record in normalized for asset in iter_question_assets(record)}),
        "new": 0,
        "duplicates": 0,
        "files": file_results,
        "ignored_files": ignored,
        "errors": errors[:30],
        "error_count": len(errors),
        "allow_redistribution": allow,
        "classification_policy": classification_policy,
        "classification_changes": [],
        "cross_source_duplicate_policy": cross_source_duplicate_policy,
        "cross_source_duplicates": [],
        "warnings": [],
        "preview_token": None,
    }
    seen = {}
    similarity = {}
    with service.db.read() as connection:
        known_taxonomy = {row[0] for row in connection.execute("SELECT id FROM taxonomy")}
        custom_taxonomy = sorted({identifier for record in normalized for identifier in record["taxonomy_ids"] if identifier not in known_taxonomy})
        result["warnings"] = [f"未在内置分类中找到 {identifier}；将按自定义知识点保留，可继续导入或先修正" for identifier in custom_taxonomy]
        for record in normalized:
            if record["content_hash"] in seen:
                result["duplicates"] += 1
                if any(seen[record["content_hash"]][key] != record[key] for key in ("origin", "exam_type", "exam_name")):
                    errors.append({"file": record["sources"][0]["ref"], "error": "同一文件中的重复题具有不同分类，请先统一后再导入"})
                continue
            seen[record["content_hash"]] = record
            same_id = connection.execute("SELECT * FROM questions WHERE id = ?", (record["id"],)).fetchone()
            if same_id and not _same_question_except_classification(same_id, record):
                errors.append({"file": record["sources"][0]["ref"], "error": f"题目 UUID {record['id']} 已对应不同内容；请核对原题或更换 ID"})
                continue
            try:
                existing = same_id or _source_classification_match(connection, record, similarity)
            except CoachError as error:
                errors.append({"file": record["sources"][0]["ref"], "error": str(error)})
                continue
            if existing is None:
                existing = connection.execute("SELECT * FROM questions WHERE content_hash = ?", (record["content_hash"],)).fetchone()
            if existing is None:
                candidates = _cross_source_classification_matches(connection, record, similarity)
                if candidates:
                    for candidate in candidates:
                        detail = _classification_change(candidate, record) or {"question_id": candidate["id"]}
                        detail.update({"action": cross_source_duplicate_policy, "match_type": "cross_source_content"})
                        result["cross_source_duplicates"].append(detail)
                    if cross_source_duplicate_policy == "review":
                        errors.append({"file": record["sources"][0]["ref"], "error": "发现跨来源同内容题；请选择“合并重复题”或“保留两题”后重新预览"})
                        continue
                    if cross_source_duplicate_policy == "merge":
                        if len(candidates) != 1:
                            errors.append({"file": record["sources"][0]["ref"], "error": "跨来源同内容题存在多个候选，不能自动合并；请保留两题或先人工去重"})
                            continue
                        existing = candidates[0]
                    else:
                        result["new"] += 1
                        continue
            if existing is None:
                result["new"] += 1
                continue
            result["duplicates"] += 1
            change = _classification_change(existing, record)
            if change:
                change["action"] = classification_policy
                change["conflict_with"] = None
                if classification_policy == "use_file":
                    conflict = connection.execute("SELECT id FROM questions WHERE content_hash = ? AND id <> ?", (record["content_hash"], existing["id"])).fetchone()
                    if conflict:
                        change["conflict_with"] = conflict["id"]
                        errors.append({"file": record["sources"][0]["ref"], "error": f"采用文件分类会与题目 {conflict['id']} 冲突"})
                result["classification_changes"].append(change)
    if result["classification_changes"]:
        count = len(result["classification_changes"])
        if classification_policy == "preserve_local":
            result["warnings"].append(f"{count} 道题的文件分类与当前题库不同，默认保留题库分类；可改用“采用文件分类”重新预览")
        else:
            result["warnings"].append(f"将按文件更新 {count} 道题的考试或真实性属性；题目 UUID 和历史试卷保持不变")
    if result["cross_source_duplicates"] and cross_source_duplicate_policy != "review":
        action = "合并到唯一候选题" if cross_source_duplicate_policy == "merge" else "明确保留为独立题目"
        result["warnings"].append(f"跨来源同内容题处理：{action}")
    result["errors"] = errors[:30]
    result["error_count"] = len(errors)
    failed_paths = {error.get("file") for error in errors}
    result["conversion_paths"] = [str(path) for path in files if str(path) in failed_paths]
    if failed_paths - file_paths:
        result["conversion_paths"] = [str(path) for path in files]
    token_payload["classification_changes"] = result["classification_changes"]
    token_payload["cross_source_duplicates"] = result["cross_source_duplicates"]
    result["can_import"] = not errors
    result["preview_token"] = sha256_text(json_text(token_payload)) if not errors else None
    return result


class QuestionCollectionMixin:
    def preview_question_import(self, arguments):
        return prepare_preview(self, arguments)

    def import_question_folder(self, arguments):
        preview = prepare_preview(self, arguments)
        if not preview["can_import"]:
            raise CoachError("题库预览存在错误，未导入任何记录：" + json_text(preview["errors"][:10]))
        if arguments.get("confirmed") is not True:
            raise CoachError("导入必须先预览并明确 confirmed=true")
        if not tokens_match(arguments.get("preview_token"), preview["preview_token"] or ""):
            raise CoachError("导入预览令牌无效或文件已变化，请重新预览")
        result = {"ok": True, "imported": 0, "duplicates": 0, "new_answers": 0, "new_sources": 0, "question_ids": [], "similar_candidates": [], "similar_candidates_truncated": 0, "classification_preserved": [], "classification_updated": [], "cross_source_merged": [], "cross_source_separated": [], "files": []}
        arguments["_similarity"] = {}
        selected_mode = arguments.get("paths") is not None
        import_root = None if selected_mode else Path(arguments["path"]).expanduser().resolve()
        with self._import_transaction(arguments) as connection:
            for item in preview["files"]:
                per_file = {
                    **arguments,
                    "path": item["path"],
                    "format": item["format"],
                    "source_ref": item.get("source_ref") or item["path"],
                    "_connection": connection,
                    "_import_root": str(Path(item["path"]).parent.resolve()) if selected_mode else str(import_root),
                }
                per_file.pop("preview_token", None)
                per_file.pop("confirmed", None)
                imported = self._import_question_file(per_file)
                for key in ("imported", "duplicates", "new_answers", "new_sources"):
                    result[key] += imported[key]
                result["question_ids"].extend(imported["question_ids"])
                result["classification_preserved"].extend(imported["classification_preserved"])
                result["classification_updated"].extend(imported["classification_updated"])
                result["cross_source_merged"].extend(imported["cross_source_merged"])
                result["cross_source_separated"].extend(imported["cross_source_separated"])
                remaining = max(0, 100 - len(result["similar_candidates"]))
                result["similar_candidates"].extend(imported["similar_candidates"][:remaining])
                result["similar_candidates_truncated"] += imported.get("similar_candidates_truncated", 0) + max(0, len(imported["similar_candidates"]) - remaining)
                result["files"].append({"path": item["path"], "imported": imported["imported"], "duplicates": imported["duplicates"]})
        result["question_ids"] = list(dict.fromkeys(result["question_ids"]))
        result["message"] = "所选文件已在同一事务中导入；任何失败都会整体回滚" if selected_mode else "文件夹已在同一事务中导入；任何失败都会整体回滚"
        return result

    def list_question_sources(self, arguments):
        query = arguments.get("query", "")
        if not isinstance(query, str):
            raise CoachError("query 必须是字符串")
        include_archived = arguments.get("include_archived", False)
        if not isinstance(include_archived, bool):
            raise CoachError("include_archived 必须是布尔值")
        values = []
        where = ""
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where = "WHERE s.name LIKE ? ESCAPE '\\' OR s.ref LIKE ? ESCAPE '\\'"
            values = [f"%{escaped}%", f"%{escaped}%"]
        with self.db.read() as connection:
            rows = connection.execute(
                f"""SELECT s.name, s.ref, s.usage_note, s.license,
                COUNT(DISTINCT q.id) AS total_question_count,
                COUNT(DISTINCT CASE WHEN q.archived_at IS NULL THEN q.id END) AS active_question_count,
                COUNT(DISTINCT CASE WHEN q.archived_at IS NOT NULL THEN q.id END) AS archived_question_count,
                COUNT(DISTINCT CASE WHEN q.origin = 'genuine' AND q.archived_at IS NULL THEN q.id END) AS genuine_count,
                COUNT(DISTINCT CASE WHEN q.origin = 'simulated' AND q.archived_at IS NULL THEN q.id END) AS simulated_count,
                COUNT(DISTINCT CASE WHEN q.origin = 'adapted' AND q.archived_at IS NULL THEN q.id END) AS adapted_count,
                COUNT(DISTINCT CASE WHEN q.origin = 'unknown' AND q.archived_at IS NULL THEN q.id END) AS unknown_count,
                MAX(s.recorded_at) AS last_recorded_at
                FROM question_sources s JOIN questions q ON q.id = s.question_id
                {where} GROUP BY s.name, s.ref, s.usage_note, s.license
                {"HAVING active_question_count > 0" if not include_archived else ""}
                ORDER BY last_recorded_at DESC, s.ref LIMIT 500""", values,
            ).fetchall()
        sources = []
        for row in rows:
            item = dict(row)
            item["question_count"] = item["total_question_count"] if include_archived else item["active_question_count"]
            ref_path = Path(item["ref"])
            item["folder"] = str(ref_path.parent) if ref_path.is_absolute() else ""
            item["filename"] = ref_path.name if ref_path.is_absolute() else item["ref"]
            sources.append(item)
        return {"ok": True, "total": len(sources), "sources": sources}
