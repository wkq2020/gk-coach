import argparse
import json
import re
import sqlite3
import secrets
import sys
import threading
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from gk_coach.assets import read_managed_asset
from gk_coach.file_dialog import choose_files
from gk_coach.import_staging import MAX_STAGING_BYTES, ImportStaging, cleanup_stale_imports
from gk_coach.markdown_normalizer import normalize_markdown_file
from gk_coach.service import Service
from gk_coach.util import CoachError, tokens_match

MAX_BODY_BYTES = 1024 * 1024
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
}


class DashboardHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler_class, service, token):
        super().__init__(address, handler_class)
        self.service = service
        self.token = token
        self.web_root = Path(__file__).resolve().parents[1] / "web"
        self.file_dialog_lock = threading.Lock()

    @property
    def url(self):
        host, port = self.server_address
        return f"http://{host}:{port}/?token={self.token}"


class DashboardHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, format_string, *args):
        message = re.sub(r"([?&]token=)[^&\s\"]+", r"\1<redacted>", format_string % args)
        sys.stderr.write("gk-coach web: " + message + "\n")

    def end_headers(self):
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        super().end_headers()

    def send_json(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_asset(self, data, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(data)

    def send_static(self, path):
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        item = STATIC_FILES.get(path)
        if not item:
            self.send_json({"ok": False, "error": "页面不存在"}, 404)
            return
        filename, content_type = item
        data = (self.server.web_root / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def authorized(self, write=False):
        if not tokens_match(self.headers.get("X-GK-Coach-Token", ""), self.server.token):
            self.send_json({"ok": False, "error": "无效或缺失访问令牌"}, 401)
            return False
        host = self.headers.get("Host", "")
        if host not in {f"127.0.0.1:{self.server.server_address[1]}", f"localhost:{self.server.server_address[1]}"}:
            self.send_json({"ok": False, "error": "无效 Host"}, 403)
            return False
        if write:
            origin = self.headers.get("Origin")
            allowed = {f"http://127.0.0.1:{self.server.server_address[1]}", f"http://localhost:{self.server.server_address[1]}"}
            if origin and origin not in allowed:
                self.send_json({"ok": False, "error": "拒绝跨源写操作"}, 403)
                return False
        return True

    def handle_staged_file(self, batch_id):
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError as error:
            raise CoachError("无效 Content-Length") from error
        if length < 0 or length > MAX_STAGING_BYTES:
            raise CoachError("单个拖入文件不能超过 50 MB")
        relative_path = self.query("path")
        if not relative_path:
            raise CoachError("拖入文件缺少相对路径")
        result = ImportStaging(self.server.service.data_dir).add_file(batch_id, relative_path, self.rfile, length)
        self.send_json(result, 201)

    def select_local_path(self, selection):
        if not self.server.file_dialog_lock.acquire(blocking=False):
            raise CoachError("文件选择窗口已经打开，请先完成或取消当前选择")
        try:
            return choose_files(selection)
        finally:
            self.server.file_dialog_lock.release()

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise CoachError("无效 Content-Length") from error
        if length < 0 or length > MAX_BODY_BYTES:
            raise CoachError("请求体超过 1 MB 限制")
        if length == 0:
            return {}
        try:
            value = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise CoachError("请求体不是有效 UTF-8 JSON") from error
        if not isinstance(value, dict):
            raise CoachError("请求体必须是 JSON 对象")
        return value

    def query(self, key, default=None):
        values = parse_qs(urlparse(self.path).query).get(key)
        return values[0] if values else default

    def do_GET(self):
        path = urlparse(self.path).path
        if not path.startswith("/api/"):
            self.send_static(path)
            return
        if not self.authorized():
            return
        try:
            self.handle_get(path)
        except Exception as error:
            self.handle_error(error)

    def do_POST(self):
        path = urlparse(self.path).path
        if not self.authorized(write=True):
            return
        try:
            match = re.fullmatch(r"/api/import-staging/([0-9a-fA-F-]{36})/files", path)
            if match:
                self.handle_staged_file(match.group(1))
            else:
                self.handle_post(path, self.read_json())
        except Exception as error:
            self.handle_error(error)

    def handle_get(self, path):
        match = re.fullmatch(r"/api/assets/([0-9a-f]{64}\.(?:png|jpg|jpeg|gif|webp))", path)
        if match:
            try:
                data, mime = read_managed_asset(self.server.service.data_dir, f"assets/{match.group(1)}")
            except FileNotFoundError:
                self.send_json({"ok": False, "error": "图片不存在"}, 404)
                return
            self.send_asset(data, mime)
            return
        if path == "/api/health":
            self.send_json(self.server.service.health({}))
            return
        if path == "/api/dashboard":
            progress = self.server.service.get_progress({"days": 30})
            report = self.server.service.get_weakness_report({"days": 90, "create_plan": False})
            due = self.server.service.get_due_reviews({"limit": 6})
            profile = self.server.service.get_profile({})
            self.send_json({"ok": True, "progress": progress, "diagnosis": report, "due": due, "profile": profile["profile"], "date": date.today().isoformat()})
            return
        if path == "/api/daily-practice-history":
            arguments = {
                "limit": int(self.query("limit", "20")), "offset": int(self.query("offset", "0")),
                "days": int(self.query("days", "0")),
            }
            for key in ("practice_type", "difficulty", "query"):
                value = self.query(key)
                if value is not None:
                    arguments[key] = value
            self.send_json(self.server.service.list_daily_practice_history(arguments))
            return
        if path == "/api/model-tasks":
            self.send_json(self.server.service.list_model_tasks({"limit": int(self.query("limit", "50"))}))
            return
        match = re.fullmatch(r"/api/model-tasks/([0-9a-fA-F-]+)/result", path)
        if match:
            self.send_json(self.server.service.get_model_task_result({"task_id": match.group(1)}))
            return
        match = re.fullmatch(r"/api/model-tasks/([0-9a-fA-F-]+)", path)
        if match:
            self.send_json(self.server.service.get_model_task({"task_id": match.group(1)}))
            return
        if path == "/api/wrong-questions":
            arguments = {
                "days": int(self.query("days", "0")), "limit": int(self.query("limit", "100")),
                "repeat_only": self.query("repeat_only", "false").lower() == "true",
                "include_hidden": self.query("include_hidden", "false").lower() == "true",
                "taxonomy_id": self.query("taxonomy_id"), "mock_id": self.query("mock_id"),
            }
            if self.query("exam_type"):
                arguments["exam_type"] = self.query("exam_type")
            self.send_json(self.server.service.list_wrong_questions(arguments))
            return
        if path == "/api/exam-names":
            self.send_json(self.server.service.list_question_exam_names({"exam_type": self.query("exam_type", "other")}))
            return
        if path == "/api/sources":
            self.send_json(self.server.service.list_question_sources({"query": self.query("query", ""), "include_archived": self.query("include_archived", "false").lower() == "true"}))
            return
        if path == "/api/favorites":
            arguments = {
                "query": self.query("query", ""), "taxonomy_id": self.query("taxonomy_id"),
                "limit": int(self.query("limit", "50")), "offset": int(self.query("offset", "0")),
                "include_archived": self.query("include_archived", "true").lower() == "true",
            }
            for key in ("exam_type", "origin"):
                value = self.query(key)
                if value:
                    arguments[key] = value
            self.send_json(self.server.service.list_favorite_questions(arguments))
            return
        if path == "/api/questions":
            arguments = {"query": self.query("query", ""), "taxonomy_id": self.query("taxonomy_id"), "limit": int(self.query("limit", "50")), "offset": int(self.query("offset", "0")), "source_ref": self.query("source_ref"), "archived_only": self.query("archived_only", "false").lower() == "true"}
            for key in ("exam_type", "region", "origin"):
                value = self.query(key)
                if value:
                    arguments[key] = value
            year = self.query("year")
            if year:
                arguments["year"] = int(year)
            self.send_json(self.server.service.search_questions(arguments))
            return
        if path == "/api/cards":
            self.send_json(self.server.service.search_knowledge({"query": self.query("query", ""), "taxonomy_id": self.query("taxonomy_id"), "limit": int(self.query("limit", "50"))}))
            return
        if path == "/api/reviews":
            self.send_json(self.server.service.get_due_reviews({"date": self.query("date"), "limit": int(self.query("limit", "100"))}))
            return
        if path == "/api/taxonomy":
            with self.server.service.db.read() as connection:
                rows = connection.execute("SELECT id, parent_id, name, module, MAX(version) AS version FROM taxonomy GROUP BY id, parent_id, name, module ORDER BY module, parent_id, id").fetchall()
            self.send_json({"ok": True, "taxonomy": [dict(row) for row in rows]})
            return
        match = re.fullmatch(r"/api/mocks/([0-9a-fA-F-]+)", path)
        if match:
            self.send_json(self.server.service.get_mock({"mock_id": match.group(1), "include_answers": True}))
            return
        self.send_json({"ok": False, "error": "API 不存在"}, 404)

    def handle_post(self, path, payload):
        if path == "/api/import-staging":
            self.send_json(ImportStaging(self.server.service.data_dir).start(payload.get("kind")), 201)
            return
        match = re.fullmatch(r"/api/import-staging/([0-9a-fA-F-]{36})/(complete|discard)", path)
        if match:
            staging = ImportStaging(self.server.service.data_dir)
            result = staging.complete(match.group(1)) if match.group(2) == "complete" else staging.discard(match.group(1))
            self.send_json(result)
            return
        if path == "/api/system/select-files":
            self.send_json(self.select_local_path("files"))
            return
        if path == "/api/system/select-folder":
            self.send_json(self.select_local_path("folder"))
            return
        if path == "/api/favorites/toggle":
            self.send_json(self.server.service.set_question_favorite(payload))
            return
        if path == "/api/model-tasks":
            self.send_json(self.server.service.create_model_task(payload), 201)
            return
        if path == "/api/daily-practice-tasks":
            self.send_json(self.server.service.create_daily_practice_task(payload), 201)
            return
        if path == "/api/generation-tasks":
            self.send_json(self.server.service.create_question_generation_task(payload), 201)
            return
        if path == "/api/wrong-questions/visibility":
            self.send_json(self.server.service.set_wrong_question_hidden(payload))
            return
        if path == "/api/wrong-analysis-tasks":
            self.send_json(self.server.service.create_wrong_analysis_task(payload), 201)
            return
        if path == "/api/study-tasks/edit":
            self.send_json(self.server.service.edit_study_tasks(payload))
            return
        if path == "/api/study-tasks/delete":
            self.send_json(self.server.service.delete_study_tasks(payload))
            return
        if path == "/api/study-tasks/convert":
            self.send_json(self.server.service.convert_study_tasks_to_practice(payload))
            return
        if path == "/api/sources/metadata/preview":
            self.send_json(self.server.service.preview_source_metadata_update(payload))
            return
        if path == "/api/sources/metadata":
            self.send_json(self.server.service.update_source_metadata(payload))
            return
        if path == "/api/deletions/questions/preview":
            self.send_json(self.server.service.preview_question_deletion(payload))
            return
        if path == "/api/deletions/questions":
            self.send_json(self.server.service.delete_questions(payload))
            return
        if path == "/api/deletions/sources/preview":
            self.send_json(self.server.service.preview_source_deletion(payload))
            return
        if path == "/api/deletions/sources":
            self.send_json(self.server.service.delete_question_source(payload))
            return
        match = re.fullmatch(r"/api/questions/([0-9a-fA-F-]+)/restore", path)
        if match:
            self.send_json(self.server.service.restore_question({**payload, "question_id": match.group(1)}))
            return
        if path == "/api/markdown/preprocess":
            source = Path(payload["path"]).expanduser().resolve()
            output_dir = payload.get("output_dir") or source.parent / f"{source.stem}-gk-normalized"
            self.send_json(normalize_markdown_file(source, output_dir), 201)
            return
        if path == "/api/imports/preview":
            self.send_json(self.server.service.preview_question_import(payload))
            return
        if path == "/api/imports":
            self.send_json(self.server.service.import_questions(payload), 201)
            return
        if path == "/api/mocks":
            self.send_json(self.server.service.start_mock(payload), 201)
            return
        match = re.fullmatch(r"/api/mocks/([0-9a-fA-F-]+)/answers", path)
        if match:
            self.send_json(self.server.service.submit_answer({**payload, "mock_id": match.group(1)}))
            return
        match = re.fullmatch(r"/api/mocks/([0-9a-fA-F-]+)/finish", path)
        if match:
            self.send_json(self.server.service.finish_mock({**payload, "mock_id": match.group(1)}))
            return
        match = re.fullmatch(r"/api/reviews/([0-9a-fA-F-]+)", path)
        if match:
            self.send_json(self.server.service.submit_review({**payload, "card_id": match.group(1)}))
            return
        self.send_json({"ok": False, "error": "API 不存在"}, 404)

    def handle_error(self, error):
        if isinstance(error, KeyError):
            self.send_json({"ok": False, "error": f"缺少必要参数：{error.args[0]}"}, 400)
        elif isinstance(error, sqlite3.OperationalError) and "locked" in str(error).lower():
            self.send_json({"ok": False, "error": "本地数据库正忙，请稍后重试"}, 503)
        elif isinstance(error, (CoachError, ValueError, TypeError, FileNotFoundError, json.JSONDecodeError)):
            self.send_json({"ok": False, "error": str(error)}, 400)
        else:
            self.log_error("dashboard failure: %r", error)
            self.send_json({"ok": False, "error": "本地服务处理失败"}, 500)


def make_server(data_dir=None, port=0, token=None):
    service = Service(data_dir)
    cleanup_stale_imports(service.data_dir)
    token = token or secrets.token_urlsafe(32)
    return DashboardHTTPServer(("127.0.0.1", port), DashboardHandler, service, token)


def main():
    parser = argparse.ArgumentParser(description="gk-coach 本地 Web 图形界面")
    parser.add_argument("--data-dir", type=Path, help="学习数据目录，默认使用 GK_COACH_DATA_DIR 或系统目录")
    parser.add_argument("--port", type=int, default=8765, help="仅本机监听端口，0 表示自动分配")
    parser.add_argument("--open", action="store_true", help="启动后在默认浏览器打开")
    arguments = parser.parse_args()
    try:
        server = make_server(arguments.data_dir, arguments.port)
    except OSError as error:
        raise SystemExit(f"无法启动本地界面：{error}") from error
    print(f"GK_COACH_DASHBOARD_URL={server.url}", flush=True)
    print("令牌仅用于本机访问，请勿分享。按 Ctrl+C 停止服务。", file=sys.stderr, flush=True)
    if arguments.open:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
