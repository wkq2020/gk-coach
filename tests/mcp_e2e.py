import asyncio
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parents[1]


def parameters(data_dir):
    env = dict(os.environ)
    env["GK_COACH_DATA_DIR"] = str(data_dir)
    env["PYTHONUTF8"] = "1"
    return StdioServerParameters(command=sys.executable, args=[str(ROOT / "server" / "main.py")], env=env)


async def call(session, name, arguments=None):
    result = await session.call_tool(name, arguments or {})
    if result.isError:
        raise AssertionError(f"{name} failed: {result.structuredContent}")
    assert result.structuredContent is not None, name
    return result.structuredContent


async def first_process(data_dir, export_dir, backup_path):
    async with stdio_client(parameters(data_dir)) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            pack = ROOT / "examples" / "public-pack"
            preview = await call(session, "preview_knowledge_pack_import", {"path": str(pack)})
            assert preview["counts"]["new"] == 3
            imported = await call(session, "import_knowledge_pack", {"path": str(pack), "preview_token": preview["preview_token"], "confirmed": True})
            assert imported["results"]["questions"] == 2
            questions = await call(session, "search_questions", {"taxonomy_id": "xingce.data.growth"})
            assert questions["total"] == 2
            assert all(item["origin"] == "simulated" and item["answer_status"] == "ai_only" for item in questions["questions"])
            started = await call(session, "start_mock", {"count": 2, "time_limit_seconds": 900, "taxonomy_id": "xingce.data.growth"})
            assert started["actual_count"] == 2
            assert started["selection"]["selected_unseen"] == 2
            assert all("answers" not in item and "reference_answer" not in item for item in started["items"])
            for item in started["items"]:
                await call(session, "submit_answer", {"mock_id": started["mock_id"], "question_id": item["id"], "answer": ["A"], "duration_seconds": 45, "confidence": 4})
            finished = await call(session, "finish_mock", {"mock_id": started["mock_id"]})
            assert finished["score"] == 100
            assert finished["items"][0]["reference_answer"]["answer_type"] == "ai"
            favorite_id = finished["items"][0]["id"]
            favorite = await call(session, "set_question_favorite", {"question_id": favorite_id, "favorite": True})
            assert favorite["total"] == 1
            favorite_list = await call(session, "list_favorite_questions", {})
            assert favorite_list["total"] == 1
            assert favorite_list["questions"][0]["latest_attempt"]["confidence"] == 4
            favorite_mock = await call(session, "start_mock", {"favorite_only": True, "count": 1, "time_limit_seconds": 900, "avoid_recent": 0, "allow_repeat": True})
            assert favorite_mock["items"][0]["id"] == favorite_id
            await call(session, "submit_answer", {"mock_id": favorite_mock["mock_id"], "question_id": favorite_id, "answer": ["A"], "duration_seconds": 30, "confidence": 4})
            assert (await call(session, "finish_mock", {"mock_id": favorite_mock["mock_id"]}))["score"] == 100
            generation = await call(session, "create_question_generation_task", {
                "content": "2023年某指标为100。\n2024年该指标为120。", "mode": "data_analysis",
                "question_count": 1, "difficulty": "hard", "source_name": "MCP 原创统计资料", "usage_note": "原创协议验收", "confirmed": True,
            })
            assert generation["kind"] == "question_generation"
            assert generation["generation_mode"] == "data_analysis"
            assert generation["difficulty"] == "hard"
            assert generation["backend_model_api_calls"] == 0
            daily = await call(session, "create_daily_practice_task", {"practice_type": "main_idea", "minutes": 10, "difficulty": "hard", "topic": "主旨概括", "confirmed": True})
            assert daily["kind"] == "daily_practice"
            assert daily["practice_type"] == "main_idea"
            assert daily["difficulty"] == "hard"
            assert daily["recent_activity_count"] == 0
            assert daily["interaction_mode"] == "one_activity_then_wait"
            history = await call(session, "list_daily_practice_history", {"practice_type": "main_idea"})
            assert history["total"] == 0 and history["raw_answers_included"] is False
            report = await call(session, "get_weakness_report", {"create_plan": False})
            assert report["top_weaknesses"] == []
            assert report["knowledge_points"][0]["classification"] == "insufficient"
            cards = await call(session, "search_knowledge", {"taxonomy_id": "xingce.data.growth"})
            card_id = cards["cards"][0]["id"]
            await call(session, "save_private_note", {"card_id": card_id, "body": "MCP_PRIVATE_NOTE_NEVER_PUBLIC"})
            await call(session, "submit_review", {"card_id": card_id, "rating": "good", "date": date.today().isoformat()})
            wrong_mock = await call(session, "start_mock", {"count": 1, "time_limit_seconds": 900, "question_ids": [finished["items"][0]["id"]]})
            await call(session, "submit_answer", {"mock_id": wrong_mock["mock_id"], "question_id": wrong_mock["items"][0]["id"], "answer": ["B"], "duration_seconds": 70, "confidence": 2})
            assert wrong_mock["selection"]["selected_repeated"] == 1
            wrong_result = await call(session, "finish_mock", {"mock_id": wrong_mock["mock_id"]})
            assert wrong_result["score"] == 0
            history = await call(session, "list_wrong_questions", {"days": 0})
            assert history["total"] == 1, history
            analysis_task = await call(session, "create_wrong_analysis_task", {"question_ids": [wrong_mock["items"][0]["id"]], "days": 0, "confirmed": True})
            assert analysis_task["question_count"] == 1 and analysis_task["wrong_attempt_count"] == 1
            assert analysis_task["backend_model_api_calls"] == 0
            image_path = ROOT / "examples" / "image-question" / "question.md"
            image_preview = await call(session, "preview_question_import", {"path": str(image_path), "format": "markdown", "source_name": "MCP 原创图形题", "usage_note": "原创软件验收内容", "license": "CC-BY-4.0", "allow_redistribution": True})
            assert image_preview["asset_count"] == 5 and image_preview["can_import"]
            image_import = await call(session, "import_questions", {"path": str(image_path), "format": "markdown", "source_name": "MCP 原创图形题", "usage_note": "原创软件验收内容", "license": "CC-BY-4.0", "allow_redistribution": True, "preview_token": image_preview["preview_token"], "confirmed": True})
            image_mock = await call(session, "start_mock", {"count": 1, "time_limit_seconds": 900, "question_ids": image_import["question_ids"]})
            assert len(image_mock["items"][0]["assets"]) == 1
            assert all(item.get("assets") for item in image_mock["items"][0]["options"])
            await call(session, "submit_answer", {"mock_id": image_mock["mock_id"], "question_id": image_mock["items"][0]["id"], "answer": ["A"], "duration_seconds": 40, "confidence": 4})
            image_result = await call(session, "finish_mock", {"mock_id": image_mock["mock_id"]})
            assert image_result["score"] == 100
            assert image_result["items"][0]["reference_answer"]["assets"][0]["role"] == "explanation"
            image_id = image_import["question_ids"][0]
            deletion_preview = await call(session, "preview_question_deletion", {"question_ids": [image_id]})
            assert deletion_preview["counts"]["archive"] == 1
            deletion = await call(session, "delete_questions", {"question_ids": [image_id], "preview_token": deletion_preview["preview_token"], "confirmed": True})
            assert deletion["counts"]["archive"] == 1
            archived = await call(session, "search_questions", {"query": "边数变化", "archived_only": True})
            assert archived["total"] == 1
            assert (await call(session, "get_mock", {"mock_id": image_mock["mock_id"]}))["score"] == 100
            await call(session, "restore_question", {"question_id": image_id, "confirmed": True})
            assert (await call(session, "search_questions", {"query": "边数变化"}))["total"] == 1
            export_preview = await call(session, "preview_knowledge_pack_export", {"card_ids": [card_id], "pack_name": "MCP 验收公开包", "author": "MCP Tester"})
            assert export_preview["can_export"]
            await call(session, "export_knowledge_pack", {"card_ids": [card_id], "pack_name": "MCP 验收公开包", "author": "MCP Tester", "output_path": str(export_dir), "preview_token": export_preview["preview_token"], "confirmed": True})
            public_text = "".join(path.read_text(encoding="utf-8") for path in export_dir.rglob("*.md"))
            assert "MCP_PRIVATE_NOTE_NEVER_PUBLIC" not in public_text
            analysis_contract = json.loads(Path(analysis_task["task_dir"], "result-contract.json").read_text(encoding="utf-8"))
            assert analysis_contract["required_attempt_ids"][0] not in public_text
            await call(session, "export_private_backup", {"output_path": str(backup_path), "confirmed": True})
            progress = await call(session, "get_progress", {})
            assert progress["finished_mocks"] == 4
            return started["mock_id"], card_id


async def verify_restart(data_dir, mock_id, card_id):
    async with stdio_client(parameters(data_dir)) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            mock = await call(session, "get_mock", {"mock_id": mock_id, "include_answers": True})
            assert mock["score"] == 100
            cards = await call(session, "search_knowledge", {"query": "基期量"})
            assert cards["total"] == 1
            due = await call(session, "get_due_reviews", {"date": date.today().isoformat()})
            assert all(item["card_id"] != card_id for item in due["reviews"])


async def verify_restore(restore_dir, backup_path, mock_id):
    async with stdio_client(parameters(restore_dir)) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            restored = await call(session, "restore_private_backup", {"path": str(backup_path), "confirmation": "RESTORE"})
            assert restored["foreign_keys"] == "ok"
            mock = await call(session, "get_mock", {"mock_id": mock_id})
            assert mock["score"] == 100


async def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        data_dir = root / "original-data"
        restore_dir = root / "restore-data"
        export_dir = root / "public-export"
        backup_path = root / "private-backup.json"
        mock_id, card_id = await first_process(data_dir, export_dir, backup_path)
        await verify_restart(data_dir, mock_id, card_id)
        await verify_restore(restore_dir, backup_path, mock_id)
        print(json.dumps({"mcp_e2e": "ok", "pack_import": "ok", "mock_score": 100, "diagnosis_threshold": "ok", "wrong_analysis_handoff": "ok", "image_question": "ok", "deletion_restore": "ok", "restart_persistence": "ok", "public_privacy": "ok", "private_restore": "ok"}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
