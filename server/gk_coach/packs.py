import json
import os
import re
import secrets
import tempfile
import uuid
import zipfile
from datetime import date
from pathlib import Path, PurePosixPath

from . import PACK_FORMAT_VERSION, PLUGIN_VERSION
from .assets import detect_image, iter_question_assets, preserve_assets_on_rollback, read_export_asset, store_asset_bytes, validate_pack_image
from .knowledge import card_hash, get_card
from .questions import normalize_answer_records, normalize_question, question_dict
from .util import (
    CoachError, atomic_write_text, json_text, json_value, new_id, sha256_bytes,
    sha256_text, stable_id, tokens_match, utc_now,
)

MAX_FILES = 1000
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_FILE_BYTES = 10 * 1024 * 1024
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
SECRET_PATTERN = re.compile(r"(?i)(-----BEGIN [A-Z ]*PRIVATE KEY-----|(api[_-]?key|secret|password)\s*[:=]\s*['\"]?[^\s'\"]{8,})")
SENSITIVE_PATTERN = re.compile(r"([\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d))")
LOCAL_PATH_PATTERN = re.compile(r"(?<![\w])(?:[A-Za-z]:[\\/]|\\\\|/(?:Users|home|tmp)/)[^\s\"'<>]+")


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise CoachError("版本必须使用 major.minor.patch 格式")
    return tuple(int(part) for part in value.split("."))


def validate_relative_path(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or value.startswith("/"):
        raise CoachError(f"知识包包含不安全路径：{value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "." in path.parts:
        raise CoachError(f"知识包包含路径穿越：{value}")
    if value != path.as_posix():
        raise CoachError(f"知识包路径不规范：{value}")
    if Path(value).suffix.lower() in {".py", ".pyc", ".js", ".mjs", ".ts", ".sh", ".bat", ".cmd", ".ps1", ".exe", ".dll", ".com", ".jar"}:
        raise CoachError(f"知识包不得包含脚本或可执行文件：{value}")
    return value


def semantic_question_hash(record):
    sources = [source for source in record["sources"] if not re.fullmatch(r"pack:[0-9a-f-]{36}@\d+\.\d+\.\d+", source["ref"])]
    payload = {
        "content_hash": record["content_hash"], "exam_type": record["exam_type"], "exam_name": record["exam_name"], "syllabus_version": record["syllabus_version"], "year": record["year"],
        "region": record["region"], "session": record["session"], "difficulty": record["difficulty"],
        "origin": record["origin"], "assets": record["assets"], "taxonomy_ids": sorted(record["taxonomy_ids"]),
        "primary_taxonomy_id": record["primary_taxonomy_id"], "usage_note": record["usage_note"],
        "license": record["license"], "answers": record["answers"], "sources": sources,
    }
    return sha256_text(json_text(payload))


def export_question(connection, question_id):
    row = connection.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
    if not row:
        return None
    item = question_dict(connection, row)
    item["taxonomy_ids"] = [tag["taxonomy_id"] for tag in item.pop("taxonomy")]
    primary = connection.execute("SELECT taxonomy_id FROM question_tags WHERE question_id = ? AND is_primary = 1", (question_id,)).fetchone()
    item["primary_taxonomy_id"] = primary[0] if primary else None
    for key in ("created_at", "updated_at", "archived_at", "answer_status", "has_answer_conflicts", "has_invalid_answers", "share_allowed"):
        item.pop(key, None)
    for answer in item["answers"]:
        answer.pop("recorded_at", None)
    for source in item["sources"]:
        source.pop("recorded_at", None)
    return item


def yaml_frontmatter(values):
    return "---\n" + "\n".join(f"{key}: {json_text(value)}" for key, value in values.items()) + "\n---\n"


def parse_card(path, content):
    match = re.match(r"\A---\n(.*?)\n---\n(.*)\Z", content, re.DOTALL)
    if not match:
        raise CoachError(f"卡片缺少 YAML frontmatter：{path}")
    metadata = {}
    for line in match.group(1).splitlines():
        pair = re.match(r"^([A-Za-z_][A-Za-z0-9_]*): (.+)$", line)
        if not pair:
            raise CoachError(f"卡片元数据必须使用安全的 JSON/YAML 标量：{path}: {line}")
        try:
            metadata[pair.group(1)] = json.loads(pair.group(2))
        except json.JSONDecodeError as error:
            raise CoachError(f"卡片元数据不是有效 JSON/YAML 标量：{path}: {pair.group(1)}") from error
    metadata["content"] = match.group(2)
    return metadata


def sensitive_findings(text, path):
    findings = []
    if SECRET_PATTERN.search(text):
        findings.append({"path": path, "level": "blocking", "type": "possible_credential"})
    for match in SENSITIVE_PATTERN.finditer(text):
        findings.append({"path": path, "level": "warning", "type": "possible_contact_info", "value": match.group(0)[:3] + "***"})
    if LOCAL_PATH_PATTERN.search(text):
        findings.append({"path": path, "level": "warning", "type": "possible_local_path", "value": "包含本机绝对路径；分享前请核对用户名和目录信息"})
    return findings


class PackMixin:
    def _selection(self, arguments):
        card_ids = list(dict.fromkeys(arguments.get("card_ids") or []))
        question_ids = list(dict.fromkeys(arguments.get("question_ids") or []))
        notes_for = set(arguments.get("include_notes_for") or [])
        if not notes_for.issubset(card_ids):
            raise CoachError("include_notes_for 中的每张卡片也必须位于 card_ids")
        if not card_ids and not question_ids:
            raise CoachError("至少选择一张知识卡片或一道可分享题目")
        raw_answer_ids = arguments.get("include_answer_ids")
        if raw_answer_ids is not None:
            if not isinstance(raw_answer_ids, list) or len(raw_answer_ids) > 10000 or not all(isinstance(item, str) and item for item in raw_answer_ids):
                raise CoachError("include_answer_ids 必须是最多 10000 个答案版本 ID 的数组；显式空数组表示不导出答案")
            answer_ids = set(raw_answer_ids)
        else:
            answer_ids = None
        pack_name = arguments.get("pack_name", "").strip()
        author = arguments.get("author", "").strip()
        if not pack_name or not author:
            raise CoachError("pack_name 和 author 不能为空")
        version = arguments.get("version", "1.0.0")
        version_tuple(version)
        license_name = arguments.get("license", "CC-BY-4.0")
        return card_ids, question_ids, notes_for, answer_ids, pack_name, author, version, license_name

    def _build_pack(self, arguments, created_at=None):
        card_ids, question_ids, notes_for, answer_ids, pack_name, author, version, license_name = self._selection(arguments)
        files = {}
        errors = []
        findings = []
        licenses = set()
        custom_taxonomy = set()
        requested_taxonomy = set(arguments.get("include_taxonomy_ids") or [])
        source_lines = ["# 来源清单", "", "本清单不改变第三方内容的原有权利。", ""]
        pack_id = stable_id("knowledge-pack", f"{pack_name}|{author}")
        selected_questions = set(question_ids)
        with self.db.read() as connection:
            taxonomy_ids = set()
            cards = []
            for card_id in card_ids:
                card = get_card(connection, card_id, include_notes=True)
                if not card:
                    errors.append(f"卡片不存在：{card_id}")
                    continue
                if not card["source_name"] or not card["source_ref"] or not card["license"]:
                    errors.append(f"卡片缺少来源或许可：{card_id}")
                card["question_ids"] = [item for item in card["question_ids"] if item in selected_questions]
                available_taxonomy = {row[0] for row in connection.execute("SELECT id FROM taxonomy")}
                kept_tags = []
                for taxonomy_id in card["taxonomy_ids"]:
                    if taxonomy_id in available_taxonomy or taxonomy_id in requested_taxonomy:
                        kept_tags.append(taxonomy_id)
                        taxonomy_ids.add(taxonomy_id)
                    else:
                        custom_taxonomy.add(taxonomy_id)
                card["taxonomy_ids"] = kept_tags
                notes = card.pop("private_notes")
                card["personal_notes"] = [note["body"] for note in notes] if card_id in notes_for else []
                card["origin_id"] = card.get("origin_id") or card["id"]
                card["content_hash"] = card_hash(card)
                path = f"knowledge/{card_id}.md"
                metadata = {key: card[key] for key in ("id", "concept", "pitfalls", "source_name", "source_ref", "author", "license", "taxonomy_ids", "question_ids", "origin_id", "content_hash", "personal_notes")}
                text = yaml_frontmatter(metadata) + card["content"]
                files[path] = text.encode("utf-8")
                cards.append(card)
                licenses.add(card["license"])
                source_lines.append(f"- 卡片 `{card_id}`《{card['concept']}》：{card['source_name']}，{card['source_ref']}，许可 `{card['license']}`。")
                findings.extend(sensitive_findings(text, path))
            questions = []
            asset_manifest = []
            available_answers = []

            def export_assets(assets, question_id):
                exported = []
                for asset in assets:
                    if not isinstance(asset, dict) or not asset.get("share_allowed") or not asset.get("license") or not asset.get("source_name") or not asset.get("source_ref"):
                        errors.append(f"配图缺少逐项来源、许可或再分发授权：{question_id}")
                        continue
                    try:
                        data, _ = read_export_asset(self.data_dir, asset)
                        digest = sha256_bytes(data)
                        mime, extension = detect_image(data)
                    except (CoachError, OSError) as error:
                        errors.append(f"配图无法导出：{asset.get('ref') or asset.get('path') or question_id}：{error}")
                        continue
                    target = f"assets/{digest}{extension}"
                    files[target] = data
                    exported.append({
                        "ref": target, "sha256": digest, "mime": mime,
                        "alt": asset.get("alt", ""), "role": asset.get("role", "stem"),
                        "source_name": asset["source_name"], "source_ref": asset["source_ref"],
                        "license": asset["license"], "share_allowed": True,
                    })
                    if not any(item["path"] == target for item in asset_manifest):
                        asset_manifest.append({"path": target, "sha256": digest, "source_name": asset["source_name"], "source_ref": asset["source_ref"], "license": asset["license"]})
                    licenses.add(asset["license"])
                return exported

            for question_id in question_ids:
                row = connection.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
                if not row:
                    errors.append(f"题目不存在：{question_id}")
                    continue
                if row["archived_at"]:
                    errors.append(f"已删除题目不能加入公开知识包：{question_id}")
                if not row["share_allowed"] or not row["license"]:
                    errors.append(f"题目未明确允许再分发或缺少许可：{question_id}")
                item = export_question(connection, question_id)
                kept_tags = []
                available_taxonomy = {row[0] for row in connection.execute("SELECT id FROM taxonomy")}
                for taxonomy_id in item["taxonomy_ids"]:
                    if taxonomy_id in available_taxonomy or taxonomy_id in requested_taxonomy:
                        kept_tags.append(taxonomy_id)
                        taxonomy_ids.add(taxonomy_id)
                    else:
                        custom_taxonomy.add(taxonomy_id)
                item["taxonomy_ids"] = kept_tags
                if item["primary_taxonomy_id"] not in kept_tags:
                    item["primary_taxonomy_id"] = kept_tags[0] if kept_tags else None
                if not kept_tags:
                    errors.append(f"题目的知识点均为未选择分享的自定义知识点：{question_id}")
                item["assets"] = export_assets(item["assets"], question_id)
                for option in item["options"]:
                    if option.get("assets"):
                        option["assets"] = export_assets(option["assets"], question_id)
                for answer in item["answers"]:
                    available_answers.append({
                        "answer_id": answer["id"], "question_id": question_id,
                        "answer_type": answer["answer_type"], "version": answer["version"],
                        "source_name": answer["source_name"], "source_ref": answer["source_ref"],
                    })
                selected_answers = [answer for answer in item["answers"] if answer_ids is not None and answer["id"] in answer_ids]
                item["answers"] = selected_answers
                for answer in selected_answers:
                    answer.pop("id", None)
                    if answer.get("assets"):
                        answer["assets"] = export_assets(answer["assets"], question_id)
                item["share_allowed"] = True
                questions.append(item)
                licenses.add(item["license"])
                source_lines.append(f"- 题目 `{question_id}`：{item['usage_note']}，许可 `{item['license']}`；答案性质见 JSONL。")
                for answer in selected_answers:
                    source_lines.append(f"  - 答案 {answer['answer_type']} / {answer['version']}：{answer['source_name']}，{answer['source_ref']}。")
            available_answer_ids = {answer["answer_id"] for answer in available_answers}
            if answer_ids is not None and answer_ids - available_answer_ids:
                raise CoachError("include_answer_ids 包含未选择题目或不存在的答案版本")
            answer_selection_required = answer_ids is None and bool(available_answer_ids)
            if answer_selection_required:
                errors.append("请明确选择允许公开导出的答案版本；include_answer_ids=[] 表示只导出题目，不导出答案")
            answer_selection = {
                "required": answer_selection_required,
                "available": len(available_answer_ids),
                "selected": len(answer_ids & available_answer_ids) if answer_ids is not None else 0,
                "excluded": len(available_answer_ids) - (len(answer_ids & available_answer_ids) if answer_ids is not None else 0),
            }
            taxonomy = []
            for taxonomy_id in sorted(taxonomy_ids):
                rows = connection.execute("SELECT * FROM taxonomy WHERE id = ? ORDER BY version DESC", (taxonomy_id,)).fetchall()
                if rows:
                    row = rows[0]
                    taxonomy.append({"id": row["id"], "version": row["version"], "parent_id": row["parent_id"], "name": row["name"], "module": row["module"], "aliases": json_value(row["aliases_json"], []), "source": row["source"], "license": row["license"], "revision": row["revision"]})
                else:
                    taxonomy.append({"id": taxonomy_id, "version": "1.0", "parent_id": None, "name": taxonomy_id.rsplit(".", 1)[-1], "module": taxonomy_id.split(".", 1)[0], "aliases": [], "source": "分享者自定义知识点", "license": license_name, "revision": 1})
            private_counts = {
                "profiles": connection.execute("SELECT COUNT(*) FROM profile").fetchone()[0],
                "mocks": connection.execute("SELECT COUNT(*) FROM mocks").fetchone()[0],
                "attempts": connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0],
                "reviews": connection.execute("SELECT COUNT(*) FROM reviews").fetchone()[0],
                "review_events": connection.execute("SELECT COUNT(*) FROM review_events").fetchone()[0],
                "private_notes_total": connection.execute("SELECT COUNT(*) FROM private_notes").fetchone()[0],
            }
        if questions:
            lines = [json_text(item) for item in questions]
            files["questions/questions.jsonl"] = ("\n".join(lines) + "\n").encode("utf-8")
            for item in questions:
                findings.extend(sensitive_findings(json_text(item), f"questions/questions.jsonl#{item['id']}"))
        files["taxonomy/tree.json"] = (json.dumps({"taxonomy": taxonomy}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if asset_manifest:
            files["assets/manifest.json"] = (json.dumps({"assets": asset_manifest}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        manifest = {
            "format_version": PACK_FORMAT_VERSION, "id": pack_id, "name": pack_name, "version": version,
            "author": author, "language": "zh-CN", "license": license_name,
            "min_plugin_version": PLUGIN_VERSION, "created_at": created_at or utc_now(), "dependencies": [],
            "contents": {"knowledge_cards": len(cards), "questions": len(questions), "taxonomy": len(taxonomy), "assets": len(asset_manifest)},
            "privacy": "不包含档案、成绩、作答、复习排程；仅包含逐项明确选择的个人批注",
            "integrity": "checksums.json 仅验证完整性，不是数字签名",
        }
        files["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        files["SOURCES.md"] = ("\n".join(source_lines) + "\n").encode("utf-8")
        files["LICENSE"] = (f"本包原创内容许可：{license_name}\n\n第三方题目、配图、答案与解析仍遵循各记录标注的许可；本包不改变其权利。\nchecksums.json 不是来源可信度的保证。\n").encode("utf-8")
        files["checksums.json"] = (json.dumps({"algorithm": "sha256", "files": {path: sha256_bytes(data) for path, data in sorted(files.items())}}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        preview = {
            "ok": not errors and not any(item["level"] == "blocking" for item in findings),
            "can_export": not errors and not any(item["level"] == "blocking" for item in findings),
            "pack_id": pack_id, "manifest": manifest,
            "files": [{"path": path, "bytes": len(data), "sha256": sha256_bytes(data)} for path, data in sorted(files.items())],
            "counts": manifest["contents"], "licenses": sorted(licenses), "errors": errors,
            "sensitive_findings": findings, "excluded_custom_taxonomy": sorted(custom_taxonomy - requested_taxonomy),
            "private_data_excluded": private_counts,
            "personal_notes_explicitly_included": len(notes_for),
            "question_notes_included": 0,
            "answer_selection": answer_selection,
            "available_answer_versions": available_answers,
            "message": "确认文件、答案版本、许可和敏感信息后才能导出；不会自动上传或 git push",
        }
        token_payload = {"files": {path: sha256_bytes(data) for path, data in sorted(files.items())}, "preview": {"errors": errors, "findings": findings, "notes": sorted(notes_for)}}
        preview["preview_token"] = sha256_text(json_text(token_payload)) if preview["can_export"] else None
        return files, preview

    def preview_knowledge_pack_export(self, arguments):
        files, preview = self._build_pack(arguments)
        if preview["preview_token"]:
            preview["preview_token"] = f"{preview['manifest']['created_at']}.{preview['preview_token']}"
        return preview

    def export_knowledge_pack(self, arguments):
        if arguments.get("confirmed") is not True:
            raise CoachError("导出公开知识包必须 confirmed=true")
        created_at, separator, token_digest = arguments.get("preview_token", "").partition(".")
        if not separator or not token_digest:
            raise CoachError("预览令牌格式无效，请重新预览")
        files, preview = self._build_pack(arguments, created_at)
        if not preview["can_export"]:
            raise CoachError("导出预览存在阻断问题：" + json_text(preview["errors"] + preview["sensitive_findings"]))
        if not tokens_match(token_digest, preview["preview_token"] or ""):
            raise CoachError("预览令牌无效或选择内容已变化，请重新预览")
        output = Path(arguments["output_path"]).expanduser()
        if output.exists():
            raise CoachError("输出路径已存在；为避免覆盖，请选择新路径")
        output.parent.mkdir(parents=True, exist_ok=True)
        file_format = arguments.get("format", "directory")
        if file_format == "directory":
            try:
                output.mkdir()
            except FileExistsError as error:
                raise CoachError("输出路径已存在；为避免覆盖，请选择新路径") from error
            try:
                for path, data in files.items():
                    target = output.joinpath(*PurePosixPath(path).parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
            except BaseException:
                for path in sorted(output.rglob("*"), reverse=True):
                    if path.is_file():
                        path.unlink()
                    else:
                        path.rmdir()
                output.rmdir()
                raise
        elif file_format == "zip":
            handle, temporary_name = tempfile.mkstemp(prefix=f".{output.name}.", dir=output.parent)
            try:
                with os.fdopen(handle, "wb") as raw:
                    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
                        for path, data in sorted(files.items()):
                            archive.writestr(path, data)
                try:
                    os.link(temporary_name, output)
                except FileExistsError as error:
                    raise CoachError("输出路径已存在；为避免覆盖，请选择新路径") from error
            finally:
                try:
                    os.unlink(temporary_name)
                except FileNotFoundError:
                    pass
        else:
            raise CoachError("format 仅支持 directory 或 zip")
        return {"ok": True, "output_path": str(output), "format": file_format, "counts": preview["counts"], "uploaded": False, "message": "知识包已在本地生成；校验值不是数字签名"}


def read_pack(path):
    source = Path(path).expanduser()
    files = {}
    if source.is_dir():
        if source.is_symlink():
            raise CoachError("知识包目录不得是符号链接")
        all_files = [item for item in source.rglob("*") if item.is_file()]
        if len(all_files) > MAX_FILES:
            raise CoachError("知识包文件数超过 1000")
        total = 0
        for item in all_files:
            if item.is_symlink():
                raise CoachError("知识包不得包含符号链接")
            relative = item.relative_to(source).as_posix()
            validate_relative_path(relative)
            size = item.stat().st_size
            if size > MAX_FILE_BYTES:
                raise CoachError(f"知识包单文件超过 10 MB：{relative}")
            total += size
            if total > MAX_TOTAL_BYTES:
                raise CoachError("知识包总大小超过 50 MB")
            files[relative] = item.read_bytes()
    elif source.is_file() and zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_FILES:
                raise CoachError("ZIP 文件数超过 1000")
            total = 0
            for info in infos:
                if info.is_dir():
                    continue
                relative = validate_relative_path(info.filename)
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise CoachError("ZIP 不得包含符号链接")
                if info.file_size > MAX_FILE_BYTES:
                    raise CoachError(f"ZIP 单文件超过 10 MB：{relative}")
                if info.file_size > 1024 and (info.compress_size == 0 or info.file_size / max(info.compress_size, 1) > 200):
                    raise CoachError(f"ZIP 压缩比异常，拒绝可能的压缩炸弹：{relative}")
                total += info.file_size
                if total > MAX_TOTAL_BYTES:
                    raise CoachError("ZIP 解压后总大小超过 50 MB")
                if relative in files:
                    raise CoachError(f"ZIP 包含重复路径：{relative}")
                files[relative] = archive.read(info)
    else:
        raise FileNotFoundError(f"知识包目录或 ZIP 不存在：{source}")
    if "manifest.json" not in files or "checksums.json" not in files:
        raise CoachError("知识包缺少 manifest.json 或 checksums.json")
    try:
        manifest = json.loads(files["manifest.json"])
        checksums = json.loads(files["checksums.json"])
    except json.JSONDecodeError as error:
        raise CoachError("manifest.json 或 checksums.json 格式损坏") from error
    if not isinstance(manifest, dict) or manifest.get("format_version") != PACK_FORMAT_VERSION:
        raise CoachError(f"不支持的知识包格式版本：{manifest.get('format_version') if isinstance(manifest, dict) else '无效'}")
    for key in ("id", "name", "version", "author", "language", "license", "min_plugin_version"):
        if not isinstance(manifest.get(key), str) or not manifest[key]:
            raise CoachError(f"manifest 缺少字段：{key}")
    try:
        manifest["id"] = str(uuid.UUID(manifest["id"]))
    except ValueError as error:
        raise CoachError("知识包 id 必须是 UUID") from error
    version_tuple(manifest["version"])
    if version_tuple(manifest["min_plugin_version"]) > version_tuple(PLUGIN_VERSION):
        raise CoachError(f"知识包需要插件 {manifest['min_plugin_version']}，当前为 {PLUGIN_VERSION}")
    if not isinstance(checksums.get("files"), dict) or checksums.get("algorithm") != "sha256":
        raise CoachError("checksums.json 缺少 SHA-256 文件清单")
    expected = set(files) - {"checksums.json"}
    if set(checksums["files"]) != expected:
        raise CoachError("checksums.json 文件清单与实际文件不一致")
    for relative, data in files.items():
        if relative == "checksums.json":
            continue
        if checksums["files"][relative] != sha256_bytes(data):
            raise CoachError(f"文件哈希校验失败：{relative}")
    issues = []
    unrecognized = []
    for relative in files:
        recognized = relative in {"manifest.json", "checksums.json", "SOURCES.md", "LICENSE"}
        recognized = recognized or (relative.startswith("knowledge/") and relative.endswith(".md"))
        recognized = recognized or (relative.startswith("questions/") and relative.endswith(".jsonl"))
        recognized = recognized or (relative.startswith("taxonomy/") and relative.endswith(".json"))
        recognized = recognized or (relative.startswith("assets/") and (relative == "assets/manifest.json" or Path(relative).suffix.lower() in IMAGE_EXTENSIONS))
        if not recognized:
            unrecognized.append(relative)
    for relative, data in files.items():
        if relative.startswith("assets/") and relative != "assets/manifest.json":
            validate_pack_image(relative, data)
    cards = []
    for relative, data in sorted(files.items()):
        if not relative.startswith("knowledge/") or not relative.endswith(".md"):
            continue
        try:
            card = parse_card(relative, data.decode("utf-8"))
            card["id"] = str(uuid.UUID(card["id"]))
            if relative != f"knowledge/{card['id']}.md":
                raise CoachError(f"卡片路径与稳定 ID 不一致：{relative}")
            for key in ("concept", "content", "source_name", "source_ref", "author", "license"):
                if not isinstance(card.get(key), str) or not card[key].strip():
                    issues.append({"type": "missing_source_or_license" if key in {"source_name", "source_ref", "license"} else "invalid_card", "path": relative, "field": key})
            card["pitfalls"] = card.get("pitfalls") or ""
            card["taxonomy_ids"] = card.get("taxonomy_ids") or []
            card["question_ids"] = card.get("question_ids") or []
            card["personal_notes"] = card.get("personal_notes") or []
            if not all(isinstance(value, list) for value in (card["taxonomy_ids"], card["question_ids"], card["personal_notes"])):
                raise CoachError(f"卡片关联字段必须是数组：{relative}")
            computed = card_hash(card)
            if card.get("content_hash") != computed:
                raise CoachError(f"卡片语义哈希不一致：{relative}")
            cards.append(card)
        except (KeyError, ValueError, TypeError, UnicodeDecodeError) as error:
            if isinstance(error, CoachError):
                raise
            raise CoachError(f"卡片 schema 无效：{relative}: {error}") from error
    questions = []
    defaults = {"source_name": f"知识包 {manifest['name']}", "source_ref": f"pack:{manifest['id']}@{manifest['version']}", "usage_note": "见知识包来源与许可清单", "license": manifest["license"]}
    for relative, data in sorted(files.items()):
        if not relative.startswith("questions/") or not relative.endswith(".jsonl"):
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise CoachError(f"题目文件不是 UTF-8：{relative}") from error
        for line_number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
                normalized = normalize_question(raw, {**defaults, "share_allowed": bool(raw.get("share_allowed"))})
                normalized["semantic_hash"] = semantic_question_hash(normalized)
                normalized["share_allowed"] = bool(raw.get("share_allowed")) and bool(normalized["license"])
                if not normalized["share_allowed"]:
                    issues.append({"type": "missing_redistribution_permission", "path": relative, "line": line_number})
                questions.append(normalized)
            except (json.JSONDecodeError, ValueError, TypeError) as error:
                raise CoachError(f"题目 schema 无效：{relative}:{line_number}: {error}") from error
    for question in questions:
        for asset in iter_question_assets(question):
            if asset["ref"] not in files:
                issues.append({"type": "missing_asset", "question_id": question["id"], "ref": asset["ref"]})
    taxonomy = []
    for relative, data in files.items():
        if not relative.startswith("taxonomy/") or not relative.endswith(".json"):
            continue
        value = json.loads(data)
        entries = value.get("taxonomy") if isinstance(value, dict) else None
        if not isinstance(entries, list):
            raise CoachError(f"知识点文件必须包含 taxonomy 数组：{relative}")
        for item in entries:
            if not isinstance(item, dict) or not all(item.get(key) for key in ("id", "version", "name", "module", "source", "license")):
                issues.append({"type": "invalid_taxonomy", "path": relative})
            else:
                taxonomy.append(item)
    if len({card["id"] for card in cards}) != len(cards) or len({item["id"] for item in questions}) != len(questions):
        raise CoachError("知识包包含重复内容 ID")
    pack_checksum = sha256_text(json_text(checksums["files"]))
    return {"files": files, "manifest": manifest, "cards": cards, "questions": questions, "taxonomy": taxonomy, "issues": issues, "unrecognized": unrecognized, "pack_checksum": pack_checksum, "defaults": defaults}


class PackImportMixin:
    def _import_preview(self, loaded):
        counts = {"new": 0, "same": 0, "update": 0, "conflict": 0, "missing_license": len(loaded["issues"]), "unrecognized": len(loaded["unrecognized"])}
        records = []
        issues = list(loaded["issues"])
        with self.db.read() as connection:
            included_questions = {item["id"] for item in loaded["questions"]}
            for card in loaded["cards"]:
                existing = get_card(connection, card["id"])
                current_hash = card_hash(existing) if existing else None
                if not existing:
                    status = "new"
                elif current_hash == card["content_hash"]:
                    status = "same"
                elif existing["local_modified"]:
                    status = "conflict"
                else:
                    status = "update"
                counts[status] += 1
                for question_id in card["question_ids"]:
                    if question_id not in included_questions and not connection.execute("SELECT 1 FROM questions WHERE id = ?", (question_id,)).fetchone():
                        issues.append({"type": "missing_question_reference", "card_id": card["id"], "question_id": question_id})
                records.append({"type": "knowledge_card", "id": card["id"], "status": status, "current_hash": current_hash, "incoming_hash": card["content_hash"]})
            for question in loaded["questions"]:
                row = connection.execute("SELECT * FROM questions WHERE id = ?", (question["id"],)).fetchone()
                same_content = connection.execute("SELECT * FROM questions WHERE content_hash = ?", (question["content_hash"],)).fetchone()
                current_hash = None
                if row:
                    current = export_question(connection, row["id"])
                    normalized_current = normalize_question(current, {**loaded["defaults"], "allow_external_assets": True})
                    current_hash = semantic_question_hash(normalized_current)
                target_content_conflict_id = same_content["id"] if row and same_content and same_content["id"] != row["id"] else None
                if target_content_conflict_id:
                    status = "conflict"
                    reason = "包内题干内容与本地另一道不同 ID 的题目相同，不能直接覆盖；请保留本地或保留双方"
                elif not row and same_content:
                    status = "conflict"
                    reason = "相同题干内容对应不同稳定 ID，需人工选择"
                elif not row:
                    status = "new"
                    reason = None
                elif current_hash == question["semantic_hash"]:
                    status = "same"
                    reason = None
                else:
                    status = "conflict"
                    reason = "本地题目与包内版本的题干、答案、出处或知识点存在差异；默认保留本地，只有 import 策略会覆盖"
                counts[status] += 1
                records.append({
                    "type": "question", "id": question["id"], "status": status,
                    "current_hash": current_hash, "incoming_hash": question["semantic_hash"], "reason": reason,
                    "current_share_allowed": bool(row["share_allowed"]) if row else None,
                    "incoming_share_allowed": bool(question["share_allowed"]),
                    "share_permission_preserved": bool(row and not row["share_allowed"] and question["share_allowed"]),
                    "keep_both_action": "merge" if same_content else "copy",
                    "target_content_conflict_id": target_content_conflict_id,
                })
        can_import = not issues and not loaded["unrecognized"]
        token_payload = {"pack": loaded["pack_checksum"], "records": records, "issues": issues, "unrecognized": loaded["unrecognized"]}
        return {
            "ok": can_import, "can_import": can_import, "pack": loaded["manifest"], "counts": counts,
            "records": records, "issues": issues, "unrecognized_files": loaded["unrecognized"],
            "default_conflict_strategy": "keep_local", "supported_conflict_strategies": ["keep_local", "keep_both", "import"],
            "share_permission_policy": "existing_questions_keep_local",
            "share_permission_notice": "覆盖已有题只替换内容，保留该题当前的分享授权；新题和新副本采用包内授权",
            "preview_token": sha256_text(json_text(token_payload)) if can_import else None,
            "message": "哈希仅验证完整性，不代表来源可信；默认不覆盖本地修改，已有题的分享授权不会被提升",
        }

    def preview_knowledge_pack_import(self, arguments):
        return self._import_preview(read_pack(arguments["path"]))

    def import_knowledge_pack(self, arguments):
        if arguments.get("confirmed") is not True:
            raise CoachError("导入知识包必须 confirmed=true")
        strategy = arguments.get("conflict_strategy", "keep_local")
        if strategy not in {"keep_local", "keep_both", "import"}:
            raise CoachError("conflict_strategy 仅支持 keep_local/keep_both/import")
        loaded = read_pack(arguments["path"])
        preview = self._import_preview(loaded)
        if not preview["can_import"]:
            raise CoachError("知识包预检存在阻断问题：" + json_text(preview["issues"] + preview["unrecognized_files"]))
        if not tokens_match(arguments.get("preview_token"), preview["preview_token"] or ""):
            raise CoachError("导入预览令牌无效或本地内容已变化，请重新预览")
        if strategy == "import":
            conflicts = [item for item in preview["records"] if item.get("target_content_conflict_id")]
            if conflicts:
                details = "；".join(f"{item['id']} 与本地题目 {item['target_content_conflict_id']} 内容哈希冲突" for item in conflicts[:10])
                raise CoachError("不能直接覆盖目标题目，请改用 keep_local 或 keep_both：" + details)
        statuses = {(item["type"], item["id"]): item["status"] for item in preview["records"]}
        now = utc_now()
        imported = {"knowledge_cards": 0, "questions": 0, "taxonomy": 0, "same": 0, "kept_local": 0, "copies": 0, "merged": 0}
        question_id_map = {}
        written_assets = []
        try:
            for relative, data in loaded["files"].items():
                if not relative.startswith("assets/") or relative == "assets/manifest.json":
                    continue
                _, target, _ = store_asset_bytes(self.data_dir, data, written_assets, Path(relative).suffix.lower())
            with self.db.transaction() as connection:
                for item in loaded["taxonomy"]:
                    cursor = connection.execute(
                        """INSERT OR IGNORE INTO taxonomy(id, version, parent_id, name, module, aliases_json, source, license, revision)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (item["id"], item["version"], item.get("parent_id"), item["name"], item["module"], json_text(item.get("aliases") or []), item["source"], item["license"], item.get("revision", 1)),
                    )
                    imported["taxonomy"] += cursor.rowcount
                for question in loaded["questions"]:
                    status = statuses[("question", question["id"])]
                    outcome = self._store_question(connection, question, status, strategy, loaded["manifest"], now)
                    imported["questions"] += int(outcome in {"new", "updated"})
                    imported["copies"] += int(outcome == "copy")
                    imported["merged"] += int(outcome == "merged")
                    imported["same"] += int(outcome == "same")
                    imported["kept_local"] += int(outcome == "kept_local")
                    if outcome == "merged":
                        target = connection.execute("SELECT id FROM questions WHERE content_hash = ?", (question["content_hash"],)).fetchone()
                        question_id_map[question["id"]] = target["id"]
                for card in loaded["cards"]:
                    status = statuses[("knowledge_card", card["id"])]
                    outcome = self._store_card(connection, card, status, strategy, loaded["manifest"], now, question_id_map)
                    imported["knowledge_cards"] += int(outcome in {"new", "updated"})
                    imported["copies"] += int(outcome == "copy")
                    imported["merged"] += int(outcome == "merged")
                    imported["same"] += int(outcome == "same")
                    imported["kept_local"] += int(outcome == "kept_local")
                connection.execute(
                    "INSERT OR IGNORE INTO imported_packages(id, pack_id, version, checksum, imported_at) VALUES (?, ?, ?, ?, ?)",
                    (stable_id("package-import", loaded["pack_checksum"]), loaded["manifest"]["id"], loaded["manifest"]["version"], loaded["pack_checksum"], now),
                )
        except BaseException:
            preserve_assets_on_rollback(written_assets)
            raise
        return {"ok": True, "pack_id": loaded["manifest"]["id"], "version": loaded["manifest"]["version"], "conflict_strategy": strategy, "results": imported, "rolled_back": False, "message": "导入已在单一数据库事务中完成；重复导入相同内容不会生成重复卡片或题目"}

    def _store_personal_notes(self, connection, target_id, bodies, now):
        for body in bodies:
            if not connection.execute("SELECT 1 FROM private_notes WHERE card_id = ? AND body = ?", (target_id, body)).fetchone():
                connection.execute("INSERT INTO private_notes(id, card_id, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?)", (new_id(), target_id, body, now, now))

    def _store_card(self, connection, card, status, strategy, manifest, now, question_id_map=None):
        if status == "same":
            self._store_personal_notes(connection, card["id"], card["personal_notes"], now)
            return "same"
        if status == "conflict" and strategy == "keep_local":
            return "kept_local"
        target_id = card["id"]
        outcome = "updated"
        if status == "new":
            outcome = "new"
        elif status == "conflict" and strategy == "keep_both":
            target_id = stable_id("pack-card-copy", f"{manifest['id']}|{card['id']}|{card['content_hash']}")
            outcome = "copy"
        elif status == "conflict" and strategy == "import":
            outcome = "updated"
        existing = connection.execute("SELECT * FROM knowledge_cards WHERE id = ?", (target_id,)).fetchone()
        if existing and existing["content_hash"] == card["content_hash"]:
            self._store_personal_notes(connection, target_id, card["personal_notes"], now)
            return "same"
        if existing and outcome in {"new", "copy"}:
            raise CoachError(f"保留双方时目标 ID 已存在不同内容：{target_id}")
        values = (card["concept"], card["content"], card["pitfalls"], card["source_name"], card["source_ref"], card["author"], card["license"], card["content_hash"], card.get("origin_id") or card["id"], manifest["id"], manifest["version"])
        if existing:
            revision = (connection.execute("SELECT MAX(revision) FROM card_revisions WHERE card_id = ?", (target_id,)).fetchone()[0] or 0) + 1
            connection.execute(
                """UPDATE knowledge_cards SET concept = ?, content = ?, pitfalls = ?, source_name = ?, source_ref = ?,
                author = ?, license = ?, content_hash = ?, origin_id = ?, origin_package_id = ?, origin_package_version = ?,
                local_modified = 0, updated_at = ? WHERE id = ?""", values + (now, target_id),
            )
            connection.execute("DELETE FROM card_tags WHERE card_id = ?", (target_id,))
            connection.execute("DELETE FROM card_question_links WHERE card_id = ?", (target_id,))
        else:
            revision = 1
            connection.execute(
                """INSERT INTO knowledge_cards(id, concept, content, pitfalls, source_name, source_ref, author, license,
                content_hash, origin_id, origin_package_id, origin_package_version, local_modified, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)""",
                (target_id, *values, now, now),
            )
            connection.execute("INSERT INTO reviews(card_id, state, due_date, updated_at) VALUES (?, 'learning', ?, ?)", (target_id, date.today().isoformat(), now))
        for taxonomy_id in card["taxonomy_ids"]:
            connection.execute("INSERT INTO card_tags(card_id, taxonomy_id) VALUES (?, ?)", (target_id, taxonomy_id))
        for question_id in card["question_ids"]:
            linked_question_id = (question_id_map or {}).get(question_id, question_id)
            connection.execute("INSERT INTO card_question_links(card_id, question_id) VALUES (?, ?)", (target_id, linked_question_id))
        saved = get_card(connection, target_id)
        connection.execute(
            "INSERT INTO card_revisions(id, card_id, revision, content_hash, snapshot_json, source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (new_id(), target_id, revision, card["content_hash"], json_text(saved), f"pack:{manifest['id']}@{manifest['version']}", now),
        )
        self._store_personal_notes(connection, target_id, card["personal_notes"], now)
        self._record_lineage(connection, "knowledge_card", target_id, card["id"], card["content_hash"], manifest, status, now)
        return outcome

    def _merge_question_content(self, connection, question, target_id, manifest, now):
        for source in question["sources"]:
            connection.execute(
                "INSERT OR IGNORE INTO question_sources(id, question_id, name, ref, usage_note, license, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (stable_id("question-source", f"{target_id}|{source['name']}|{source['ref']}"), target_id, source["name"], source["ref"], source["usage_note"], source["license"], now),
            )
        for answer in question["answers"]:
            connection.execute(
                """INSERT OR IGNORE INTO answers(id, question_id, answer_json, explanation, assets_json, answer_type, version,
                credibility_note, source_name, source_ref, recorded_at, answer_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (new_id(), target_id, json_text(answer["answer"]), answer["explanation"], json_text(answer.get("assets", [])), answer["answer_type"], answer["version"], answer["credibility_note"], answer["source_name"], answer["source_ref"], now, sha256_text(json_text(answer))),
            )
        for taxonomy_id in question["taxonomy_ids"]:
            connection.execute("INSERT OR IGNORE INTO question_tags(question_id, taxonomy_id, is_primary) VALUES (?, ?, ?)", (target_id, taxonomy_id, int(taxonomy_id == question["primary_taxonomy_id"])))
        self._record_lineage(connection, "question", target_id, question["id"], question["semantic_hash"], manifest, "merged", now)
        return "merged"

    def _store_question(self, connection, question, status, strategy, manifest, now):
        if status == "same":
            return "same"
        if status == "conflict" and strategy == "keep_local":
            return "kept_local"
        if status == "conflict" and strategy == "keep_both":
            same_content = connection.execute("SELECT id FROM questions WHERE content_hash = ?", (question["content_hash"],)).fetchone()
            if same_content:
                return self._merge_question_content(connection, question, same_content["id"], manifest, now)
        target_id = question["id"]
        outcome = "new" if status == "new" else "updated"
        if status == "conflict" and strategy == "keep_both":
            target_id = stable_id("pack-question-copy", f"{manifest['id']}|{question['id']}|{question['semantic_hash']}")
            outcome = "copy"
        existing = connection.execute("SELECT * FROM questions WHERE id = ?", (target_id,)).fetchone()
        if existing:
            current = normalize_question(export_question(connection, target_id), {"source_name": manifest["name"], "source_ref": f"pack:{manifest['id']}", "usage_note": question["usage_note"], "license": question["license"], "allow_external_assets": True})
            if semantic_question_hash(current) == question["semantic_hash"]:
                return "same"
        if existing and outcome in {"new", "copy"}:
            raise CoachError(f"题目目标 ID 已存在：{target_id}")
        share_allowed = int(existing["share_allowed"]) if existing else int(question["share_allowed"])
        values = (question["stem"], json_text(question["options"]), question["question_type"], question["exam_type"], question["exam_name"], question["syllabus_version"], question["year"], question["region"], question["session"], question["material_id"], question["material"], question["difficulty"], question["origin"], json_text(question["assets"]), question["usage_note"], question["license"], share_allowed, question["content_hash"], now)
        if existing:
            connection.execute(
                """UPDATE questions SET stem = ?, options_json = ?, question_type = ?, exam_type = ?, exam_name = ?, syllabus_version = ?, year = ?, region = ?,
                session = ?, material_id = ?, material = ?, difficulty = ?, origin = ?, assets_json = ?, usage_note = ?, license = ?,
                share_allowed = ?, content_hash = ?, updated_at = ? WHERE id = ?""", values + (target_id,),
            )
            connection.execute("DELETE FROM question_sources WHERE question_id = ?", (target_id,))
            connection.execute("DELETE FROM answers WHERE question_id = ?", (target_id,))
            connection.execute("DELETE FROM question_tags WHERE question_id = ?", (target_id,))
        else:
            connection.execute(
                """INSERT INTO questions(id, stem, options_json, question_type, exam_type, exam_name, syllabus_version, year, region, session,
                material_id, material, difficulty, origin, assets_json, usage_note, license, share_allowed, content_hash, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (target_id, *values[:-1], now, now),
            )
        for source in question["sources"]:
            connection.execute(
                "INSERT OR IGNORE INTO question_sources(id, question_id, name, ref, usage_note, license, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (stable_id("question-source", f"{target_id}|{source['name']}|{source['ref']}"), target_id, source["name"], source["ref"], source["usage_note"], source["license"], now),
            )
        for answer in question["answers"]:
            connection.execute(
                """INSERT INTO answers(id, question_id, answer_json, explanation, assets_json, answer_type, version,
                credibility_note, source_name, source_ref, recorded_at, answer_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (new_id(), target_id, json_text(answer["answer"]), answer["explanation"], json_text(answer.get("assets", [])), answer["answer_type"], answer["version"], answer["credibility_note"], answer["source_name"], answer["source_ref"], now, sha256_text(json_text(answer))),
            )
        for taxonomy_id in question["taxonomy_ids"]:
            connection.execute("INSERT INTO question_tags(question_id, taxonomy_id, is_primary) VALUES (?, ?, ?)", (target_id, taxonomy_id, int(taxonomy_id == question["primary_taxonomy_id"])))
        self._record_lineage(connection, "question", target_id, question["id"], question["semantic_hash"], manifest, status, now)
        return outcome

    def _record_lineage(self, connection, object_type, object_id, original_id, content_hash, manifest, status, now):
        existing = connection.execute("SELECT merge_history_json FROM imported_objects WHERE object_type = ? AND object_id = ?", (object_type, object_id)).fetchone()
        history = json_value(existing[0], []) if existing else []
        history.append({"pack_id": manifest["id"], "version": manifest["version"], "status": status, "content_hash": content_hash, "imported_at": now})
        connection.execute(
            """INSERT INTO imported_objects(object_type, object_id, pack_id, pack_version, original_id, content_hash, merge_history_json, imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(object_type, object_id) DO UPDATE SET pack_id = excluded.pack_id,
            pack_version = excluded.pack_version, original_id = excluded.original_id, content_hash = excluded.content_hash,
            merge_history_json = excluded.merge_history_json, imported_at = excluded.imported_at""",
            (object_type, object_id, manifest["id"], manifest["version"], original_id, content_hash, json_text(history), now),
        )
