import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from gk_coach.markdown_normalizer import normalize_markdown_file


def main():
    parser = argparse.ArgumentParser(description="将常见 Markdown 题目格式归一化为 gk-coach 候选题库")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    arguments = parser.parse_args()
    report = normalize_markdown_file(arguments.input, arguments.output_dir)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
