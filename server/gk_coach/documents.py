import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

from .assets import MAX_IMAGE_BYTES, detect_image
from .task_assets import MAX_TASK_IMAGES, MAX_TASK_IMAGE_BYTES
from .util import CoachError, atomic_write_text, sha256_bytes, sha256_text

DOCUMENT_SUFFIXES = {".doc": "doc", ".docx": "docx", ".pdf": "pdf"}
MAX_DOCUMENT_BYTES = 50 * 1024 * 1024
MAX_DOCX_FILES = 2000
MAX_DOCX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_DOCUMENT_XML_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_DOCX_DEPTH = 200
MAX_PDF_PIXELS = 4_000_000
MAX_PDF_SIDE = 4096
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
V_NS = "urn:schemas-microsoft-com:vml"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
DOC_POWERSHELL = r"""
$ErrorActionPreference = 'Stop'
$word = $null
$document = $null
try {
  $word = New-Object -ComObject Word.Application
  $word.Visible = $false
  $word.DisplayAlerts = 0
  $word.AutomationSecurity = 3
  $document = $word.Documents.Open($env:GK_COACH_DOC_SOURCE, $false, $true, $false)
  $document.SaveAs2($env:GK_COACH_DOC_TARGET, 16)
  $document.Close(0)
  $document = $null
  $word.Quit()
  $word = $null
} finally {
  if ($document -ne $null) { $document.Close(0) }
  if ($word -ne $null) { $word.Quit() }
}
"""


def validate_document_source(path):
    selected = Path(path).expanduser()
    if selected.is_symlink():
        raise CoachError("文档源不能是符号链接")
    source = selected.resolve()
    if not source.is_file() or source.is_symlink():
        raise CoachError("文档源必须是用户明确选择的普通文件，且不能是符号链接")
    format_name = DOCUMENT_SUFFIXES.get(source.suffix.lower())
    if not format_name:
        raise CoachError("文档转换仅支持 .doc/.docx/.pdf")
    if source.stat().st_size == 0:
        raise CoachError("文档不能为空")
    if source.stat().st_size > MAX_DOCUMENT_BYTES:
        raise CoachError("单个 Word/PDF 文档不得超过 50 MB")
    return source, format_name


def _record_asset(task_dir, inventory, unique, data, alt, original, extra=None):
    mime, extension = detect_image(data)
    digest = sha256_bytes(data)
    if len(inventory) >= MAX_TASK_IMAGES:
        raise CoachError(f"单个文档转换任务最多包含 {MAX_TASK_IMAGES} 处图片引用")
    if digest not in unique:
        unique[digest] = len(data)
        if sum(unique.values()) > MAX_TASK_IMAGE_BYTES:
            raise CoachError("单个转换任务的不同图片总大小不得超过 50 MB；请拆分文档")
    ref = f"assets/{digest}{extension}"
    if task_dir is not None:
        target = Path(task_dir) / ref
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.read_bytes() != data:
            raise CoachError(f"任务图片哈希冲突：{ref}")
        target.write_bytes(data)
    item = {
        "source_line": None, "alt": alt, "original": original, "ref": ref,
        "sha256": digest, "mime": mime, "bytes": len(data),
    }
    item.update(extra or {})
    inventory.append(item)
    return ref


def _finalize_inventory_lines(text, inventory):
    offset = 0
    for item in inventory:
        position = text.find(item["ref"], offset)
        if position < 0:
            position = text.find(item["ref"])
        item["source_line"] = text.count("\n", 0, max(0, position)) + 1
        offset = max(0, position) + len(item["ref"])


def _read_zip_member(archive, name, limit):
    try:
        info = archive.getinfo(name)
    except KeyError as error:
        raise CoachError(f"DOCX 缺少必要内容：{name}") from error
    if info.flag_bits & 1:
        raise CoachError("不支持加密的 DOCX 内容")
    if info.file_size > limit:
        raise CoachError(f"DOCX 内容超过大小限制：{name}")
    return archive.read(info)


def _docx_content(source, task_dir=None, original_format="docx"):
    try:
        archive = zipfile.ZipFile(source)
    except (zipfile.BadZipFile, OSError) as error:
        raise CoachError("DOCX 不是有效的 Office Open XML 文件；老式 .doc 请先通过本机 Word 或 LibreOffice 转换") from error
    inventory = []
    unique = {}
    warnings = []
    with archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if len(infos) > MAX_DOCX_FILES or sum(info.file_size for info in infos) > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise CoachError("DOCX 解压后的文件数或总大小超过安全限制")
        document_xml = _read_zip_member(archive, "word/document.xml", MAX_DOCUMENT_XML_BYTES)
        if re.search(br"<!\s*DOCTYPE", document_xml, re.IGNORECASE):
            raise CoachError("DOCX 正文不得包含 DTD 或实体声明")
        relationships = {}
        try:
            rels_xml = _read_zip_member(archive, "word/_rels/document.xml.rels", MAX_DOCUMENT_XML_BYTES)
        except CoachError:
            rels_xml = None
        if rels_xml is not None:
            try:
                rels_root = ElementTree.fromstring(rels_xml)
            except ElementTree.ParseError as error:
                raise CoachError("DOCX 图片关系 XML 无法解析") from error
            for relation in rels_root:
                if relation.get("TargetMode") == "External":
                    continue
                target = relation.get("Target", "")
                normalized = PurePosixPath("word") / target
                parts = []
                for part in normalized.parts:
                    if part == "..":
                        if parts:
                            parts.pop()
                    elif part not in {"", "."}:
                        parts.append(part)
                if target and not target.startswith("/"):
                    relationships[relation.get("Id")] = "/".join(parts)
        try:
            root = ElementTree.fromstring(document_xml)
        except ElementTree.ParseError as error:
            raise CoachError("DOCX 正文 XML 无法解析") from error
        body = root.find(f"{{{W_NS}}}body")
        if body is None:
            raise CoachError("DOCX 正文为空或结构不受支持")

        def image_reference(relationship_id):
            if not relationship_id or relationship_id not in relationships:
                raise CoachError("DOCX 存在无法定位的本地图片关系")
            member = relationships[relationship_id]
            data = _read_zip_member(archive, member, MAX_IMAGE_BYTES)
            alt = f"DOCX 图片 {len(inventory) + 1}"
            ref = _record_asset(task_dir, inventory, unique, data, alt, member, {"document_part": member})
            return f"![{alt}]({ref})"

        def inline_text(element):
            pieces = []

            def walk(node, depth=0):
                if depth > MAX_DOCX_DEPTH:
                    raise CoachError("DOCX 正文 XML 嵌套层级超过安全限制")
                if node.tag == f"{{{MC_NS}}}AlternateContent":
                    selected = node.find(f"{{{MC_NS}}}Choice")
                    if selected is None:
                        selected = node.find(f"{{{MC_NS}}}Fallback")
                    if selected is not None:
                        walk(selected, depth + 1)
                    return
                if node.tag == f"{{{W_NS}}}t":
                    pieces.append(node.text or "")
                    return
                if node.tag == f"{{{W_NS}}}tab":
                    pieces.append("\t")
                    return
                if node.tag in {f"{{{W_NS}}}br", f"{{{W_NS}}}cr"}:
                    pieces.append("\n")
                    return
                if node.tag == f"{{{A_NS}}}blip":
                    pieces.append(image_reference(node.get(f"{{{R_NS}}}embed")))
                    return
                if node.tag == f"{{{V_NS}}}imagedata":
                    pieces.append(image_reference(node.get(f"{{{R_NS}}}id")))
                    return
                for child in node:
                    walk(child, depth + 1)

            walk(element)
            return "".join(pieces).strip()

        def heading_level(paragraph):
            style = paragraph.find(f"{{{W_NS}}}pPr/{{{W_NS}}}pStyle")
            value = style.get(f"{{{W_NS}}}val", "") if style is not None else ""
            match = re.search(r"(?:heading|标题)\s*([1-6])", value, re.IGNORECASE) or re.fullmatch(r"([1-6])", value)
            return int(match.group(1)) if match else None

        lines = []
        for block in body:
            if block.tag == f"{{{W_NS}}}p":
                text = inline_text(block)
                if text:
                    level = heading_level(block)
                    lines.append(f"{'#' * level} {text}" if level else text)
            elif block.tag == f"{{{W_NS}}}tbl":
                lines.append("[DOCX 表格开始]")
                for row in block.findall(f"{{{W_NS}}}tr"):
                    cells = []
                    for cell in row.findall(f"{{{W_NS}}}tc"):
                        paragraphs = [inline_text(paragraph) for paragraph in cell.findall(f".//{{{W_NS}}}p")]
                        cells.append(" / ".join(item for item in paragraphs if item).replace("|", "\\|"))
                    if any(cells):
                        lines.append("| " + " | ".join(cells) + " |")
                lines.append("[DOCX 表格结束]")
        if any(name in archive.namelist() for name in ("word/footnotes.xml", "word/endnotes.xml", "word/comments.xml")):
            warnings.append("脚注、尾注或批注未自动并入正文，请在转换结果中复核")
        if any(name.startswith("word/embeddings/") for name in archive.namelist()):
            warnings.append("DOCX 包含嵌入式 OLE 对象，未执行或展开；相关内容需人工复核")
    text = "\n\n".join(lines).strip() + "\n"
    if not text.strip() and not inventory:
        raise CoachError("DOCX 未提取到正文文字或图片")
    _finalize_inventory_lines(text, inventory)
    report = {
        "format": original_format, "document_kind": "word", "text_characters": len(text),
        "image_occurrences": len(inventory), "unique_assets": len(unique),
        "multimodal_required": bool(inventory), "ocr_required": False,
        "requires_model": True, "warnings": warnings, "pages": [],
    }
    return text, inventory, report


def _load_pymupdf():
    try:
        import pymupdf
    except ImportError as error:
        raise CoachError("PDF 支持需要可选依赖 PyMuPDF；请在运行环境中执行 python -m pip install \"PyMuPDF==1.27.2.2\"，无需模型 API Key") from error
    return pymupdf


def _image_coverage(page, image_infos):
    rect = page.rect
    page_area = abs(rect.width * rect.height)
    if page_area <= 0:
        return 0.0
    covered = 0.0
    for info in image_infos:
        bbox = info.get("bbox", (0, 0, 0, 0))
        left = max(rect.x0, bbox[0])
        top = max(rect.y0, bbox[1])
        right = min(rect.x1, bbox[2])
        bottom = min(rect.y1, bbox[3])
        if right > left and bottom > top:
            covered += (right - left) * (bottom - top)
    return min(1.0, covered / page_area)


def pdf_render_scale(page):
    width = abs(page.rect.width)
    height = abs(page.rect.height)
    if width <= 0 or height <= 0:
        raise CoachError("PDF 页面尺寸无效")
    scale = min(1.5, MAX_PDF_SIDE / width, MAX_PDF_SIDE / height, math.sqrt(MAX_PDF_PIXELS / (width * height)))
    if min(width * scale, height * scale) < 1:
        raise CoachError("PDF 页面长宽比例异常，无法在安全像素预算内生成有效图像")
    return scale


def _pdf_content(source, task_dir=None):
    pymupdf = _load_pymupdf()
    try:
        document = pymupdf.open(source)
    except Exception as error:
        raise CoachError(f"PDF 无法打开：{error}") from error
    inventory = []
    unique = {}
    pages = []
    chunks = []
    with document:
        if document.needs_pass:
            raise CoachError("加密 PDF 需要先由用户合法解密；不要提供密码或绕过访问控制")
        if not document.page_count:
            raise CoachError("PDF 没有页面")
        if document.page_count > MAX_PDF_PAGES:
            raise CoachError(f"单个 PDF 最多处理 {MAX_PDF_PAGES} 页，请拆分文件")
        for index, page in enumerate(document, 1):
            try:
                text = page.get_text("text", sort=True).replace("\r\n", "\n").replace("\r", "\n").strip()
                image_infos = page.get_image_info()
                coverage = _image_coverage(page, image_infos)
                drawing_count = len(page.get_drawings())
            except Exception as error:
                raise CoachError(f"PDF 第 {index} 页解析失败：{error}") from error
            text_characters = len(re.sub(r"\s", "", text))
            has_visual = bool(image_infos) or drawing_count > 0
            needs_ocr = (text_characters == 0 and has_visual) or (0 < text_characters < 20 and coverage >= 0.5)
            if not text_characters and not has_visual:
                kind = "blank"
            elif needs_ocr:
                kind = "scanned"
            elif text_characters < 20 or coverage >= 0.2:
                kind = "mixed"
            else:
                kind = "text"
            needs_visual = needs_ocr or has_visual
            labels = {"text": "文本页", "scanned": "扫描页", "mixed": "混合页", "blank": "空白页"}
            lines = [f"### PDF 第 {index} 页 · {labels[kind]}"]
            if text:
                lines.append(text)
            elif kind != "blank":
                lines.append("[本页未提取到足够的可搜索文本，必须依据页面图像识别；不得猜测。]")
            asset_ref = None
            if task_dir is not None and needs_visual:
                try:
                    scale = pdf_render_scale(page)
                    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                    data = pixmap.tobytes("png")
                except Exception as error:
                    raise CoachError(f"PDF 第 {index} 页渲染失败：{error}") from error
                alt = f"PDF 第 {index} 页版面（{labels[kind]}）"
                asset_ref = _record_asset(
                    task_dir, inventory, unique, data, alt, f"PDF 第 {index} 页",
                    {"page": index, "page_kind": kind, "role": "page_evidence", "ocr_required": needs_ocr},
                )
                lines.append(f"![{alt}]({asset_ref})")
            if kind == "blank":
                lines.append("[空白页]")
            chunks.append("\n\n".join(lines))
            pages.append({
                "page": index, "kind": kind, "text_characters": text_characters,
                "image_coverage": round(coverage, 4), "image_count": len(image_infos),
                "drawing_count": drawing_count, "needs_ocr": needs_ocr,
                "needs_visual_review": needs_visual, "asset_ref": asset_ref,
            })
    kinds = [page["kind"] for page in pages]
    meaningful = [kind for kind in kinds if kind != "blank"]
    if meaningful and all(kind == "scanned" for kind in meaningful):
        classification = "scanned"
    elif all(kind in {"text", "blank"} for kind in kinds):
        classification = "text"
    else:
        classification = "mixed"
    warnings = [
        "PDF 扫描页判断依据可提取文本和图像覆盖比例，不能证明原始文件是否可编辑",
        "文本提取的阅读顺序、多栏排版和公式可能不准确，必须结合原页复核",
    ]
    if any(page["needs_ocr"] for page in pages):
        warnings.append("检测到需要 OCR 的页面；图表数字、几何连线和复杂表格必须人工复核")
    report = {
        "format": "pdf", "document_kind": classification, "page_count": len(pages),
        "text_pages": sum(kind == "text" for kind in kinds),
        "scanned_pages": sum(kind == "scanned" for kind in kinds),
        "mixed_pages": sum(kind == "mixed" for kind in kinds),
        "blank_pages": sum(kind == "blank" for kind in kinds),
        "visual_pages": sum(page["needs_visual_review"] for page in pages),
        "text_characters": sum(page["text_characters"] for page in pages),
        "image_occurrences": len(inventory), "unique_assets": len(unique),
        "multimodal_required": any(page["needs_visual_review"] for page in pages),
        "ocr_required": any(page["needs_ocr"] for page in pages),
        "requires_model": True, "warnings": warnings, "pages": pages,
    }
    text = "\n\n".join(chunks).strip() + "\n"
    _finalize_inventory_lines(text, inventory)
    return text, inventory, report


def find_soffice():
    candidates = [shutil.which("soffice"), shutil.which("libreoffice")]
    if os.name == "nt":
        candidates.extend([
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "LibreOffice" / "program" / "soffice.exe",
            Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "LibreOffice" / "program" / "soffice.exe",
        ])
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def convert_doc_to_docx(source, output_dir):
    output = Path(output_dir)
    target = output / "converted.docx"
    soffice = find_soffice()
    if soffice:
        try:
            process = subprocess.run(
                [soffice, "--headless", "--convert-to", "docx", "--outdir", str(output), str(source)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise CoachError(f"LibreOffice 转换 DOC 失败：{error}") from error
        converted = output / f"{source.stem}.docx"
        if process.returncode == 0 and converted.is_file():
            if converted != target:
                converted.replace(target)
            return target
        detail = (process.stderr or process.stdout or "未生成 DOCX").strip()[-500:]
        raise CoachError(f"LibreOffice 转换 DOC 失败：{detail}")
    powershell = shutil.which("powershell") if os.name == "nt" else shutil.which("pwsh")
    if powershell:
        env = dict(os.environ, GK_COACH_DOC_SOURCE=str(source), GK_COACH_DOC_TARGET=str(target))
        try:
            process = subprocess.run(
                [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", DOC_POWERSHELL],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, env=env,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise CoachError(f"本机 Word 转换 DOC 失败：{error}") from error
        if process.returncode == 0 and target.is_file():
            return target
        detail = (process.stderr or process.stdout or "未生成 DOCX；请确认已安装 Microsoft Word").strip()[-500:]
        raise CoachError(f"本机 Word 转换 DOC 失败：{detail}")
    raise CoachError("转换老式 DOC 需要本机安装 Microsoft Word（Windows）或 LibreOffice；也可先手动另存为 DOCX")


def inspect_document(path):
    source, format_name = validate_document_source(path)
    if format_name == "doc":
        report = {
            "format": "doc", "document_kind": "legacy_word", "text_characters": 0,
            "image_occurrences": 0, "unique_assets": 0, "multimodal_required": None,
            "ocr_required": None, "requires_model": True, "pages": [],
            "warnings": ["老式 DOC 将在创建任务时通过本机 Word 或 LibreOffice 转为 DOCX；不会上传原文件"],
        }
        if not find_soffice() and not (os.name == "nt" and shutil.which("powershell")) and not shutil.which("pwsh"):
            raise CoachError("转换老式 DOC 需要本机安装 Microsoft Word（Windows）或 LibreOffice；也可先手动另存为 DOCX")
    elif format_name == "docx":
        _, _, report = _docx_content(source)
    else:
        _, _, report = _pdf_content(source)
    report.update({"source": str(source), "source_sha256": sha256_bytes(source.read_bytes()), "original_unchanged": True})
    return report


def prepare_document_task(path, task_dir):
    source, format_name = validate_document_source(path)
    if format_name == "doc":
        with tempfile.TemporaryDirectory(prefix="doc-conversion-", dir=task_dir) as directory:
            converted = convert_doc_to_docx(source, directory)
            text, inventory, report = _docx_content(converted, task_dir, original_format="doc")
        report["conversion"] = "本机 Word/LibreOffice 转为 DOCX 后解析；临时转换文件不保留"
    elif format_name == "docx":
        text, inventory, report = _docx_content(source, task_dir)
    else:
        text, inventory, report = _pdf_content(source, task_dir)
    if len(text.encode("utf-8")) > 2 * 1024 * 1024:
        raise CoachError("文档提取文本超过 2 MB，请拆分后创建转换任务")
    report.update({
        "source": str(source), "source_file_sha256": sha256_bytes(source.read_bytes()),
        "processed_source_sha256": sha256_text(text), "original_unchanged": True,
    })
    atomic_write_text(Path(task_dir) / "document-report.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return text, inventory, report
