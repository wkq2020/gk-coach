import csv
import io
import json
import re
import secrets
import uuid
from contextlib import contextmanager
from pathlib import Path

from .assets import materialize_question_assets, normalize_assets, preserve_assets_on_rollback, validate_asset_budget
from .taxonomy import EXAM_TYPES
from .util import (
    CoachError,
    clean_text,
    json_text,
    json_value,
    new_id,
    normalize_stem,
    positive_int,
    question_hash,
    sha256_text,
    stable_id,
    tokens_match,
    utc_now,
)


ANSWER_TYPES = {"official", "institution", "ai", "unknown"}
ORIGINS = {"genuine", "simulated", "adapted", "unknown"}
JUDGMENT_ANSWERS = {"正确": "A", "对": "A", "√": "A", "T": "A", "TRUE": "A", "错误": "B", "错": "B", "×": "B", "F": "B", "FALSE": "B"}
MAX_SIMILAR_CANDIDATES = 100


def parse_options(value, question_type, defaults):
    if isinstance(value, dict):
        value = [{"key": key, "text": text} for key, text in value.items()]
    if value is None and question_type == "judgment":
        value = [{"key": "A", "text": "正确"}, {"key": "B", "text": "错误"}]
    if not isinstance(value, list) or not value:
        raise CoachError("options 必须是非空数组或键值对象")
    options = []
    seen = set()
    for index, item in enumerate(value):
        if isinstance(item, str):
            match = re.match(r"^\s*([A-Za-z])[.、]\s*(.+)$", item)
            if match:
                item = {"key": match.group(1).upper(), "text": match.group(2)}
            else:
                item = {"key": chr(65 + index), "text": item}
        if not isinstance(item, dict):
            raise CoachError("选项必须是字符串或包含 key/text/assets 的对象")
        key = clean_text(str(item.get("key")).upper() if item.get("key") is not None else None, "选项 key", max_length=3)
        text = clean_text(item.get("text", ""), "选项文本", required=False, max_length=10000) or ""
        assets = normalize_assets(item.get("assets"), defaults, role="option")
        if not text and not assets:
            raise CoachError(f"选项 {key} 必须包含文字或图片")
        if key in seen:
            raise CoachError(f"选项 {key} 重复")
        seen.add(key)
        option = {"key": key, "text": text}
        if assets:
            option["assets"] = assets
        options.append(option)
    return options


def normalize_answer(value):
    if value is None:
        return []
    if isinstance(value, str):
        value = [part.strip().upper() for part in re.split(",|，|、", value) if part.strip()]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise CoachError("answer 必须是选项键字符串或字符串数组")
    return sorted({item.strip().upper() for item in value if item.strip()})


def valid_answer_keys(values, question_type, option_keys):
    if not values or not set(values).issubset(option_keys):
        return False
    if question_type in {"single", "judgment"} and len(values) != 1:
        return False
    if question_type == "judgment" and not set(values).issubset({"A", "B"}):
        return False
    return True


def normalize_answer_records(record, asset_defaults=None):
    answers = record.get("answers")
    if answers is None:
        answers = [{
            "answer": record.get("answer", []),
            "explanation": record.get("explanation", ""),
            "answer_type": record.get("answer_type", "unknown"),
            "version": record.get("answer_version", "1"),
            "credibility_note": record.get("credibility_note", ""),
            "source_name": record.get("answer_source_name", record.get("source_name", "")),
            "source_ref": record.get("answer_source_ref", record.get("source_ref", "")),
            "assets": record.get("explanation_assets"),
        }]
    if not isinstance(answers, list):
        raise CoachError("answers 必须是数组")
    normalized = []
    for answer in answers:
        if not isinstance(answer, dict):
            raise CoachError("答案版本必须是对象")
        answer_type = answer.get("answer_type", "unknown")
        if answer_type not in ANSWER_TYPES:
            raise CoachError(f"不支持的答案性质：{answer_type}")
        values = normalize_answer(answer.get("answer"))
        if answer_type != "unknown" and not values:
            raise CoachError("非 unknown 答案必须提供选项键")
        result = {
            "answer": values,
            "explanation": clean_text(answer.get("explanation", ""), "解析", required=False, max_length=50000) or "",
            "answer_type": answer_type,
            "version": clean_text(str(answer.get("version", "1")), "答案版本", max_length=100),
            "credibility_note": clean_text(answer.get("credibility_note", ""), "可信度说明", required=False) or "",
            "source_name": clean_text(answer.get("source_name") or record.get("source_name"), "答案来源", max_length=500),
            "source_ref": clean_text(answer.get("source_ref") or record.get("source_ref"), "答案出处", max_length=2000),
        }
        raw_assets = answer.get("assets", answer.get("explanation_assets"))
        if raw_assets:
            defaults = {
                **(asset_defaults or {}),
                "source_name": result["source_name"], "source_ref": result["source_ref"],
            }
            result["assets"] = normalize_assets(raw_assets, defaults, role="explanation")
        normalized.append(result)
    return normalized


def normalize_question(record, defaults):
    if not isinstance(record, dict):
        raise CoachError("每道题必须是对象")
    exam_type = record.get("exam_type")
    if exam_type not in EXAM_TYPES:
        raise CoachError("exam_type 仅支持 national/provincial/xuanxiao/linxuan/public_institution/other")
    if exam_type == "other" and not record.get("exam_name"):
        raise CoachError("exam_type=other 时必须填写具体 exam_name，不能仅归为“其他”")
    exam_name = clean_text(record.get("exam_name") or EXAM_TYPES[exam_type], "考试名称", max_length=200)
    syllabus_version = clean_text(record.get("syllabus_version", ""), "考纲版本", required=False, max_length=100) or ""
    question_type = record.get("question_type", "single")
    if question_type not in {"single", "multiple", "judgment"}:
        raise CoachError("question_type 仅支持 single/multiple/judgment")
    origin = record.get("origin", "unknown")
    if origin not in ORIGINS:
        raise CoachError("origin 仅支持 genuine/simulated/adapted/unknown")
    year = record.get("year")
    if year is not None:
        if isinstance(year, bool):
            raise CoachError("year 必须是 1900..2200 的整数，不能是布尔值")
        year = positive_int(int(year), "year", 1900, 2200)
    difficulty = record.get("difficulty")
    if difficulty is not None:
        if isinstance(difficulty, bool):
            raise CoachError("difficulty 必须是 1..5 的整数，不能是布尔值")
        difficulty = positive_int(int(difficulty), "difficulty", 1, 5)
    asset_defaults = {
        **defaults,
        "source_name": record.get("source_name", defaults["source_name"]),
        "source_ref": record.get("source_ref", defaults["source_ref"]),
        "license": record.get("license") or defaults.get("license"),
    }
    taxonomy_ids = record.get("taxonomy_ids") or []
    if not isinstance(taxonomy_ids, list):
        raise CoachError("taxonomy_ids 必须是字符串数组")
    normalized = {
        "id": record.get("id"),
        "stem": clean_text(record.get("stem"), "题干", max_length=50000),
        "options": parse_options(record.get("options"), question_type, asset_defaults),
        "question_type": question_type,
        "exam_type": exam_type,
        "exam_name": exam_name,
        "syllabus_version": syllabus_version,
        "year": year,
        "region": clean_text(record.get("region", ""), "地区", required=False, max_length=100) or "",
        "session": clean_text(record.get("session", ""), "场次", required=False, max_length=200) or "",
        "material_id": clean_text(record.get("material_id"), "material_id", required=False, max_length=500),
        "material": clean_text(record.get("material", ""), "材料", required=False, max_length=100000) or "",
        "difficulty": difficulty,
        "origin": origin,
        "assets": normalize_assets(record.get("assets"), asset_defaults, role="stem"),
        "taxonomy_ids": list(dict.fromkeys(taxonomy_ids)),
        "primary_taxonomy_id": clean_text(record.get("primary_taxonomy_id"), "primary_taxonomy_id", required=False, max_length=500),
        "usage_note": clean_text(record.get("usage_note") or defaults["usage_note"], "使用说明", max_length=5000),
        "license": clean_text(record.get("license") or defaults.get("license"), "许可", required=False, max_length=500),
        "answers": normalize_answer_records({**record, "source_name": record.get("source_name", defaults["source_name"]), "source_ref": record.get("source_ref", defaults["source_ref"])}, asset_defaults),
    }
    if not normalized["taxonomy_ids"] or not all(isinstance(item, str) and item.strip() for item in normalized["taxonomy_ids"]):
        raise CoachError("每道题至少需要一个字符串 taxonomy_id")
    if normalized["primary_taxonomy_id"] and normalized["primary_taxonomy_id"] not in normalized["taxonomy_ids"]:
        raise CoachError("主考点必须包含在 taxonomy_ids 中")
    option_keys = {option["key"] for option in normalized["options"]}
    for answer in normalized["answers"]:
        if question_type == "judgment":
            answer["answer"] = sorted({JUDGMENT_ANSWERS.get(value, value) for value in answer["answer"]})
        if answer["answer_type"] == "unknown":
            continue
        if not valid_answer_keys(answer["answer"], question_type, option_keys):
            raise CoachError("答案键必须来自本题选项，且数量必须符合题型；判断题使用 A/B 或 正确/错误")
    validate_asset_budget([normalized])
    content_hash = question_hash(normalized)
    normalized["content_hash"] = content_hash
    supplied_id = normalized["id"]
    if supplied_id:
        try:
            normalized["id"] = str(uuid.UUID(str(supplied_id)))
        except ValueError as error:
            raise CoachError("题目 id 必须是 UUID；留空可根据内容生成稳定 UUID") from error
    else:
        normalized["id"] = stable_id("question", content_hash)
    sources = record.get("sources") or []
    if not isinstance(sources, list):
        raise CoachError("sources 必须是数组")
    normalized["sources"] = [{
        "name": record.get("source_name") or defaults["source_name"],
        "ref": record.get("source_ref") or defaults["source_ref"],
        "usage_note": normalized["usage_note"],
        "license": normalized["license"],
    }]
    for source in sources:
        if not isinstance(source, dict):
            raise CoachError("题目出处必须是对象")
        normalized["sources"].append({
            "name": clean_text(source.get("name"), "来源名称", max_length=500),
            "ref": clean_text(source.get("ref"), "来源链接或文件", max_length=2000),
            "usage_note": clean_text(source.get("usage_note") or normalized["usage_note"], "使用说明", max_length=5000),
            "license": clean_text(source.get("license") or normalized["license"], "来源许可", required=False, max_length=500),
        })
    normalized["sources"] = list({(source["name"], source["ref"]): source for source in normalized["sources"]}.values())
    return normalized


def read_records(path, file_format):
    path = Path(path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"题库文件不存在：{path}")
    if path.stat().st_size > 50 * 1024 * 1024:
        raise CoachError("单个题库文件不得超过 50 MB")
    text = path.read_text(encoding="utf-8-sig")
    if file_format == "json":
        value = json.loads(text)
        records = value.get("questions") if isinstance(value, dict) else value
        if not isinstance(records, list):
            raise CoachError("JSON 题库必须是数组或包含 questions 数组的对象")
        return records
    if file_format == "jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if file_format == "csv":
        rows = []
        for row in csv.DictReader(io.StringIO(text)):
            record = dict(row)
            record["options"] = json_value(record.get("options_json"), None) or [
                {"key": key.upper(), "text": record[f"option_{key.lower()}"]}
                for key in "ABCDE" if record.get(f"option_{key.lower()}")
            ]
            record["taxonomy_ids"] = [item for item in re.split(r"[|，,]", record.get("taxonomy_ids", "")) if item]
            for key in ("year", "difficulty"):
                if record.get(key) == "":
                    record[key] = None
            rows.append(record)
        return rows
    if file_format == "markdown":
        return parse_markdown(text)
    raise CoachError("format 仅支持 json/jsonl/csv/markdown")


def extract_markdown_assets(record):
    pattern = re.compile(r"!\[([^\]]*)\]\((<[^>]+>|[^)]+)\)")

    def extract(text, role):
        assets = []

        def replace(match):
            path = match.group(2).strip()
            if path.startswith("<") and path.endswith(">"):
                path = path[1:-1].strip()
            assets.append({"path": path, "alt": match.group(1).strip(), "role": role})
            return ""

        cleaned = pattern.sub(replace, text or "")
        return "\n".join(line for line in cleaned.splitlines() if line.strip()).strip(), assets

    assets = list(record.get("assets") or [])
    for field in ("stem", "material"):
        if record.get(field):
            record[field], extracted = extract(record[field], field)
            assets.extend(extracted)
    for option in record.get("options", []):
        option["text"], option_assets = extract(option.get("text", ""), "option")
        if option_assets:
            option["assets"] = option_assets
    if record.get("explanation"):
        record["explanation"], explanation_assets = extract(record["explanation"], "explanation")
        if explanation_assets:
            record["explanation_assets"] = explanation_assets
    if assets:
        record["assets"] = assets
    return record


def parse_markdown(text):
    records = []
    sections = re.split(r"(?m)^##\s+", text)
    metadata_keys = {
        "题干": "stem", "答案": "answer", "解析": "explanation", "考试": "exam_type",
        "考试名称": "exam_name", "考纲版本": "syllabus_version", "考纲": "syllabus_version",
        "年份": "year", "地区": "region", "场次": "session", "题型": "question_type",
        "答案性质": "answer_type", "答案版本": "answer_version", "知识点": "taxonomy_ids",
        "主考点": "primary_taxonomy_id", "难度": "difficulty", "真实性": "origin",
        "材料ID": "material_id", "材料": "material", "许可": "license",
        "来源文件": "_task_source_id",
    }
    for section in sections[1:]:
        lines = section.splitlines()
        external_id = lines[0].strip()
        record = {"id": None, "options": []}
        active = None
        for line in lines[1:]:
            option = re.match(r"^\s*([A-Za-z])[.、]\s+(.+)$", line)
            meta = re.match(r"^([^:：]{1,20})[:：]\s*(.*)$", line)
            if option:
                record["options"].append({"key": option.group(1).upper(), "text": option.group(2).strip()})
                active = None
            elif meta and meta.group(1).strip() in metadata_keys:
                key = metadata_keys[meta.group(1).strip()]
                value = meta.group(2).strip()
                if key == "taxonomy_ids":
                    value = [item.strip() for item in re.split(r"[,，、|]", value) if item.strip()]
                elif key in {"year", "difficulty"} and value:
                    value = int(value)
                record[key] = value
                active = key if key in {"stem", "explanation", "material"} else None
            elif active and line.strip():
                record[active] += "\n" + line.strip()
        if external_id and external_id.lower() not in {"question", "题目"}:
            try:
                record["id"] = str(uuid.UUID(external_id))
            except ValueError:
                record["id"] = None
                record["stem"] = record.get("stem", "")
                record["external_id"] = external_id
        extract_markdown_assets(record)
        if record.get("stem"):
            records.append(record)
    if not records:
        raise CoachError("Markdown 中未识别到题目。每题需以“## ”开头，并包含“题干:”“考试:”“知识点:”和选项；完整示例见 docs/data-spec.md")
    return records


def answer_dict(row):
    result = {
        "id": row["id"],
        "answer": json_value(row["answer_json"], []),
        "explanation": row["explanation"],
        "answer_type": row["answer_type"],
        "version": row["version"],
        "credibility_note": row["credibility_note"],
        "source_name": row["source_name"],
        "source_ref": row["source_ref"],
        "recorded_at": row["recorded_at"],
    }
    assets = json_value(row["assets_json"], [])
    if assets:
        result["assets"] = assets
    return result


def question_dict(connection, row, include_answers=True):
    result = {
        "id": row["id"], "stem": row["stem"], "options": json_value(row["options_json"], []),
        "question_type": row["question_type"], "exam_type": row["exam_type"], "exam_name": row["exam_name"], "syllabus_version": row["syllabus_version"], "year": row["year"],
        "region": row["region"], "session": row["session"], "material_id": row["material_id"],
        "material": row["material"], "difficulty": row["difficulty"], "origin": row["origin"],
        "assets": json_value(row["assets_json"], []), "usage_note": row["usage_note"],
        "license": row["license"], "share_allowed": bool(row["share_allowed"]),
        "content_hash": row["content_hash"], "created_at": row["created_at"], "updated_at": row["updated_at"], "archived_at": row["archived_at"],
    }
    result["sources"] = [dict(source) for source in connection.execute(
        "SELECT name, ref, usage_note, license, recorded_at FROM question_sources WHERE question_id = ? ORDER BY name", (row["id"],)
    )]
    result["taxonomy"] = [dict(tag) for tag in connection.execute(
        "SELECT taxonomy_id, is_primary FROM question_tags WHERE question_id = ? ORDER BY is_primary DESC, taxonomy_id", (row["id"],)
    )]
    for tag in result["taxonomy"]:
        tag["is_primary"] = bool(tag["is_primary"])
    answers = [answer_dict(answer) for answer in connection.execute(
        "SELECT * FROM answers WHERE question_id = ? ORDER BY recorded_at, version", (row["id"],)
    )]
    usable = [answer for answer in answers if answer["answer_type"] != "unknown" and answer["answer"]]
    option_keys = {option["key"] for option in result["options"]}
    valid_usable = [answer for answer in usable if valid_answer_keys(answer["answer"], row["question_type"], option_keys)]
    distinct_answers = {json_text(answer["answer"]) for answer in valid_usable}
    result["answer_status"] = "verified" if any(a["answer_type"] in {"official", "institution"} for a in valid_usable) else ("ai_only" if valid_usable else "unverified")
    result["has_answer_conflicts"] = len(distinct_answers) > 1
    result["has_invalid_answers"] = len(valid_usable) != len(usable)
    if include_answers:
        result["answers"] = answers
    return result


def _classification_independent_hash(record):
    return question_hash({**record, "exam_type": "national", "exam_name": "__source_metadata__"})


def _existing_classification_independent_hash(existing):
    return _classification_independent_hash({
        "stem": existing["stem"], "options": json_value(existing["options_json"], []),
        "assets": json_value(existing["assets_json"], []), "question_type": existing["question_type"],
        "material": existing["material"],
    })


def _same_question_except_classification(existing, record):
    return _existing_classification_independent_hash(existing) == _classification_independent_hash(record)


def _classification_change(existing, record):
    current = {
        "origin": existing["origin"], "exam_type": existing["exam_type"],
        "exam_name": existing["exam_name"] or EXAM_TYPES[existing["exam_type"]],
    }
    incoming = {key: record[key] for key in ("origin", "exam_type", "exam_name")}
    if current == incoming:
        return None
    return {"question_id": existing["id"], "current": current, "incoming": incoming}


def _source_classification_match(connection, record, similarity):
    source_ref = record["sources"][0]["ref"]
    indexes = similarity.setdefault("classification_indexes", {})
    if source_ref not in indexes:
        index = {}
        rows = connection.execute("SELECT * FROM questions WHERE id IN (SELECT question_id FROM question_sources WHERE ref = ?)", (source_ref,))
        for row in rows:
            index.setdefault(_existing_classification_independent_hash(row), []).append(row)
        indexes[source_ref] = index
    candidates = indexes[source_ref].get(_classification_independent_hash(record), [])
    if len(candidates) > 1:
        raise CoachError("同一来源存在多道仅分类不同的相同题，请先去重后再导入")
    return candidates[0] if candidates else None


def _cross_source_classification_matches(connection, record, similarity):
    if similarity.get("index") is None:
        stem_index = {}
        for candidate in connection.execute("SELECT id, stem, content_hash FROM questions"):
            stem_index.setdefault(normalize_stem(candidate["stem"]), []).append((candidate["id"], candidate["content_hash"]))
        similarity["index"] = stem_index
    if "initial_question_ids" not in similarity:
        similarity["initial_question_ids"] = {question_id for entries in similarity["index"].values() for question_id, _ in entries}
    normalized_stem = normalize_stem(record["stem"])
    indexes = similarity.setdefault("cross_source_stem_indexes", {})
    if normalized_stem not in indexes:
        candidate_ids = [question_id for question_id, _ in similarity["index"].get(normalized_stem, []) if question_id in similarity["initial_question_ids"]]
        rows = []
        for offset in range(0, len(candidate_ids), 500):
            chunk = candidate_ids[offset:offset + 500]
            placeholders = ",".join("?" for _ in chunk)
            rows.extend(connection.execute(f"SELECT * FROM questions WHERE id IN ({placeholders})", chunk))
        index = {}
        for row in rows:
            index.setdefault(_existing_classification_independent_hash(row), []).append(row)
        indexes[normalized_stem] = index
    return indexes[normalized_stem].get(_classification_independent_hash(record), [])


def _cross_source_duplicate_policy(arguments):
    policy = arguments.get("cross_source_duplicate_policy", "review")
    if policy not in {"review", "merge", "separate"}:
        raise CoachError("cross_source_duplicate_policy 仅支持 review/merge/separate")
    return policy


def _classification_policy(arguments):
    policy = arguments.get("classification_policy", "preserve_local")
    if policy not in {"preserve_local", "use_file"}:
        raise CoachError("classification_policy 仅支持 preserve_local/use_file")
    return policy


def _apply_classification_policy(connection, existing, record, arguments, result, now):
    change = _classification_change(existing, record)
    if not change:
        return
    if _classification_policy(arguments) == "preserve_local":
        result["classification_preserved"].append(change)
        return
    conflict = connection.execute("SELECT id FROM questions WHERE content_hash = ? AND id <> ?", (record["content_hash"], existing["id"])).fetchone()
    if conflict:
        raise CoachError(f"采用文件分类会与题目 {conflict['id']} 产生内容哈希冲突，未导入任何记录")
    connection.execute(
        "UPDATE questions SET origin = ?, exam_type = ?, exam_name = ?, content_hash = ?, updated_at = ? WHERE id = ?",
        (record["origin"], record["exam_type"], record["exam_name"], record["content_hash"], now, existing["id"]),
    )
    result["classification_updated"].append(change)


class QuestionsMixin:
    @contextmanager
    def _import_transaction(self, arguments):
        written_assets = arguments.setdefault("_written_assets", [])
        connection = arguments.get("_connection")
        try:
            if connection is not None:
                yield connection
            else:
                with self.db.transaction() as transaction:
                    yield transaction
        except BaseException:
            preserve_assets_on_rollback(written_assets)
            raise

    def import_questions(self, arguments):
        if arguments.get("paths") is not None:
            return self.import_question_folder(arguments)
        raw_path = arguments.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise CoachError("请填写文件/文件夹路径，或通过资源管理器选择文件")
        if Path(raw_path).is_dir():
            return self.import_question_folder(arguments)
        source_path = Path(arguments.get("path", "")).expanduser().resolve()
        if source_path.suffix.lower() in {".doc", ".docx", ".pdf"}:
            raise CoachError("Word/PDF 不能直接入库；请先生成 document_normalize 模型任务，完成后预览并确认转换结果")
        preview = self.preview_question_import(arguments)
        if not preview["can_import"]:
            raise CoachError("题库预览存在错误，未导入任何记录")
        if arguments.get("confirmed") is not True:
            raise CoachError("导入必须先预览并明确 confirmed=true")
        if not tokens_match(arguments.get("preview_token"), preview["preview_token"] or ""):
            raise CoachError("导入预览令牌无效或文件已变化，请重新预览")
        file_arguments = {**arguments, "_similarity": {}}
        if len(preview["files"]) == 1:
            file_arguments["format"] = preview["files"][0]["format"]
            if preview["files"][0].get("source_ref"):
                file_arguments["source_ref"] = preview["files"][0]["source_ref"]
        return self._import_question_file(file_arguments)

    def _import_question_file(self, arguments):
        source_path = Path(arguments["path"]).expanduser().resolve()
        if source_path.suffix.lower() in {".doc", ".docx", ".pdf"}:
            raise CoachError("Word/PDF 不能直接入库；请先生成 document_normalize 模型任务，完成后预览并确认转换结果")
        defaults = {
            "source_name": clean_text(arguments.get("source_name"), "source_name", max_length=500),
            "source_ref": clean_text(arguments.get("source_ref") or arguments.get("path"), "source_ref", max_length=2000),
            "usage_note": clean_text(arguments.get("usage_note"), "usage_note", max_length=5000),
            "license": clean_text(arguments.get("license"), "license", required=False, max_length=500),
            "base_dir": str(source_path.parent),
            "import_root": arguments.get("_import_root") or str(source_path.parent),
            "share_allowed": arguments.get("allow_redistribution", False),
        }
        allow = arguments.get("allow_redistribution", False)
        if not isinstance(allow, bool):
            raise CoachError("allow_redistribution 必须是布尔值")
        if allow and not defaults.get("license"):
            raise CoachError("允许再分发时必须明确提供 license")
        from .model_tasks import require_valid_task_result

        require_valid_task_result(self.data_dir, source_path)
        records = read_records(arguments.get("path"), arguments.get("format", "json"))
        if not records:
            raise CoachError("题库为空")
        if len(records) > 10000:
            raise CoachError("单次最多导入 10000 道题")
        normalized = []
        errors = []
        for index, record in enumerate(records):
            try:
                normalized.append(normalize_question(record, defaults))
            except (CoachError, ValueError, TypeError) as error:
                errors.append({"index": index, "error": str(error)})
        if errors:
            raise CoachError(f"题库校验失败，未导入任何记录：{json_text(errors[:10])}，共 {len(errors)} 个错误")
        written_assets = arguments.setdefault("_written_assets", [])
        try:
            validate_asset_budget(normalized)
            for record in normalized:
                materialize_question_assets(record, self.data_dir, written_assets)
        except BaseException:
            preserve_assets_on_rollback(written_assets)
            raise
        now = utc_now()
        result = {"ok": True, "imported": 0, "duplicates": 0, "new_answers": 0, "new_sources": 0, "question_ids": [], "similar_candidates": [], "similar_candidates_truncated": 0, "classification_preserved": [], "classification_updated": [], "cross_source_merged": [], "cross_source_separated": []}
        with self._import_transaction(arguments) as connection:
            similarity = arguments.get("_similarity")
            if not isinstance(similarity, dict):
                similarity = {}
                arguments["_similarity"] = similarity
            if similarity.get("index") is None:
                stem_index = {}
                for candidate in connection.execute("SELECT id, stem, content_hash FROM questions"):
                    stem_index.setdefault(normalize_stem(candidate["stem"]), []).append((candidate["id"], candidate["content_hash"]))
                similarity["index"] = stem_index
            similarity.setdefault("initial_question_ids", {question_id for entries in similarity["index"].values() for question_id, _ in entries})
            stem_index = similarity["index"]
            for record in normalized:
                same_id = connection.execute("SELECT * FROM questions WHERE id = ?", (record["id"],)).fetchone()
                if same_id and not _same_question_except_classification(same_id, record):
                    raise CoachError(f"题目 UUID {record['id']} 已对应不同内容；请保留原 ID 修订来源或更换 ID")
                existing = same_id or _source_classification_match(connection, record, similarity)
                if existing is None:
                    existing = connection.execute("SELECT * FROM questions WHERE content_hash = ?", (record["content_hash"],)).fetchone()
                if existing is None:
                    candidates = _cross_source_classification_matches(connection, record, similarity)
                    if candidates:
                        policy = _cross_source_duplicate_policy(arguments)
                        if policy == "merge":
                            if len(candidates) != 1:
                                raise CoachError("跨来源同内容题存在多个候选，不能自动合并；请选择保留两题或先人工去重")
                            existing = candidates[0]
                            result["cross_source_merged"].append(existing["id"])
                        elif policy == "separate":
                            result["cross_source_separated"].extend(candidate["id"] for candidate in candidates)
                        else:
                            raise CoachError("发现跨来源同内容题；请在预览中明确选择合并或保留两题")
                if existing is None:
                    connection.execute(
                        """INSERT INTO questions(
                        id, stem, options_json, question_type, exam_type, exam_name, syllabus_version, year, region, session,
                        material_id, material, difficulty, origin, assets_json, usage_note, license,
                        share_allowed, content_hash, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (record["id"], record["stem"], json_text(record["options"]), record["question_type"],
                         record["exam_type"], record["exam_name"], record["syllabus_version"], record["year"], record["region"], record["session"], record["material_id"],
                         record["material"], record["difficulty"], record["origin"], json_text(record["assets"]),
                         record["usage_note"], record["license"], int(allow), record["content_hash"], now, now),
                    )
                    question_id = record["id"]
                    result["imported"] += 1
                    stem_index.setdefault(normalize_stem(record["stem"]), []).append((question_id, record["content_hash"]))
                else:
                    question_id = existing["id"]
                    result["duplicates"] += 1
                    _apply_classification_policy(connection, existing, record, arguments, result, now)
                result["question_ids"].append(question_id)
                for source in record["sources"]:
                    cursor = connection.execute(
                        """INSERT OR IGNORE INTO question_sources(id, question_id, name, ref, usage_note, license, recorded_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (stable_id("question-source", f"{question_id}|{source['name']}|{source['ref']}"), question_id,
                         source["name"], source["ref"], source["usage_note"], source["license"], now),
                    )
                    result["new_sources"] += cursor.rowcount
                for answer in record["answers"]:
                    answer_hash = sha256_text(json_text(answer))
                    cursor = connection.execute(
                        """INSERT OR IGNORE INTO answers(id, question_id, answer_json, explanation, assets_json, answer_type,
                        version, credibility_note, source_name, source_ref, recorded_at, answer_hash)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (new_id(), question_id, json_text(answer["answer"]), answer["explanation"], json_text(answer.get("assets", [])), answer["answer_type"],
                         answer["version"], answer["credibility_note"], answer["source_name"], answer["source_ref"], now, answer_hash),
                    )
                    result["new_answers"] += cursor.rowcount
                for taxonomy_id in record["taxonomy_ids"]:
                    connection.execute(
                        "INSERT OR IGNORE INTO question_tags(question_id, taxonomy_id, is_primary) VALUES (?, ?, ?)",
                        (question_id, taxonomy_id, int(taxonomy_id == record["primary_taxonomy_id"])),
                    )
                for candidate_id, candidate_hash in stem_index.get(normalize_stem(record["stem"]), []):
                    if candidate_id == question_id or candidate_hash == record["content_hash"]:
                        continue
                    if len(result["similar_candidates"]) < MAX_SIMILAR_CANDIDATES:
                        result["similar_candidates"].append({"question_id": question_id, "candidate_id": candidate_id, "reason": "规范化题干相同但内容哈希不同，可能为选项、材料、图片或考试分类差异，请人工确认"})
                    else:
                        result["similar_candidates_truncated"] += 1
        result["question_ids"] = list(dict.fromkeys(result["question_ids"]))
        result["message"] = "导入事务已提交；unknown/AI 答案不会标记为官方答案"
        return result

    def list_question_exam_names(self, arguments):
        exam_type = arguments.get("exam_type", "other")
        if exam_type not in EXAM_TYPES:
            raise CoachError("不支持的考试类型")
        with self.db.read() as connection:
            rows = connection.execute(
                "SELECT DISTINCT exam_name FROM questions WHERE archived_at IS NULL AND exam_type = ? AND exam_name IS NOT NULL AND exam_name <> '' ORDER BY exam_name LIMIT 501",
                (exam_type,),
            ).fetchall()
        return {"ok": True, "exam_type": exam_type, "names": [row[0] for row in rows[:500]], "truncated": len(rows) > 500}

    def search_questions(self, arguments):
        archived_only = arguments.get("archived_only", False)
        if not isinstance(archived_only, bool):
            raise CoachError("archived_only 必须是布尔值")
        clauses = ["q.archived_at IS NOT NULL" if archived_only else "q.archived_at IS NULL"]
        values = []
        query = arguments.get("query")
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("(q.stem LIKE ? ESCAPE '\\' OR q.material LIKE ? ESCAPE '\\')")
            values.extend([f"%{escaped}%", f"%{escaped}%"])
        for key in ("exam_type", "year", "region", "origin"):
            if arguments.get(key) is not None:
                clauses.append(f"q.{key} = ?")
                values.append(arguments[key])
        if arguments.get("source_ref"):
            clauses.append("EXISTS (SELECT 1 FROM question_sources qs WHERE qs.question_id = q.id AND qs.ref = ?)")
            values.append(arguments["source_ref"])
        if arguments.get("taxonomy_id"):
            clauses.append("EXISTS (SELECT 1 FROM question_tags qt WHERE qt.question_id = q.id AND qt.taxonomy_id = ?)")
            values.append(arguments["taxonomy_id"])
        if arguments.get("module"):
            clauses.append("EXISTS (SELECT 1 FROM question_tags qt JOIN taxonomy t ON t.id = qt.taxonomy_id WHERE qt.question_id = q.id AND t.module = ?)")
            values.append(arguments["module"])
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        limit = positive_int(arguments.get("limit", 20), "limit", 1, 100)
        offset = positive_int(arguments.get("offset", 0), "offset", 0, 1000000)
        with self.db.read() as connection:
            total = connection.execute(f"SELECT COUNT(*) FROM questions q {where}", values).fetchone()[0]
            rows = connection.execute(f"SELECT q.* FROM questions q {where} ORDER BY q.year DESC, q.created_at DESC LIMIT ? OFFSET ?", values + [limit, offset]).fetchall()
            questions = [question_dict(connection, row) for row in rows]
            question_ids = [item["id"] for item in questions]
            if question_ids:
                placeholders = ",".join("?" for _ in question_ids)
                favorites = {row["question_id"] for row in connection.execute(
                    f"SELECT question_id FROM favorite_questions WHERE question_id IN ({placeholders})", question_ids,
                )}
            else:
                favorites = set()
            for item in questions:
                item["is_favorite"] = item["id"] in favorites
        return {"ok": True, "total": total, "limit": limit, "offset": offset, "questions": questions, "message": "answer_status=unverified 表示未核实；has_answer_conflicts=true 时必须并列查看答案版本"}
