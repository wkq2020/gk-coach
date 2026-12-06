import json
import sys
import traceback
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gk_coach import PLUGIN_VERSION
from gk_coach.service import Service
from gk_coach.tool_schemas import TOOLS
from gk_coach.util import CoachError, json_text

SUPPORTED_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
DEFAULT_PROTOCOL = "2024-11-05"
MAX_MESSAGE_BYTES = 10 * 1024 * 1024


class MCPServer:
    def __init__(self):
        self.service = Service()

    def response(self, request_id, result):
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def error(self, request_id, code, message, data=None):
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}

    def handle(self, message):
        if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return self.error(message.get("id"), -32600, "Invalid Request")
        method = message["method"]
        request_id = message.get("id")
        if method.startswith("notifications/"):
            return None
        if method == "initialize":
            params = message.get("params") or {}
            requested = params.get("protocolVersion")
            protocol = requested if requested in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
            return self.response(request_id, {
                "protocolVersion": protocol,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "gk-coach", "version": PLUGIN_VERSION},
                "instructions": "本地优先公考学习工具。答案必须保留来源和性质；知识包导出、导入及备份恢复需要预览或显式确认。",
            })
        if method == "ping":
            return self.response(request_id, {})
        if method == "tools/list":
            return self.response(request_id, {"tools": TOOLS})
        if method == "tools/call":
            params = message.get("params") or {}
            name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(name, str) or not isinstance(arguments, dict):
                return self.error(request_id, -32602, "Invalid tools/call params")
            try:
                result = self.service.call(name, arguments)
                if not isinstance(result, dict):
                    result = {"ok": True, "result": result}
                text = json_text(result)
                return self.response(request_id, {
                    "content": [{"type": "text", "text": text}],
                    "structuredContent": result,
                    "isError": False,
                })
            except (CoachError, FileNotFoundError, PermissionError, json.JSONDecodeError) as error:
                return self.tool_error(request_id, type(error).__name__, str(error))
            except Exception as error:
                print(f"gk-coach tool failure: {traceback.format_exc()}", file=sys.stderr, flush=True)
                return self.tool_error(request_id, type(error).__name__, str(error))
        return self.error(request_id, -32601, f"Method not found: {method}")

    def tool_error(self, request_id, error_type, message):
        result = {"ok": False, "error": {"type": error_type, "message": message}}
        return self.response(request_id, {
            "content": [{"type": "text", "text": json_text(result)}],
            "structuredContent": result,
            "isError": True,
        })

    def run(self):
        stdin = sys.stdin.buffer
        stdout = sys.stdout.buffer
        while True:
            line = stdin.readline(MAX_MESSAGE_BYTES + 1)
            if not line:
                break
            if len(line) > MAX_MESSAGE_BYTES:
                reply = self.error(None, -32600, "Message too large")
            elif not line.strip():
                continue
            else:
                try:
                    message = json.loads(line.decode("utf-8"))
                    if not isinstance(message, dict):
                        raise ValueError("JSON-RPC message must be an object")
                    reply = self.handle(message)
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
                    reply = self.error(None, -32700, "Parse error", str(error))
            if reply is not None:
                stdout.write(json_text(reply).encode("utf-8") + b"\n")
                stdout.flush()


def main():
    try:
        MCPServer().run()
    except Exception as error:
        print(f"gk-coach fatal: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
        raise
