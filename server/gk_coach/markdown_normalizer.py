import copy
import json
import re
import uuid
from pathlib import Path

from .assets import iter_question_assets, normalize_assets
from .questions import extract_markdown_assets
from .taxonomy import EXAM_TYPES
from .util import CoachError, atomic_write_text, json_text, stable_id

MAX_MARKDOWN_BYTES = 20 * 1024 * 1024
METADATA = {
    "题干": "stem", "题目": "stem", "问题": "stem",
    "答案": "answer", "正确答案": "answer", "参考答案": "answer",
    "解析": "explanation", "答案解析": "explanation", "解答": "explanation",
    "考试": "exam_type", "考试类型": "exam_type", "考试名称": "exam_name",
    "考纲": "syllabus_version", "考纲版本": "syllabus_version",
    "年份": "year", "地区": "region", "场次": "session",
    "题型": "question_type", "答案性质": "answer_type", "答案版本": "answer_version",
    "知识点": "taxonomy_ids", "考点": "taxonomy_ids", "主考点": "primary_taxonomy_id",
    "难度": "difficulty", "真实性": "origin", "来源": "source_name", "许可": "license",
    "材料": "material", "材料ID": "material_id",
}
EXAM_ALIASES = {
    "national": "national", "国考": "national", "国家公务员": "national",
    "provincial": "provincial", "省考": "provincial", "地方公务员": "provincial",
    "xuanxiao": "xuanxiao", "选调": "xuanxiao", "选调生": "xuanxiao",
    "linxuan": "linxuan", "遴选": "linxuan", "公务员遴选": "linxuan",
    "public_institution": "public_institution", "事业单位": "public_institution", "事业编": "public_institution",
    "other": "other", "其他": "other",
}
TAXONOMY_ALIASES = {
    "常识判断": "xingce.common", "政治理论": "xingce.common.politics",
    "言语理解与表达": "xingce.verbal", "言语理解": "xingce.verbal",
    "数量关系": "xingce.quantity", "判断推理": "xingce.judgment",
    "资料分析": "xingce.data", "增长率": "xingce.data.growth", "基期量": "xingce.data.growth",
    "比重": "xingce.data.proportion", "平均数": "xingce.data.proportion",
}
ORIGIN_ALIASES = {"真题": "genuine", "模拟": "simulated", "模拟题": "simulated", "改编": "adapted", "改编题": "adapted", "未知": "unknown"}


def split_documents(text):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    numbered = re.compile(r"^\s*(?:第\s*\d+\s*题(?:\s*[:：.、]?)|\d+\s*[.、．)]\s*\S)")
    starts = [index for index, line in enumerate(lines) if numbered.match(line)]
    if len(starts) >= 2:
        starts = [index for index in starts if not re.match(r"^\s*\d+\s*[%％]", lines[index])]
    if len(starts) < 2:
        starts = [index for index, line in enumerate(lines) if re.match(r"^#{1,6}\s+\S", line)]
    if not starts:
        starts = [0]
    blocks = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        if end - start > 1:
            blocks.append((start + 1, lines[start:end]))
    return blocks


def parse_exam(value):
    if not value:
        return None
    normalized = value.strip().lower()
    if normalized in EXAM_TYPES:
        return normalized
    for alias, exam_type in EXAM_ALIASES.items():
        if alias.lower() == normalized:
            return exam_type
    for alias, exam_type in EXAM_ALIASES.items():
        if len(alias) >= 2 and alias.lower() in normalized:
            return exam_type
    return None


def parse_taxonomy(value):
    if not value:
        return []
    values = [item.strip() for item in re.split(r"[,，、|/]", value) if item.strip()]
    result = []
    for item in values:
        mapped = item if item.startswith("xingce.") else TAXONOMY_ALIASES.get(item)
        if mapped:
            result.append(mapped)
    return list(dict.fromkeys(result))


def normalize_answer(value):
    if not value:
        return []
    return sorted({item.upper() for item in re.findall(r"[A-Za-z]", value)})


def parse_block(start_line, lines):
    record = {"source_line": start_line, "options": [], "taxonomy_ids": [], "warnings": []}
    active = None
    stem_lines = []
    for line in lines:
        stripped = line.strip()
        option = re.match(r"^\s*(?:[\(（\[【]\s*)?([A-Za-z])(?:[\)）\]】]|[.、．)])\s*(.+)$", stripped)
        metadata = re.match(r"^([^:：]{1,20})[:：]\s*(.*)$", stripped)
        if option:
            record["options"].append({"key": option.group(1).upper(), "text": option.group(2).strip()})
            active = None
            continue
        if metadata and metadata.group(1).strip() in METADATA:
            key = METADATA[metadata.group(1).strip()]
            value = metadata.group(2).strip()
            if key == "taxonomy_ids":
                record[key] = parse_taxonomy(value)
            elif key == "exam_type":
                record[key] = parse_exam(value)
                if not record[key]:
                    record["warnings"].append(f"无法识别考试类型：{value}")
            elif key in {"year", "difficulty"} and value:
                try:
                    record[key] = int(value)
                except ValueError:
                    record["warnings"].append(f"{metadata.group(1).strip()}不是整数：{value}")
            else:
                record[key] = value
            active = key if key in {"stem", "explanation", "material"} else None
            continue
        heading = re.match(r"^#{1,6}\s+(.+)$", stripped)
        if heading:
            stripped = heading.group(1).strip()
        stripped = re.sub(r"^(?:第\s*\d+\s*题\s*[:：.、]?|\d+\s*[.、．)]\s*)", "", stripped).strip()
        if not stripped or re.fullmatch(r"[-—–_=+*#\s]{3,}", stripped):
            continue
        if active:
            record[active] = (record.get(active, "") + "\n" + stripped).strip()
        elif not record["options"]:
            stem_lines.append(stripped)
    if stem_lines:
        record["stem"] = (record.get("stem", "") + "\n" + "\n".join(stem_lines)).strip()
    heading_text = lines[0].strip()
    heading_text = re.sub(r"^#{1,6}\s+", "", heading_text)
    try:
        record["id"] = str(uuid.UUID(heading_text))
    except ValueError:
        record["id"] = None
    record["answer"] = normalize_answer(record.get("answer", ""))
    if not record.get("question_type"):
        record["question_type"] = "multiple" if len(record["answer"]) > 1 else "single"
    elif "多选" in record["question_type"]:
        record["question_type"] = "multiple"
    elif "判断" in record["question_type"]:
        record["question_type"] = "judgment"
    else:
        record["question_type"] = "single"
    record["origin"] = ORIGIN_ALIASES.get(record.get("origin"), "unknown")
    record["answer_type"] = record.get("answer_type") or "unknown"
    if record.get("primary_taxonomy_id") and record["primary_taxonomy_id"] not in record["taxonomy_ids"]:
        record["warnings"].append("主考点不在知识点列表中，已清除")
        record["primary_taxonomy_id"] = None
    if record.get("exam_type") == "other" and not record.get("exam_name"):
        record["warnings"].append("考试类型为其他，缺少具体考试名称")
    extract_markdown_assets(record)
    for field, label in (("stem", "题干"), ("options", "选项"), ("exam_type", "考试类型"), ("taxonomy_ids", "知识点")):
        value = record.get(field)
        if not value:
            record["warnings"].append(f"缺少{label}")
    return record


def normalize_markdown_text(text):
    blocks = split_documents(text)
    candidates = []
    for start, lines in blocks:
        candidate = parse_block(start, lines)
        if candidate.get("stem") or candidate["options"]:
            candidates.append(candidate)
    if not candidates:
        raise CoachError("未识别到题目。可尝试在题目前添加“## ”或“第 1 题”等明确边界")
    normalized = [record for record in candidates if not record["warnings"]]
    return normalized, candidates


def markdown_record(record):
    def image(asset):
        alt = asset.get("alt", "").replace("[", "(").replace("]", ")")
        return f"![{alt}]({asset['path']})"

    lines = [f"## {record['id'] or stable_id('markdown-question', json_text(record))}", f"题干: {record['stem']}"]
    for asset in record.get("assets", []):
        if asset.get("role", "stem") == "stem":
            lines.append(image(asset))
    if record.get("material"):
        lines.append(f"材料: {record['material']}")
        for asset in record.get("assets", []):
            if asset.get("role") == "material":
                lines.append(image(asset))
    for option in record["options"]:
        text = " ".join([option.get("text", ""), *(image(asset) for asset in option.get("assets", []))]).strip()
        lines.append(f"{option['key']}. {text}")
    lines.append(f"答案: {','.join(record['answer'])}")
    lines.append(f"解析: {record.get('explanation', '')}")
    for asset in record.get("explanation_assets", []):
        lines.append(image(asset))
    lines.append(f"考试: {record['exam_type']}")
    if record.get("exam_name"):
        lines.append(f"考试名称: {record['exam_name']}")
    if record.get("syllabus_version"):
        lines.append(f"考纲版本: {record['syllabus_version']}")
    lines.append(f"题型: {record['question_type']}")
    lines.append(f"答案性质: {record['answer_type']}")
    lines.append(f"答案版本: {record.get('answer_version', '1')}")
    lines.append(f"知识点: {','.join(record['taxonomy_ids'])}")
    if record.get("primary_taxonomy_id"):
        lines.append(f"主考点: {record['primary_taxonomy_id']}")
    lines.append(f"真实性: {record['origin']}")
    if record.get("year"):
        lines.append(f"年份: {record['year']}")
    if record.get("region"):
        lines.append(f"地区: {record['region']}")
    if record.get("difficulty"):
        lines.append(f"难度: {record['difficulty']}")
    return "\n".join(lines)


def normalize_markdown_file(input_path, output_dir):
    selected = Path(input_path).expanduser()
    if selected.is_symlink():
        raise CoachError("预处理源文件不能是符号链接")
    source = selected.resolve()
    if not source.is_file() or source.is_symlink():
        raise FileNotFoundError(f"Markdown 文件不存在：{source}")
    if source.suffix.lower() not in {".md", ".markdown", ".txt"}:
        raise CoachError("预处理仅支持 .md/.markdown/.txt 文件")
    if source.stat().st_size > MAX_MARKDOWN_BYTES:
        raise CoachError("单个 Markdown 文件不得超过 20 MB")
    output = Path(output_dir).expanduser().resolve()
    if output.exists():
        raise CoachError("预处理输出目录已存在，请选择新目录以保护已有文件")
    text = source.read_text(encoding="utf-8-sig")
    normalized, candidates = normalize_markdown_text(text)
    prepared = {}
    images = {}
    defaults = {
        "base_dir": str(source.parent), "import_root": str(source.parent),
        "source_name": source.name, "source_ref": str(source), "usage_note": "预处理保留的本地图片",
    }
    for record in normalized:
        copied = copy.deepcopy(record)
        try:
            for asset in iter_question_assets(copied):
                normalized_asset = normalize_assets([asset], defaults, role=asset.get("role", "stem"))[0]
                images[normalized_asset["ref"]] = Path(normalized_asset["path"]).read_bytes()
                asset.clear()
                asset.update({"path": normalized_asset["ref"], "alt": normalized_asset["alt"], "role": normalized_asset["role"]})
            prepared[record["source_line"]] = copied
        except (CoachError, OSError, ValueError, TypeError) as error:
            record["warnings"].append(f"配图校验失败：{error}")
    normalized = [prepared[record["source_line"]] for record in normalized if not record["warnings"]]
    output.mkdir(parents=True)
    for relative, data in images.items():
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    normalized_path = output / "normalized.md"
    candidates_path = output / "candidates.json"
    report_path = output / "report.json"
    atomic_write_text(normalized_path, "# 规则预处理结果，导入前仍需预览确认\n\n" + "\n\n".join(markdown_record(record) for record in normalized) + "\n")
    atomic_write_text(candidates_path, json.dumps({"source": str(source), "candidates": candidates}, ensure_ascii=False, indent=2) + "\n")
    report = {
        "ok": True, "source": str(source), "total": len(candidates), "ready": len(normalized),
        "needs_review": len(candidates) - len(normalized), "normalized_path": str(normalized_path),
        "candidates_path": str(candidates_path), "report_path": str(report_path),
        "warnings": [{"source_line": record["source_line"], "messages": record["warnings"]} for record in candidates if record["warnings"]],
        "original_unchanged": True,
    }
    atomic_write_text(report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    report["output_dir"] = str(output)
    return report
