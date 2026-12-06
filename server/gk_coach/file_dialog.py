import json
import os
import subprocess
import sys
from pathlib import Path

FILE_TYPES = [
    ("支持的题库文件", "*.json *.jsonl *.csv *.md *.doc *.docx *.pdf"),
    ("可直接导入的题库", "*.json *.jsonl *.csv *.md"),
    ("Word / PDF 文档", "*.doc *.docx *.pdf"),
]


def native_file_dialog(selection="files"):
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError as error:
        raise RuntimeError("当前 Python 未提供 tkinter，无法打开系统文件选择窗口；请继续输入路径") from error
    root = None
    try:
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        if selection == "folder":
            path = filedialog.askdirectory(parent=root, title="选择一个题库文件夹")
            paths = (path,) if path else ()
        elif selection == "files":
            paths = filedialog.askopenfilenames(
                parent=root,
                title="选择题库文件（可多选，不能选择文件夹）",
                filetypes=FILE_TYPES,
            )
        else:
            raise RuntimeError("不支持的选择模式")
        return {"ok": True, "paths": list(paths), "cancelled": not paths, "selection": selection}
    finally:
        if root is not None:
            root.destroy()


def choose_files(selection="files"):
    from .util import CoachError

    if selection not in {"files", "folder"}:
        raise CoachError("不支持的选择模式")
    command = [sys.executable, str(Path(__file__).resolve())]
    if selection == "folder":
        command.append("--folder")
    env = dict(os.environ, PYTHONUTF8="1")
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        process = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=creation_flags,
        )
    except OSError as error:
        raise CoachError(f"无法启动系统文件选择窗口：{error}") from error
    try:
        result = json.loads(process.stdout)
    except json.JSONDecodeError as error:
        detail = (process.stderr or process.stdout or "未返回选择结果").strip()[-500:]
        raise CoachError(f"系统文件选择窗口异常：{detail}") from error
    if process.returncode != 0 or not result.get("ok"):
        raise CoachError(result.get("error") or "系统文件选择窗口未能完成")
    paths = result.get("paths")
    if not isinstance(paths, list) or len(paths) > 100 or not all(isinstance(path, str) and path for path in paths):
        raise CoachError("系统文件选择窗口返回了无效路径")
    return {"ok": True, "paths": paths, "cancelled": not paths, "selection": selection}


if __name__ == "__main__":
    try:
        print(json.dumps(native_file_dialog("folder" if "--folder" in sys.argv[1:] else "files"), ensure_ascii=False))
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        raise SystemExit(1)
