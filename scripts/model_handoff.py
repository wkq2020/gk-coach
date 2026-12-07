import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from gk_coach.model_tasks import ModelTaskStore, TASK_ID_PATTERN


def main():
    parser = argparse.ArgumentParser(description="查看、领取或完成可复用模型任务包")
    parser.add_argument("action", choices=["show", "claim", "complete"])
    parser.add_argument("--task-dir", required=True, type=Path)
    arguments = parser.parse_args()
    directory = arguments.task_dir.expanduser().resolve()
    if directory.parent.name != "model-tasks" or not TASK_ID_PATTERN.fullmatch(directory.name):
        raise SystemExit("任务目录必须是 <数据目录>/model-tasks/<有效任务 ID>")
    store = ModelTaskStore(directory.parent.parent)
    if arguments.action == "show":
        result = store.get(directory.name)
    elif arguments.action == "claim":
        result = store.claim(directory.name)
    else:
        result = store.complete(directory.name)
    ascii_only = (sys.stdout.encoding or "").lower() not in {"utf-8", "utf8", "utf-8-sig", "cp65001"}
    print(json.dumps(result, ensure_ascii=ascii_only))


if __name__ == "__main__":
    main()
