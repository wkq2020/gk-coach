import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from gk_coach.service import Service


def question(index, taxonomy="data.analysis", answer="A", **overrides):
    record = {
        "stem": f"原创资料分析样例题 {index}：某量同比增长 10%，下列判断哪项正确？",
        "options": [{"key": "A", "text": "按公式计算"}, {"key": "B", "text": "直接相减"}, {"key": "C", "text": "无法判断"}, {"key": "D", "text": "反向计算"}],
        "question_type": "single",
        "exam_type": "national",
        "year": 2026,
        "region": "全国",
        "difficulty": 2,
        "origin": "simulated",
        "taxonomy_ids": [taxonomy],
        "primary_taxonomy_id": taxonomy,
        "answer": answer,
        "answer_type": "official",
        "answer_version": "v1",
        "explanation": "本项目原创样例，仅用于验证计算流程。",
        "credibility_note": "原创模拟题，不冒充真题或官方考试答案",
    }
    record.update(overrides)
    return record


def import_questions(service, directory, records, name="questions.json", **overrides):
    path = Path(directory) / name
    path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    arguments = {
        "path": str(path), "format": "json", "source_name": "gk-coach 原创测试题",
        "source_ref": str(path), "usage_note": "原创测试内容，可用于自动化测试",
        "license": "CC-BY-4.0", "allow_redistribution": True,
    }
    arguments.update(overrides)
    return confirm_import(service, arguments)


def confirm_import(service, arguments):
    preview = service.preview_question_import(arguments)
    return service.import_questions({**arguments, "preview_token": preview["preview_token"], "confirmed": True})


def answer_mock(service, mock_id, items, answers):
    for item, answer in zip(items, answers):
        result = service.submit_answer({
            "mock_id": mock_id, "question_id": item["id"], "answer": [answer],
            "duration_seconds": 60, "confidence": 3, "error_cause": "knowledge" if answer != "A" else None,
        })
        assert result["saved"]
