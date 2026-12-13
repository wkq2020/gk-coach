import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parents[1]


async def main():
    with tempfile.TemporaryDirectory() as directory:
        env = dict(os.environ)
        env["GK_COACH_DATA_DIR"] = directory
        env["PYTHONUTF8"] = "1"
        parameters = StdioServerParameters(
            command=sys.executable,
            args=[os.environ.get("GK_COACH_SERVER_ENTRY", str(ROOT / "server" / "main.py"))],
            env=env,
        )
        async with stdio_client(parameters) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert len(tools.tools) == 43
                assert {"list_favorite_questions", "set_question_favorite", "create_question_generation_task", "create_daily_practice_task", "list_daily_practice_history"} <= {tool.name for tool in tools.tools}
                rejected = await session.call_tool("list_model_tasks", {})
                assert rejected.isError
                result = await session.call_tool("health", {})
                assert not result.isError
                payload = result.structuredContent
                assert payload["ok"] is True
                assert payload["schema_version"] == 8
                configured = await session.call_tool(
                    "configure_profile",
                    {"exam_type": "national", "target_year": 2027, "daily_minutes": 90},
                )
                assert not configured.isError
                assert configured.structuredContent["profile"]["target_year"] == 2027
                print(json.dumps({"tools": len(tools.tools), "health": payload["integrity"], "profile": "ok"}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
