"""从项目根运行 python -B -m unittest discover -s tests -p test_extract.py。"""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.extract import extract


class ExtractTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def source(self, ext, content):
        path = self.root / ("样本." + ext)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def test_plain_text_keeps_blank_lines_whitespace_and_bom_free_coordinates(self):
        for ext, bom in [("txt", ""), ("MD", "\ufeff")]:
            with self.subTest(ext=ext):
                path = self.source(ext, bom + "\r\n\t标题  \r\n\r正文\n\n")
                original = path.read_bytes()
                self.assertEqual(extract(path), (["", "\t标题  ", "", "正文", ""], []))
                self.assertEqual(path.read_bytes(), original)

    def test_unusual_separators_cannot_add_review_lines(self):
        lines, warnings = extract(self.source("md", "前\u2028后\n末尾"))
        self.assertEqual(lines, [r"前\u2028后", "末尾"])
        self.assertTrue(warnings)
        self.assertEqual("\n".join(lines).splitlines(), lines)

    def test_csv_multiline_uses_physical_range_and_preserves_strings(self):
        path = self.source("CSV", '\ufeff编号,内容\r\n001,"前,半\r\n后""半"\r\n\r\n002,末尾\r\n')
        lines, warnings = extract(path)
        self.assertFalse(warnings)
        self.assertEqual(lines, [
            '[CSV 第 1 行] ["编号", "内容"]',
            r'[CSV 第 2-3 行] ["001", "前,半\r\n后\"半"]',
            '[CSV 第 5 行] ["002", "末尾"]',
        ])

    def test_tsv_keeps_empty_cells_and_flags_inconsistent_rows(self):
        lines, warnings = extract(self.source("tsv", "甲\t乙\t丙\nA\t\tC\nD\tE\n"))
        self.assertEqual(lines[1], '[TSV 第 2 行] ["A", "", "C"]')
        self.assertIn("第 3 行", warnings[0])

    def test_json_paths_preserve_types_decimals_and_escapes(self):
        path = self.source("json", r'{"条目":[1.2300e+99, "001", false, "多\n行", "\u4e2d"]}')
        lines, warnings = extract(path)
        self.assertFalse(warnings)
        self.assertEqual(lines, [
            '$["条目"][0] = 1.2300e+99',
            '$["条目"][1] = "001"',
            '$["条目"][2] = false',
            r'$["条目"][3] = "多\n行"',
            '$["条目"][4] = "中"',
        ])

    def test_jsonl_positions_and_bad_records(self):
        lines, warnings = extract(self.source("jsonl", '{"名":"甲"}\n\n{"名":"乙"}\n'))
        self.assertEqual(lines[1], '[JSONL 第 3 行] $["名"] = "乙"')
        self.assertIn("第 2 行", warnings[0])
        with self.assertRaisesRegex(ValueError, "第 2 行"):
            extract(self.source("jsonl", '{"名":"甲"}\n{"名":}'))
        with self.assertRaisesRegex(ValueError, "重复键"):
            extract(self.source("json", '{"x":1,"x":2}'))

    def test_unusable_material_never_succeeds_silently(self):
        with self.assertRaises(ValueError):
            extract(self.root / "不存在.txt")
        for ext, content in [
            ("txt", b""), ("txt", b"\xff"), ("txt", b"a\0b"), ("md", "\ufeff \n\t"),
            ("csv", ",,\n,,\n"), ("csv", 'x,"未闭合'), ("tsv", "\t\n"),
            ("json", "NaN"), ("json", r'"\ud800"'), ("jsonl", "\n\n"), ("bin", "abc"),
            ("pdf", b"%PDF-1.7\nbroken\n%%EOF"), ("docx", b"broken"), ("xlsx", b"broken"),
        ]:
            with self.subTest(ext=ext, content=content), self.assertRaises(ValueError):
                extract(self.source(ext, content))
        for value in ("null", "[]", "{}", '""'):
            with self.subTest(value=value):
                _, warnings = extract(self.source("json", value))
                self.assertTrue(warnings)

    def test_missing_optional_packages_are_named(self):
        with patch("tools.extract.import_module", side_effect=ImportError):
            for ext, package in [("pdf", "pypdf"), ("docx", "python-docx"), ("xlsx", "openpyxl")]:
                with self.subTest(ext=ext), self.assertRaisesRegex(ValueError, package):
                    extract(self.source(ext, b"data"))
            self.assertEqual(extract(self.source("txt", "仍可读")), (["仍可读"], []))

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "可选依赖 pypdf 未安装")
    def test_pdf_blank_pages_and_page_coordinates(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        path = self.root / "样本.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(str(path))
        with self.assertRaisesRegex(ValueError, "OCR"):
            extract(path)
        page = writer.add_blank_page(width=200, height=200)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 10 120 Td (Evidence) Tj ET")
        page[NameObject("/Contents")] = stream
        writer.write(str(path))
        lines, warnings = extract(path)
        self.assertEqual(lines, ["[PDF 第 2 页] Evidence"])
        self.assertTrue(any("第 1 页" in item for item in warnings))

    @unittest.skipUnless(importlib.util.find_spec("docx"), "可选依赖 python-docx 未安装")
    def test_docx_document_order_and_coordinates(self):
        import docx

        path = self.root / "样本.docx"
        document = docx.Document()
        document.save(str(path))
        with self.assertRaisesRegex(ValueError, "非空内容"):
            extract(path)
        document.add_paragraph("")
        document.add_paragraph("前\n文")
        document.add_table(rows=2, cols=2).cell(1, 1).text = "表内"
        document.add_paragraph("后文")
        document.save(str(path))
        lines, warnings = extract(path)
        self.assertTrue(warnings)
        self.assertEqual(lines, [
            r'[DOCX 第 2 段] "前\n文"',
            '[DOCX 表 1 第 2 行] ["", "表内"]',
            '[DOCX 第 3 段] "后文"',
        ])

    @unittest.skipUnless(importlib.util.find_spec("openpyxl"), "可选依赖 openpyxl 未安装")
    def test_xlsx_sparse_cells_hidden_sheet_and_formula(self):
        import openpyxl

        path = self.root / "样本.xlsx"
        book = openpyxl.Workbook()
        book.save(path)
        with self.assertRaisesRegex(ValueError, "非空内容"):
            extract(path)
        book.active.title = "数据"
        book.active["A2"] = 0
        book.active["C2"] = "一\n二"
        book.active["D4"] = "=SUM(A1:A3)"
        sheet = book.create_sheet("附表")
        sheet.sheet_state = "hidden"
        sheet["B8"] = False
        book.save(path)
        book.close()
        lines, warnings = extract(path)
        self.assertTrue(any("公式" in item for item in warnings))
        self.assertEqual(lines, [
            r'[XLSX 工作表 "数据" 第 2 行] A2=0 | C2="一\n二"',
            '[XLSX 工作表 "数据" 第 4 行] D4="=SUM(A1:A3)"',
            '[XLSX 工作表 "附表" 第 8 行] B8=false',
        ])


if __name__ == "__main__":
    unittest.main()
