import base64
import binascii
import re
from collections import Counter
from pathlib import Path

from .assets import detect_image, normalize_assets
from .questions import read_records
from .util import CoachError, sha256_bytes

MARKDOWN_IMAGE = re.compile(r"!\[([^\]]*)\]\((<[^>]+>|[^)]+)\)")
MAX_TASK_IMAGES = 1000
MAX_TASK_IMAGE_BYTES = 50 * 1024 * 1024


def prepare_markdown_assets(source_path, text, task_dir, import_root=None, source_name=None, source_ref=None, source_id=None):
    source = Path(source_path).resolve()
    task_dir = Path(task_dir)
    defaults = {
        "base_dir": str(source.parent), "import_root": import_root or str(source.parent),
        "source_name": source_name or source.name, "source_ref": source_ref or str(source),
    }
    inventory = []
    unique = {}

    def replace(match):
        alt = match.group(1).strip()
        raw_path = match.group(2).strip()
        if raw_path.startswith("<") and raw_path.endswith(">"):
            raw_path = raw_path[1:-1].strip()
        source_line = text.count("\n", 0, match.start()) + 1
        if raw_path.startswith("data:image/"):
            header, separator, payload = raw_path.partition(";base64,")
            declared_mime = header[5:]
            if not separator or not payload:
                raise CoachError(f"第 {source_line} 行内嵌图片不是有效的 Base64 Data URI")
            try:
                data = base64.b64decode("".join(payload.split()), validate=True)
            except (binascii.Error, ValueError) as error:
                raise CoachError(f"第 {source_line} 行内嵌图片 Base64 解码失败") from error
            mime, extension = detect_image(data)
            if declared_mime != mime:
                raise CoachError(f"第 {source_line} 行内嵌图片声明类型 {declared_mime} 与真实类型 {mime} 不一致")
            original = "inline_base64"
            digest = sha256_bytes(data)
        else:
            normalized = normalize_assets([{"path": raw_path, "alt": alt}], defaults)[0]
            data = Path(normalized["path"]).read_bytes()
            mime, extension = detect_image(data)
            original = raw_path
            digest = normalized["sha256"]
        if len(inventory) >= MAX_TASK_IMAGES:
            raise CoachError(f"单个转换任务最多包含 {MAX_TASK_IMAGES} 处图片引用")
        if digest not in unique:
            unique[digest] = len(data)
            if sum(unique.values()) > MAX_TASK_IMAGE_BYTES:
                raise CoachError("单个转换任务的不同图片总大小不得超过 50 MB")
        ref = f"assets/{digest}{extension}"
        target = task_dir / ref
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.read_bytes() != data:
            raise CoachError(f"任务图片哈希冲突：{ref}")
        target.write_bytes(data)
        item = {
            "source_line": source_line, "alt": alt, "original": original,
            "ref": ref, "sha256": digest, "mime": mime, "bytes": len(data),
        }
        if source_id is not None:
            item["source_id"] = source_id
        inventory.append(item)
        return f"![{alt}]({ref})"

    processed = MARKDOWN_IMAGE.sub(replace, text)
    return processed, inventory


def structured_field(record, key, allow_dict=False):
    value = record.get(key, [])
    if allow_dict and isinstance(value, dict):
        return list(value.values())
    if not isinstance(value, list):
        raise ValueError(f"结构化字段 {key} 必须是数组" + ("或对象" if allow_dict else ""))
    return value


def structured_assets(record):
    for asset in structured_field(record, "assets"):
        yield asset, asset.get("role", "stem") if isinstance(asset, dict) else "stem"
    for option in structured_field(record, "options", allow_dict=True):
        if isinstance(option, dict):
            for asset in structured_field(option, "assets"):
                yield asset, "option"
    for asset in structured_field(record, "explanation_assets"):
        yield asset, "explanation"
    for answer in structured_field(record, "answers"):
        if isinstance(answer, dict):
            assets = answer.get("assets", answer.get("explanation_assets", []))
            if not isinstance(assets, list):
                raise ValueError("答案图片字段必须是数组")
            for asset in assets:
                yield asset, "explanation"


def prepare_structured_assets(source_path, text, task_dir, format_name, import_root=None, source_name=None, source_ref=None, source_id=None):
    source = Path(source_path).resolve()
    try:
        records = read_records(source, format_name)
    except (CoachError, ValueError, TypeError, FileNotFoundError):
        return None
    defaults = {
        "base_dir": str(source.parent), "import_root": import_root or str(source.parent),
        "source_name": source_name or source.name, "source_ref": source_ref or str(source),
    }
    inventory = []
    unique = {}
    for record_index, record in enumerate(records, 1):
        if not isinstance(record, dict):
            continue
        try:
            pending_assets = list(structured_assets(record))
        except (TypeError, ValueError):
            return None
        for raw_asset, inherited_role in pending_assets:
            if isinstance(raw_asset, str):
                raw_asset = {"path": raw_asset}
            if not isinstance(raw_asset, dict) or not raw_asset.get("path"):
                continue
            try:
                normalized = normalize_assets([raw_asset], defaults, role=inherited_role)[0]
                data = Path(normalized["path"]).read_bytes()
                mime, extension = detect_image(data)
            except (CoachError, ValueError, TypeError, OSError):
                return None
            digest = normalized["sha256"]
            if len(inventory) >= MAX_TASK_IMAGES:
                raise CoachError(f"单个转换任务最多包含 {MAX_TASK_IMAGES} 处图片引用")
            if digest not in unique:
                unique[digest] = len(data)
                if sum(unique.values()) > MAX_TASK_IMAGE_BYTES:
                    raise CoachError("单个转换任务的不同图片总大小不得超过 50 MB")
            ref = f"assets/{digest}{extension}"
            target = task_dir / ref
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists() and target.read_bytes() != data:
                    raise CoachError(f"任务图片哈希冲突：{ref}")
                target.write_bytes(data)
            except (CoachError, OSError):
                return None
            original = str(raw_asset["path"])
            original_position = text.find(original)
            item = {
                "source_line": text.count("\n", 0, original_position) + 1 if original_position >= 0 else None,
                "record_index": record_index, "role": normalized["role"],
                "alt": normalized["alt"], "original": original, "ref": ref,
                "sha256": digest, "mime": mime, "bytes": len(data),
            }
            if source_id is not None:
                item["source_id"] = source_id
            inventory.append(item)
    return inventory


def required_asset_counts(inventory):
    return dict(Counter(item["sha256"] for item in inventory))
