import os
import re
import tempfile
import uuid
from pathlib import Path

from .util import CoachError, clean_text, sha256_bytes

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_ASSETS_PER_QUESTION = 20
MAX_ASSETS_PER_IMPORT = 1000
MAX_ASSET_TOTAL_BYTES = 50 * 1024 * 1024
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
IMAGE_MIMES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
ASSET_NAME = re.compile(r"^([0-9a-f]{64})(\.png|\.jpg|\.jpeg|\.gif|\.webp)$")


def detect_image(data):
    if not data:
        raise CoachError("图片文件为空")
    if len(data) > MAX_IMAGE_BYTES:
        raise CoachError("单张图片不得超过 10 MB")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", ".gif"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    raise CoachError("图片内容不是受支持的 PNG/JPEG/GIF/WebP；不支持 SVG")


def parse_asset_ref(value):
    if not isinstance(value, str):
        raise CoachError("图片 ref 必须是字符串")
    match = ASSET_NAME.fullmatch(Path(value).name)
    if not match or value not in {f"assets/{match.group(0)}", match.group(0)}:
        raise CoachError("图片 ref 必须是 assets/<64 位 SHA-256>.<图片扩展名>")
    digest, extension = match.groups()
    return digest, IMAGE_MIMES[extension], extension


def _source_path(value, defaults):
    if not isinstance(value, str) or not value.strip():
        raise CoachError("图片 path 必须是非空字符串")
    source = Path(value).expanduser()
    base = Path(defaults.get("base_dir") or Path.cwd()).expanduser().resolve()
    root_values = [base, *(defaults.get("asset_roots") or [defaults.get("import_root") or base])]
    roots = [Path(root_value).expanduser().resolve() for root_value in root_values]
    outside = False
    for root in roots:
        candidate = root / source if not source.is_absolute() else source
        if any(path.is_symlink() for path in (candidate, *candidate.parents)):
            raise CoachError(f"图片及其父目录不能是符号链接：{candidate}")
        resolved = candidate.resolve()
        if not defaults.get("allow_external_assets") and not any(resolved == allowed or allowed in resolved.parents for allowed in roots):
            outside = True
            continue
        if resolved.is_file():
            if resolved.suffix.lower() not in IMAGE_EXTENSIONS:
                raise CoachError(f"图片扩展名不受支持：{resolved.name}")
            return resolved
    if outside and not defaults.get("allow_external_assets"):
        raise CoachError(f"图片必须位于所选题库目录内：{value}")
    raise CoachError(f"图片不存在或不是普通文件：{value}")


def normalize_assets(value, defaults, role="stem"):
    if value is None:
        return []
    if not isinstance(value, list):
        raise CoachError("assets 必须是数组")
    normalized = []
    for item in value:
        if isinstance(item, str):
            item = {"path": item}
        if not isinstance(item, dict):
            raise CoachError("每项配图必须是路径字符串或对象")
        share_allowed = item.get("share_allowed", defaults.get("share_allowed", False))
        if not isinstance(share_allowed, bool):
            raise CoachError("图片 share_allowed 必须是布尔值")
        alt = clean_text(item.get("alt", ""), "图片替代文字", required=False, max_length=500) or ""
        item_role = item.get("role", role) if role != "option" else "option"
        if item_role not in {"stem", "material", "option", "explanation"}:
            raise CoachError("图片 role 仅支持 stem/material/option/explanation")
        if item.get("path"):
            source = _source_path(item["path"], defaults)
            data = source.read_bytes()
            mime, extension = detect_image(data)
            digest = sha256_bytes(data)
            result = {
                "ref": f"assets/{digest}{extension}", "sha256": digest, "mime": mime,
                "path": str(source), "_bytes": len(data),
            }
            default_ref = str(source)
        elif item.get("ref"):
            digest, mime, extension = parse_asset_ref(item["ref"])
            if item.get("sha256") and item["sha256"] != digest:
                raise CoachError("图片 sha256 与 ref 不一致")
            result = {"ref": f"assets/{digest}{extension}", "sha256": digest, "mime": mime}
            default_ref = defaults.get("source_ref")
        else:
            raise CoachError("配图必须提供 path 或受控 ref")
        result.update({
            "alt": alt, "role": item_role,
            "source_name": clean_text(item.get("source_name") or defaults.get("source_name"), "图片来源", max_length=500),
            "source_ref": clean_text(item.get("source_ref") or default_ref, "图片出处", max_length=2000),
            "license": clean_text(item.get("license") or defaults.get("license"), "图片许可", required=False, max_length=500),
            "share_allowed": share_allowed,
        })
        normalized.append(result)
    return normalized


def iter_question_assets(record):
    yield from record.get("assets", [])
    for option in record.get("options", []):
        yield from option.get("assets", [])
    yield from record.get("explanation_assets", [])
    for answer in record.get("answers", []):
        yield from answer.get("assets", [])


def validate_asset_budget(records):
    unique = {}
    for record in records:
        assets = list(iter_question_assets(record))
        if len(assets) > MAX_ASSETS_PER_QUESTION:
            raise CoachError(f"每道题最多包含 {MAX_ASSETS_PER_QUESTION} 张题干、材料和选项图片")
        for asset in assets:
            unique[asset["sha256"]] = max(unique.get(asset["sha256"], 0), asset.get("_bytes", 0))
    if len(unique) > MAX_ASSETS_PER_IMPORT:
        raise CoachError(f"单次最多导入 {MAX_ASSETS_PER_IMPORT} 张不同图片")
    if sum(unique.values()) > MAX_ASSET_TOTAL_BYTES:
        raise CoachError("单次导入的不同图片总大小不得超过 50 MB")


def store_asset_bytes(data_dir, data, written_assets=None, extension_override=None):
    mime, extension = detect_image(data)
    if extension_override is not None:
        if extension_override not in IMAGE_EXTENSIONS or IMAGE_MIMES[extension_override] != mime:
            raise CoachError("图片扩展名与真实格式不一致")
        extension = extension_override
    digest = sha256_bytes(data)
    target = Path(data_dir) / "assets" / "objects" / f"{digest}{extension}"
    target.parent.mkdir(parents=True, exist_ok=True)

    def validate_target():
        if target.is_symlink() or not target.is_file() or sha256_bytes(target.read_bytes()) != digest:
            raise CoachError(f"受控图片资源已损坏：{target.name}")

    created = False
    if target.exists():
        validate_target()
    else:
        handle, temporary = tempfile.mkstemp(prefix=f".{digest}.", dir=target.parent)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, target)
            except FileExistsError:
                validate_target()
            else:
                created = True
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
    if created and written_assets is not None:
        written_assets.append(target)
    return f"assets/{digest}{extension}", target, mime


def materialize_question_assets(record, data_dir, written_assets):
    for asset in iter_question_assets(record):
        if asset.get("path"):
            source = Path(asset["path"])
            data = source.read_bytes()
            if sha256_bytes(data) != asset["sha256"]:
                raise CoachError(f"图片在预览后已变化，请重新预览：{source}")
            ref, _, mime = store_asset_bytes(data_dir, data, written_assets)
            asset["ref"] = ref
            asset["mime"] = mime
            asset.pop("path", None)
            asset.pop("_bytes", None)
        else:
            read_managed_asset(data_dir, asset["ref"])
    return record


def preserve_assets_on_rollback(written_assets):
    written_assets.clear()


def _managed_path(data_dir, ref):
    digest, _, extension = parse_asset_ref(ref)
    root = Path(data_dir) / "assets"
    direct = root / "objects" / f"{digest}{extension}"
    if direct.is_file() and not direct.is_symlink():
        return direct
    if (root / "objects").exists() and direct.exists():
        raise CoachError("受控图片不能是符号链接")
    legacy_root = root
    if legacy_root.is_dir():
        for directory in legacy_root.iterdir():
            if not directory.is_dir() or directory.is_symlink() or directory.name == "objects":
                continue
            try:
                uuid.UUID(directory.name)
            except ValueError:
                continue
            candidate = directory / f"{digest}{extension}"
            if candidate.is_file() and not candidate.is_symlink():
                return candidate
    raise FileNotFoundError(f"受控图片不存在：{digest}{extension}")


def read_managed_asset(data_dir, ref):
    path = _managed_path(data_dir, ref)
    data = path.read_bytes()
    digest, _, _ = parse_asset_ref(ref)
    if sha256_bytes(data) != digest:
        raise CoachError("图片内容与 SHA-256 引用不一致")
    mime, _ = detect_image(data)
    return data, mime


def read_export_asset(data_dir, asset):
    if asset.get("ref"):
        return read_managed_asset(data_dir, asset["ref"])
    source = Path(asset.get("path", "")).expanduser()
    if source.is_symlink() or not source.is_file() or source.suffix.lower() not in IMAGE_EXTENSIONS:
        raise CoachError(f"配图文件不存在、格式不支持或为符号链接：{source}")
    data = source.read_bytes()
    mime, _ = detect_image(data)
    return data, mime


def validate_pack_image(relative, data):
    digest, _, extension = parse_asset_ref(relative)
    if sha256_bytes(data) != digest:
        raise CoachError(f"知识包图片文件名与内容 SHA-256 不一致：{relative}")
    mime, actual_extension = detect_image(data)
    if IMAGE_MIMES[extension] != mime or IMAGE_MIMES[actual_extension] != mime:
        raise CoachError(f"知识包图片扩展名与真实格式不一致：{relative}")
