import json
from collections import Counter, defaultdict
from pathlib import Path

from .question_collections import file_format, source_reference_map
from .task_assets import prepare_markdown_assets, prepare_structured_assets
from .util import CoachError, clean_text, sha256_bytes


def load_collection_sources(files, arguments, max_bytes):
    if any(path.suffix.lower() in {".doc", ".docx", ".pdf"} for path in files):
        raise CoachError("DOC/DOCX/PDF 仍需单独创建文档转换任务")
    selected_mode = arguments.get("paths") is not None
    root = None if selected_mode else Path(arguments.get("path", "")).expanduser()
    is_directory = root is not None and root.is_dir()
    references = source_reference_map(arguments)
    source_name = clean_text(arguments.get("source_name"), "source_name", max_length=500)
    usage_note = clean_text(arguments.get("usage_note"), "usage_note", max_length=5000)
    license_name = clean_text(arguments.get("license"), "许可", required=False, max_length=500)
    allow = arguments.get("allow_redistribution", False)
    if not isinstance(allow, bool):
        raise CoachError("allow_redistribution 必须是布尔值")
    if allow and not license_name:
        raise CoachError("允许再分发时必须明确提供 license")
    errors = arguments.get("errors") or []
    if not isinstance(errors, list) or len(errors) > 10000:
        raise CoachError("批量转换错误列表无效或超过 10000 条")
    entries = []
    total_bytes = 0
    for index, path in enumerate(files, 1):
        size = path.stat().st_size
        if size > max_bytes or total_bytes + size > max_bytes:
            limit_mb = max_bytes // (1024 * 1024)
            raise CoachError(f"批量 AI 转换源文件合计不得超过 {limit_mb} MB；请分批创建任务")
        raw = path.read_bytes()
        total_bytes += len(raw)
        if total_bytes > max_bytes:
            limit_mb = max_bytes // (1024 * 1024)
            raise CoachError(f"批量 AI 转换源文件合计不得超过 {limit_mb} MB；请分批创建任务")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise CoachError(f"批量转换文件必须是 UTF-8 文本：{path}") from error
        multi_source = is_directory or (selected_mode and len(files) > 1)
        source_ref = references.get(str(path.resolve()), str(path) if multi_source else (arguments.get("source_ref") or str(path)))
        source_ref = clean_text(source_ref, "映射来源引用", max_length=2000)
        display_name = str(path.relative_to(root)) if is_directory else path.name
        source_id = f"source-{index:03d}"
        entries.append({
            "id": source_id,
            "original_path": str(path.resolve()),
            "display_name": display_name,
            "format": file_format(path, arguments.get("format")),
            "raw": raw,
            "text": text,
            "sha256": sha256_bytes(raw),
            "source_name": source_name,
            "source_ref": source_ref,
            "usage_note": usage_note,
            "license": license_name,
            "import_root": str(root.resolve() if is_directory else path.parent.resolve()),
            "errors": [error for error in errors if isinstance(error, dict) and error.get("file") == str(path)],
        })
    return entries


def prepare_collection_sources(entries, task_dir):
    snapshot_root = Path(task_dir) / "sources"
    snapshot_root.mkdir()
    sources = []
    processed_texts = []
    inventory = []
    incomplete_sources = []
    for entry in entries:
        snapshot_name = f"sources/{entry['id']}{Path(entry['original_path']).suffix.lower()}"
        snapshot = Path(task_dir) / snapshot_name
        with snapshot.open("xb") as stream:
            stream.write(entry["raw"])
        common = {
            "import_root": entry["import_root"],
            "source_name": entry["source_name"],
            "source_ref": entry["source_ref"],
            "source_id": entry["id"],
        }
        if entry["format"] == "markdown":
            processed, assets = prepare_markdown_assets(entry["original_path"], entry["text"], task_dir, **common)
        else:
            processed = entry["text"]
            assets = prepare_structured_assets(entry["original_path"], processed, task_dir, entry["format"], **common)
            if assets is None:
                assets = []
                incomplete_sources.append(entry["id"])
        inventory.extend(assets)
        processed_texts.append({"source_id": entry["id"], "format": entry["format"], "display_name": entry["display_name"], "text": processed})
        sources.append({
            key: value for key, value in entry.items() if key not in {"raw", "text", "import_root"}
        } | {"snapshot": snapshot_name})
    return {
        "sources": sources,
        "processed_texts": processed_texts,
        "inventory": inventory,
        "incomplete_sources": incomplete_sources,
        "text": "\n".join(item["text"] for item in processed_texts),
    }


def collection_asset_counts(inventory):
    counts = defaultdict(Counter)
    for item in inventory:
        source_id = item.get("source_id")
        if not source_id:
            raise CoachError("批量转换图片缺少来源文件编号")
        counts[source_id][item["sha256"]] += 1
    return {source_id: dict(counter) for source_id, counter in counts.items()}


def validate_collection_result(task_dir, manifest, records):
    sources = manifest.get("sources")
    if not isinstance(sources, list) or not sources:
        raise CoachError("批量转换任务缺少来源文件清单")
    by_id = {item["id"]: item for item in sources}
    result_path = Path(task_dir) / "source-results.json"
    if not result_path.is_file() or result_path.is_symlink() or result_path.stat().st_size > 1024 * 1024:
        raise CoachError("批量转换缺少有效的 source-results.json")
    try:
        report = json.loads(result_path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise CoachError("source-results.json 不是有效 UTF-8 JSON") from error
    outcomes = report.get("sources") if isinstance(report, dict) else None
    if not isinstance(outcomes, list) or len(outcomes) != len(sources):
        raise CoachError("source-results.json 必须逐一覆盖全部来源文件")
    status_by_id = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict):
            raise CoachError("批量转换文件状态必须是对象")
        source_id = outcome.get("id")
        if source_id not in by_id or source_id in status_by_id:
            raise CoachError(f"批量转换文件状态无效或重复：{source_id}")
        status = outcome.get("status")
        if status not in {"converted", "no_questions"}:
            raise CoachError(f"{source_id} 必须标记为 converted 或 no_questions")
        reason = outcome.get("reason", "")
        if not isinstance(reason, str) or (status == "no_questions" and not reason.strip()):
            raise CoachError(f"{source_id} 没有题目时必须填写非空原因")
        status_by_id[source_id] = status
    if set(status_by_id) != set(by_id):
        raise CoachError("批量转换存在遗漏或额外文件状态")
    record_sources = []
    for index, record in enumerate(records, 1):
        source_id = record.get("_task_source_id") if isinstance(record, dict) else None
        if source_id not in by_id:
            raise CoachError(f"第 {index} 题缺少有效的“来源文件: source-NNN”标记")
        if status_by_id[source_id] != "converted":
            raise CoachError(f"{source_id} 标记为无题目，结果中却包含对应题目")
        record_sources.append(source_id)
    counts = Counter(record_sources)
    for source_id, status in status_by_id.items():
        if status == "converted" and not counts[source_id]:
            raise CoachError(f"{source_id} 标记为已转换，但 completed.md 没有对应题目")
        if status == "no_questions" and counts[source_id]:
            raise CoachError(f"{source_id} 的无题目状态与结果冲突")
    return by_id, record_sources, {
        "source_count": len(sources),
        "converted_sources": sum(status == "converted" for status in status_by_id.values()),
        "empty_sources": sum(status == "no_questions" for status in status_by_id.values()),
        "question_count": len(records),
    }
