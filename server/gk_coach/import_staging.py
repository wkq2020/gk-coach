import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path, PurePosixPath

from .util import CoachError, atomic_write_text, new_id, utc_now

DIRECT_SUFFIXES = {".json", ".jsonl", ".csv", ".md"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
DOCUMENT_SUFFIXES = {".doc", ".docx", ".pdf"}
WINDOWS_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {f"{prefix}{number}" for prefix in ("COM", "LPT") for number in "123456789¹²³"}
MAX_STAGING_BYTES = 50 * 1024 * 1024
MAX_STAGING_FILES = 1100
STAGING_ID_PATTERN = re.compile(r"^[0-9a-fA-F-]{36}$")
STAGING_LOCK = threading.Lock()


def validate_staged_relative_path(value):
    if not isinstance(value, str) or not value or len(value) > 500 or "\\" in value or ":" in value or "\x00" in value:
        raise CoachError("拖入文件包含无效路径")
    path = PurePosixPath(value)
    if path.is_absolute() or value != path.as_posix() or any(part in {"", ".", ".."} for part in path.parts):
        raise CoachError(f"拖入文件路径不安全：{value}")
    for part in path.parts:
        if part != part.rstrip(" .") or any(ord(character) < 32 or character in '<>"|?*' for character in part) or part.split(".", 1)[0].rstrip(" ").upper() in WINDOWS_RESERVED_NAMES:
            raise CoachError(f"拖入文件包含 Windows 保留名称或无效字符：{value}")
    return path.as_posix()


class ImportStaging:
    def __init__(self, data_dir):
        self.root = Path(data_dir).resolve() / "import-staging"
        self.root.mkdir(parents=True, exist_ok=True)

    def batch_dir(self, batch_id):
        if not isinstance(batch_id, str) or not STAGING_ID_PATTERN.fullmatch(batch_id):
            raise CoachError("暂存批次 ID 无效")
        try:
            uuid.UUID(batch_id)
        except ValueError as error:
            raise CoachError("暂存批次 ID 无效") from error
        directory = (self.root / batch_id).resolve()
        if self.root not in directory.parents:
            raise CoachError("暂存路径越界")
        return directory

    def _manifest_path(self, batch_id):
        return self.batch_dir(batch_id) / "session.json"

    def _load(self, batch_id):
        path = self._manifest_path(batch_id)
        if not path.is_file() or path.is_symlink():
            raise CoachError("拖拽暂存批次不存在或已清理")
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or value.get("id") != batch_id or value.get("kind") not in {"files", "folder", "document"}:
            raise CoachError("拖拽暂存批次信息损坏")
        if not isinstance(value.get("files"), list) or not isinstance(value.get("total_bytes"), int):
            raise CoachError("拖拽暂存批次信息损坏")
        return value

    def _write(self, batch_id, manifest):
        manifest["updated_at"] = utc_now()
        atomic_write_text(self._manifest_path(batch_id), json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    def start(self, kind):
        if kind not in {"files", "folder", "document"}:
            raise CoachError("拖拽类型仅支持 files、folder 或 document")
        batch_id = new_id()
        content = self.batch_dir(batch_id) / "content"
        content.mkdir(parents=True)
        manifest = {
            "id": batch_id, "kind": kind, "created_at": utc_now(), "updated_at": utc_now(),
            "completed": False, "total_bytes": 0, "files": [],
        }
        self._write(batch_id, manifest)
        return {"ok": True, "batch_id": batch_id, "kind": kind}

    def add_file(self, batch_id, relative_path, stream, length):
        relative = validate_staged_relative_path(relative_path)
        if isinstance(length, bool) or not isinstance(length, int) or length < 0 or length > MAX_STAGING_BYTES:
            raise CoachError("单个拖入文件不能超过 50 MB")
        with STAGING_LOCK:
            manifest = self._load(batch_id)
            if manifest["completed"]:
                raise CoachError("该拖拽批次已完成，不能继续添加文件")
            kind = manifest["kind"]
            suffix = Path(relative).suffix.lower()
            if kind == "document":
                if manifest["files"] or len(PurePosixPath(relative).parts) != 1 or suffix not in DOCUMENT_SUFFIXES:
                    raise CoachError("文档拖拽批次只允许一个 DOC/DOCX/PDF 文件")
            else:
                if suffix not in DIRECT_SUFFIXES | IMAGE_SUFFIXES:
                    raise CoachError(f"不允许暂存该文件类型：{relative}")
                if kind == "files" and len(PurePosixPath(relative).parts) != 1:
                    raise CoachError("多文件拖放不能包含目录路径")
            if len(manifest["files"]) >= MAX_STAGING_FILES or manifest["total_bytes"] + length > MAX_STAGING_BYTES:
                raise CoachError("拖入内容最多 1100 个文件、总计 50 MB")
            if any(item.get("path", "").casefold() == relative.casefold() for item in manifest["files"]):
                raise CoachError(f"拖入内容包含重名文件：{relative}")
            content = self.batch_dir(batch_id) / "content"
            target = content.joinpath(*PurePosixPath(relative).parts)
            resolved = target.resolve()
            if content not in resolved.parents or any(path.is_symlink() for path in (target, *target.parents)):
                raise CoachError("拖入文件不能越出暂存目录或使用符号链接")
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise CoachError(f"暂存文件已存在：{relative}")
            handle, temporary = tempfile.mkstemp(prefix=".upload-", dir=target.parent)
            created = False
            digest = hashlib.sha256()
            remaining = length
            try:
                with os.fdopen(handle, "wb") as output:
                    while remaining:
                        data = stream.read(min(1024 * 1024, remaining))
                        if not data:
                            raise CoachError("拖入文件内容不完整，请重试")
                        output.write(data)
                        digest.update(data)
                        remaining -= len(data)
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, target)
                created = True
                record = {"path": relative, "bytes": length, "sha256": digest.hexdigest()}
                manifest["files"].append(record)
                manifest["total_bytes"] += length
                self._write(batch_id, manifest)
                return {"ok": True, "batch_id": batch_id, "file": record, "total_bytes": manifest["total_bytes"]}
            except BaseException:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
                if created:
                    try:
                        target.unlink()
                    except OSError:
                        pass
                raise

    def complete(self, batch_id):
        with STAGING_LOCK:
            manifest = self._load(batch_id)
            files = manifest["files"]
            if not files:
                raise CoachError("拖入内容没有可导入文件")
            if manifest["kind"] != "document" and not any(Path(item["path"]).suffix.lower() in DIRECT_SUFFIXES for item in files):
                raise CoachError("拖入内容没有 JSON、JSONL、CSV 或 Markdown 题库")
            manifest["completed"] = True
            self._write(batch_id, manifest)
            content = self.batch_dir(batch_id) / "content"
            reference_kind = "file" if manifest["kind"] == "files" else manifest["kind"]
            references = {
                str(content.joinpath(*PurePosixPath(item["path"]).parts).resolve()): f"drop:{reference_kind}:{item['path']}"
                for item in files
            }
            if manifest["kind"] == "document":
                source = content / files[0]["path"]
                arguments = {"path": str(source.resolve()), "source_ref": references[str(source.resolve())]}
            else:
                arguments = {"path": str(content.resolve()), "source_ref_map": references}
            return {
                "ok": True, "batch_id": batch_id, "kind": manifest["kind"],
                "files": [item["path"] for item in files], "total_bytes": manifest["total_bytes"],
                "arguments": arguments,
            }

    def discard(self, batch_id):
        with STAGING_LOCK:
            directory = self.batch_dir(batch_id)
            if directory.exists():
                shutil.rmtree(directory)
            return {"ok": True, "batch_id": batch_id, "discarded": True}


def cleanup_stale_imports(data_dir, max_age_seconds=86400):
    staging = ImportStaging(data_dir)
    removed = 0
    deadline = time.time() - max_age_seconds
    with STAGING_LOCK:
        for directory in staging.root.iterdir():
            if not directory.is_dir() or not STAGING_ID_PATTERN.fullmatch(directory.name):
                continue
            marker = directory / "session.json"
            try:
                timestamp = marker.stat().st_mtime if marker.exists() else directory.stat().st_mtime
            except OSError:
                continue
            if timestamp < deadline:
                shutil.rmtree(directory, ignore_errors=True)
                removed += 1
    return removed
