import importlib.util
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from helpers import Service
from test_assets import png_bytes


VALID_RESULT = """## document-q1
题干: 文档转换原创样例题，下列哪项正确？
A. 甲
B. 乙
答案: A
解析: 仅用于软件流程测试。
考试: national
题型: single
答案性质: ai
知识点: xingce.judgment.graphic
真实性: simulated
"""


def write_docx(path, with_image=False):
    image_xml = ""
    if with_image:
        image_xml = "<w:p><w:r><w:pict><v:shape><v:imagedata r:id=\"rId1\"/></v:shape></w:pict></w:r></w:p>"
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:v="urn:schemas-microsoft-com:vml"><w:body>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>原创文档题库</w:t></w:r></w:p>
<w:p><w:r><w:t>第1题 文档转换原创样例题，下列哪项正确？</w:t></w:r></w:p>
<w:p><w:r><w:t>A. 甲</w:t></w:r></w:p><w:p><w:r><w:t>B. 乙</w:t></w:r></w:p>
<w:p><w:r><w:t>答案: A</w:t></w:r></w:p>{image_xml}<w:sectPr/></w:body></w:document>"""
    relationships = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/></Relationships>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\"/>")
        archive.writestr("word/document.xml", document)
        archive.writestr("word/_rels/document.xml.rels", relationships)
        if with_image:
            archive.writestr("word/media/image1.png", png_bytes(10, 20, 30))


def mark_visual_review(task):
    path = Path(task["visual_review_path"])
    text = path.read_text(encoding="utf-8")
    text = text.replace("视觉状态: 待处理", "视觉状态: 已读取")
    text = text.replace("直接观察：", "直接观察：隔离测试图像")
    text = text.replace("识别不确定性：", "识别不确定性：仅测试契约，内容需人工复核")
    text = text.replace("结果使用位置：", "结果使用位置：题干图片")
    path.write_text(text, encoding="utf-8")


@unittest.skipUnless(importlib.util.find_spec("pymupdf"), "需要可选 PDF 依赖")
class PdfDocumentTests(unittest.TestCase):
    def test_mixed_pdf_detects_scanned_page_and_requires_visual_review(self):
        import pymupdf

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "mixed.pdf"
            document = pymupdf.open()
            text_page = document.new_page()
            text_page.insert_text((72, 72), "Question 1: Choose A\nA. Alpha\nB. Beta\nAnswer: A")
            scanned_page = document.new_page()
            scanned_page.insert_image(scanned_page.rect, stream=png_bytes(1, 2, 3))
            document.save(source)
            document.close()
            service = Service(root / "data")
            preview = service.preview_question_import({"path": str(source), "format": "auto", "source_name": "PDF 测试", "usage_note": "原创测试"})
            self.assertFalse(preview["can_import"])
            self.assertTrue(preview["conversion_required"])
            report = preview["document"]
            self.assertEqual(report["document_kind"], "mixed")
            self.assertEqual(report["pages"][0]["kind"], "text")
            self.assertEqual(report["pages"][1]["kind"], "scanned")
            self.assertTrue(report["ocr_required"])
            task = service.create_model_task({"path": str(source), "source_name": "PDF 测试", "usage_note": "原创测试"})
            self.assertEqual(task["kind"], "document_normalize")
            self.assertTrue(task["multimodal_required"])
            self.assertEqual(task["unique_assets"], 1)
            inventory = json.loads(Path(task["task_dir"], "source-assets.json").read_text(encoding="utf-8"))
            chunk = Path(task["task_dir"], "chunks", "001.md").read_text(encoding="utf-8")
            self.assertEqual(inventory[0]["source_line"], chunk.count("\n", 0, chunk.index(inventory[0]["ref"])) + 1)
            self.assertIn("Question 1", chunk)
            self.assertIn("assets/", chunk)
            Path(task["result_path"]).write_text(VALID_RESULT, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "视觉状态|实际读取"):
                service.complete_model_task({"task_id": task["id"]})
            mark_visual_review(task)
            contract_path = Path(task["task_dir"], "result-contract.json")
            contract = json.loads(contract_path.read_text(encoding="utf-8"))
            contract["asset_policy"] = "not_required"
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "视觉核对策略"):
                service.complete_model_task({"task_id": task["id"]})
            contract["asset_policy"] = "visual_evidence"
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            completed = service.complete_model_task({"task_id": task["id"]})
            result_preview = service.preview_question_import({"path": completed["result_path"], "format": "markdown", "source_name": "PDF 测试", "source_ref": str(source), "usage_note": "原创测试"})
            self.assertTrue(result_preview["can_import"], result_preview)

    def test_text_pdf_does_not_require_ocr(self):
        import pymupdf

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "text.pdf"
            document = pymupdf.open()
            page = document.new_page()
            page.insert_text((72, 72), "Question 1: Choose A\nA. Alpha\nB. Beta\nAnswer: A")
            document.save(source)
            document.close()
            service = Service(root / "data")
            report = service.preview_question_import({"path": str(source), "format": "pdf", "source_name": "文本 PDF", "usage_note": "原创测试"})["document"]
            self.assertEqual(report["document_kind"], "text")
            self.assertFalse(report["ocr_required"])
            task = service.create_model_task({"path": str(source), "source_name": "文本 PDF", "usage_note": "原创测试"})
            self.assertFalse(task["multimodal_required"])
            Path(task["result_path"]).write_text(VALID_RESULT, encoding="utf-8")
            self.assertEqual(service.complete_model_task({"task_id": task["id"]})["status"], "completed")


class WordDocumentTests(unittest.TestCase):
    def test_docx_task_preserves_image_and_imports_with_original_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "questions.docx"
            write_docx(source, with_image=True)
            original = source.read_bytes()
            service = Service(root / "data")
            preview = service.preview_question_import({"path": str(source), "format": "auto", "source_name": "DOCX 测试", "usage_note": "原创测试"})
            self.assertFalse(preview["can_import"])
            self.assertEqual(preview["document"]["image_occurrences"], 1)
            task = service.create_model_task({"path": str(source), "source_name": "DOCX 测试", "usage_note": "原创测试"})
            self.assertEqual(task["kind"], "document_normalize")
            self.assertTrue(task["multimodal_required"])
            chunk = Path(task["task_dir"], "chunks", "001.md").read_text(encoding="utf-8")
            self.assertIn("第1题", chunk)
            self.assertIn("assets/", chunk)
            inventory = json.loads(Path(task["task_dir"], "source-assets.json").read_text(encoding="utf-8"))
            ref = inventory[0]["ref"]
            result = VALID_RESULT.replace("A. 甲", f"A. 甲 ![选项图]({ref})")
            Path(task["result_path"]).write_text(result, encoding="utf-8")
            mark_visual_review(task)
            completed = service.complete_model_task({"task_id": task["id"]})
            arguments = {"path": completed["result_path"], "format": "markdown", "source_name": "DOCX 测试", "source_ref": str(source), "usage_note": "原创测试"}
            result_preview = service.preview_question_import(arguments)
            self.assertTrue(result_preview["can_import"], result_preview)
            imported = service.import_questions({**arguments, "preview_token": result_preview["preview_token"], "confirmed": True})
            self.assertEqual(imported["imported"], 1)
            saved = service.search_questions({"source_ref": str(source)})["questions"]
            self.assertEqual(len(saved), 1)
            self.assertEqual(len(saved[0]["options"][0]["assets"]), 1)
            self.assertEqual(source.read_bytes(), original)

    def test_legacy_doc_uses_converter_hook_and_cannot_direct_import(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            converted = root / "converted-source.docx"
            write_docx(converted)
            source = root / "legacy.doc"
            source.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1legacy-test")
            service = Service(root / "data")
            with mock.patch("gk_coach.documents.find_soffice", return_value="soffice"):
                preview = service.preview_question_import({"path": str(source), "format": "doc", "source_name": "DOC 测试", "usage_note": "原创测试"})
            self.assertEqual(preview["document"]["document_kind"], "legacy_word")
            with mock.patch("gk_coach.documents.convert_doc_to_docx", return_value=converted):
                task = service.create_model_task({"path": str(source), "source_name": "DOC 测试", "usage_note": "原创测试"})
            self.assertEqual(task["kind"], "document_normalize")
            self.assertIn("第1题", Path(task["task_dir"], "chunks", "001.md").read_text(encoding="utf-8"))
            with self.assertRaisesRegex(ValueError, "不能直接入库"):
                service.import_questions({"path": str(source), "format": "doc", "source_name": "DOC 测试", "source_ref": str(source), "usage_note": "原创测试"})

    def test_dropped_document_task_survives_staging_cleanup_and_keeps_source(self):
        from gk_coach.import_staging import ImportStaging
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "questions.docx"
            write_docx(source)
            service = Service(root / "data")
            staging = ImportStaging(service.data_dir)
            batch = staging.start("document")["batch_id"]
            data = source.read_bytes()
            staging.add_file(batch, "questions.docx", io.BytesIO(data), len(data))
            staged = staging.complete(batch)
            task = service.create_model_task({
                **staged["arguments"], "kind": "document_normalize",
                "source_name": "拖入文档", "usage_note": "原创隔离测试",
            })
            self.assertEqual(task["source"]["source_ref"], "drop:document:questions.docx")
            staging.discard(batch)
            Path(task["result_path"]).write_text(VALID_RESULT, encoding="utf-8")
            completed = service.complete_model_task({"task_id": task["id"]})
            arguments = {
                "path": completed["result_path"], "format": "markdown", "source_name": "拖入文档",
                "source_ref": completed["source"]["source_ref"], "usage_note": "原创隔离测试",
            }
            preview = service.preview_question_import(arguments)
            self.assertTrue(preview["can_import"], preview)
            service.import_questions({**arguments, "preview_token": preview["preview_token"], "confirmed": True})
            saved = service.search_questions({})["questions"][0]
            self.assertEqual(saved["sources"][0]["ref"], "drop:document:questions.docx")

    def test_invalid_docx_has_actionable_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "broken.docx"
            source.write_bytes(b"not-a-docx")
            service = Service(root / "data")
            with self.assertRaisesRegex(ValueError, "DOCX"):
                service.preview_question_import({"path": str(source), "format": "docx", "source_name": "错误文档", "usage_note": "测试"})
    def test_docx_dtd_deep_nesting_and_pdf_pixel_budget(self):
        from types import SimpleNamespace
        from gk_coach.documents import pdf_render_scale
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = Service(root / "data")
            source = root / "entity.docx"
            write_docx(source)
            with zipfile.ZipFile(source) as archive:
                members = {name: archive.read(name) for name in archive.namelist()}
            members["word/document.xml"] = b"<!DOCTYPE w:document [<!ENTITY expanded 'text'>]>" + members["word/document.xml"]
            with zipfile.ZipFile(source, "w") as archive:
                for name, data in members.items():
                    archive.writestr(name, data)
            with self.assertRaisesRegex(ValueError, "DTD"):
                service.preview_question_import({"path": str(source), "format": "docx", "source_name": "DTD 测试", "usage_note": "测试"})
            nested = root / "nested.docx"
            body = "<w:p>" + "<w:r>" * 205 + "<w:t>深层文本</w:t>" + "</w:r>" * 205 + "</w:p>"
            document = f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
            with zipfile.ZipFile(nested, "w") as archive:
                archive.writestr("word/document.xml", document)
            with self.assertRaisesRegex(ValueError, "嵌套"):
                service.preview_question_import({"path": str(nested), "format": "docx", "source_name": "嵌套测试", "usage_note": "测试"})
            page = SimpleNamespace(rect=SimpleNamespace(width=6000, height=6000))
            scale = pdf_render_scale(page)
            self.assertLessEqual((6000 * scale) ** 2, 4_000_000)
            self.assertLessEqual(6000 * scale, 4096)


if __name__ == "__main__":
    unittest.main()
