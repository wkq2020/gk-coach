import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from gk_coach.knowledge import card_hash
from gk_coach.packs import yaml_frontmatter
from gk_coach.questions import question_hash
from gk_coach.util import json_text, sha256_bytes


PACK = ROOT / "examples" / "public-pack"
CARD_ID = "22222222-2222-4222-8222-222222222222"
PACK_ID = "11111111-1111-4111-8111-111111111111"


def question(identifier, number, initial, rate, final):
    assert round(initial * (1 + rate / 100), 2) == final
    return {
        "id": identifier,
        "stem": f"【原创模拟题 {number}】某示例指标基期为 {initial} 亿元，本期增长 {rate}%，本期是多少亿元？",
        "options": [{"key": "A", "text": str(final)}, {"key": "B", "text": str(initial + rate)}, {"key": "C", "text": str(initial)}, {"key": "D", "text": str(round(initial * rate / 100, 2))}],
        "question_type": "single", "exam_type": "national", "year": 2026, "region": "全国",
        "difficulty": 1, "origin": "simulated", "taxonomy_ids": ["xingce.data.growth"],
        "primary_taxonomy_id": "xingce.data.growth", "assets": [],
        "usage_note": "AI 辅助生成的原创模拟内容，仅用于软件验证；待独立人工复核",
        "license": "CC-BY-4.0", "share_allowed": True,
        "answers": [{
            "answer": ["A"], "explanation": f"本期量 = 基期量 ×（1 + 增长率）= {initial} × {1 + rate / 100} = {final}。",
            "answer_type": "ai", "version": "1", "credibility_note": "原创模拟题的 AI 答案，算术由生成脚本断言验证，尚待独立人工复核",
            "source_name": "gk-coach 示例生成脚本", "source_ref": "scripts/generate_example_pack.py",
        }],
        "sources": [{"name": "gk-coach 示例生成脚本", "ref": "scripts/generate_example_pack.py", "usage_note": "原创模拟内容，可按 CC BY 4.0 分享，须保留 AI 与复核状态说明", "license": "CC-BY-4.0"}],
    }


def main():
    (PACK / "knowledge").mkdir(parents=True, exist_ok=True)
    (PACK / "questions").mkdir(parents=True, exist_ok=True)
    (PACK / "taxonomy").mkdir(parents=True, exist_ok=True)
    card = {
        "id": CARD_ID, "concept": "已知基期量与增长率求本期量", "content": "本期量 = 基期量 ×（1 + 增长率）。增长率用百分数时先除以 100。",
        "pitfalls": "不要把增长率直接当作增长量；减少时增长率为负。", "source_name": "gk-coach 示例生成脚本",
        "source_ref": "scripts/generate_example_pack.py", "author": "gk-coach contributors（AI 辅助，待独立人工复核）",
        "license": "CC-BY-4.0", "taxonomy_ids": ["xingce.data.growth"], "question_ids": [],
        "personal_notes": [], "origin_id": CARD_ID,
    }
    card["content_hash"] = card_hash(card)
    questions = [
        question("33333333-3333-4333-8333-333333333331", 1, 200, 10, 220),
        question("33333333-3333-4333-8333-333333333332", 2, 500, 8, 540),
    ]
    for item in questions:
        item["content_hash"] = question_hash(item)
        card["question_ids"].append(item["id"])
    card["content_hash"] = card_hash(card)
    files = {}
    metadata = {key: card[key] for key in ("id", "concept", "pitfalls", "source_name", "source_ref", "author", "license", "taxonomy_ids", "question_ids", "origin_id", "content_hash", "personal_notes")}
    files["knowledge/" + CARD_ID + ".md"] = (yaml_frontmatter(metadata) + card["content"]).encode("utf-8")
    files["questions/questions.jsonl"] = ("\n".join(json_text(item) for item in questions) + "\n").encode("utf-8")
    taxonomy = [
        {"id": "xingce.data", "version": "2026.1", "parent_id": None, "name": "资料分析", "module": "行测", "aliases": ["资料"], "source": "gk-coach 原创基础分类；按目标年份考纲复核", "license": "CC-BY-4.0", "revision": 1},
        {"id": "xingce.data.growth", "version": "2026.1", "parent_id": "xingce.data", "name": "增长量与增长率", "module": "行测", "aliases": ["增长率", "基期量"], "source": "gk-coach 原创基础分类；按目标年份考纲复核", "license": "CC-BY-4.0", "revision": 1},
    ]
    files["taxonomy/tree.json"] = (json.dumps({"taxonomy": taxonomy}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    manifest = {
        "format_version": "1.0", "id": PACK_ID, "name": "资料分析增长率格式示例", "version": "1.0.0",
        "author": "gk-coach contributors", "language": "zh-CN", "license": "CC-BY-4.0",
        "min_plugin_version": "0.1.0", "created_at": "2026-12-02T00:00:00+00:00", "dependencies": [],
        "contents": {"knowledge_cards": 1, "questions": 2, "taxonomy": 2, "assets": 0},
        "privacy": "不含任何私人学习数据", "integrity": "checksums.json 仅验证完整性，不是数字签名",
        "review_status": "AI 辅助原创模拟内容；算术经脚本断言验证，尚待独立人工复核",
    }
    files["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    files["SOURCES.md"] = ("# 来源清单\n\n全部卡片和题目由 `scripts/generate_example_pack.py` 为本项目生成，无第三方题目或配图。\n\n内容属于模拟题，不是真题；答案性质为 `ai`。算术由脚本断言验证，尚待独立人工复核。\n").encode("utf-8")
    files["LICENSE"] = ("本包原创卡片、模拟题和解析采用 Creative Commons Attribution 4.0 International（CC BY 4.0）。\n\n许可全文：https://creativecommons.org/licenses/by/4.0/legalcode\n署名：gk-coach contributors。\n分享时必须保留模拟题、AI 答案和复核状态说明。本包没有第三方内容。\n").encode("utf-8")
    files["checksums.json"] = (json.dumps({"algorithm": "sha256", "files": {path: sha256_bytes(data) for path, data in sorted(files.items())}}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    for path, data in files.items():
        target = PACK / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    print(json.dumps({"pack": str(PACK), "files": len(files)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
