import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path


class CoachError(ValueError):
    pass


EXAM_TYPES = {
    "national": "国考",
    "provincial": "省考",
    "xuanxiao": "选调生",
    "linxuan": "公务员遴选",
    "public_institution": "事业单位",
    "other": "其他",
}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id():
    return str(uuid.uuid4())


def stable_id(kind, value):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"gk-coach:{kind}:{value}"))


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def json_value(value, default=None):
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def sha256_text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def normalize_stem(value):
    return re.sub(r"\s+", "", value or "").casefold()


def tokens_match(supplied, expected):
    if not isinstance(supplied, str) or not isinstance(expected, str):
        return False
    return secrets.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def asset_fingerprint(assets):
    return [{
        "id": asset.get("sha256") or asset.get("ref") or asset.get("path") or json_text(asset),
        "role": asset.get("role", "stem"),
    } for asset in assets or []]


def question_hash(record):
    material = record.get("material") or ""
    exam_type = record.get("exam_type", "national")
    exam_name = record.get("exam_name") or EXAM_TYPES[exam_type]
    options = []
    for item in record.get("options", []):
        option = {"key": str(item.get("key", "")).upper(), "text": normalize_stem(item.get("text", ""))}
        if item.get("assets"):
            option["assets"] = asset_fingerprint(item["assets"])
        options.append(option)
    payload = {
        "stem": normalize_stem(record.get("stem", "")),
        "options": options,
        "question_type": record.get("question_type", "single"),
        "exam_type": exam_type,
        "exam_name": exam_name,
        "material": normalize_stem(material),
    }
    if record.get("assets"):
        payload["assets"] = asset_fingerprint(record["assets"])
    return sha256_text(json_text(payload))


def default_data_dir():
    override = os.environ.get("GK_COACH_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return root / "gk-coach"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "gk-coach"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "gk-coach"


def atomic_write_text(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def require_bool(value, name):
    if not isinstance(value, bool):
        raise CoachError(f"{name} 必须是布尔值")
    return value


def require_list(value, name):
    if not isinstance(value, list):
        raise CoachError(f"{name} 必须是数组")
    return value


def clean_text(value, name, required=True, max_length=20000):
    if value is None and not required:
        return None
    if not isinstance(value, str) or (required and not value.strip()):
        raise CoachError(f"{name} 必须是非空字符串" if required else f"{name} 必须是字符串")
    value = value.strip()
    if len(value) > max_length:
        raise CoachError(f"{name} 超过 {max_length} 字符限制")
    return value


def positive_int(value, name, minimum=0, maximum=1000000):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise CoachError(f"{name} 必须是 {minimum}..{maximum} 的整数")
    return value
