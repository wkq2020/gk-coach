import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    manifest = json.loads((ROOT / "kimi.plugin.json").read_text(encoding="utf-8"))
    version = manifest["version"]
    output = ROOT / "dist" / f"gk-coach-{version}.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    files = [ROOT / name for name in ("kimi.plugin.json", "SYSTEM.md", "README.md", "PROJECT_OVERVIEW.md", "LICENSE", "NOTICE", "THIRD_PARTY_LICENSES.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "pyproject.toml")]
    for directory in ("server", "commands", "skills", "examples", "docs", "web", "scripts"):
        files.extend(path for path in (ROOT / directory).rglob("*") if path.is_file() and "__pycache__" not in path.parts and path.suffix not in {".pyc", ".db", ".zip"})
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path, path.relative_to(ROOT).as_posix())
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    checksum = output.with_suffix(output.suffix + ".sha256")
    checksum.write_text(f"{digest}  {output.name}\n", encoding="utf-8", newline="\n")
    print(json.dumps({"zip": str(output), "sha256": digest, "files": len(files)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
