import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from gk_coach.packs import read_pack


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "examples" / "public-pack"
    loaded = read_pack(path)
    if loaded["issues"] or loaded["unrecognized"]:
        raise SystemExit(json.dumps({"ok": False, "issues": loaded["issues"], "unrecognized": loaded["unrecognized"]}, ensure_ascii=False))
    print(json.dumps({"ok": True, "pack_id": loaded["manifest"]["id"], "cards": len(loaded["cards"]), "questions": len(loaded["questions"]), "taxonomy": len(loaded["taxonomy"]), "checksums": "ok"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
