"""pdf-to-editable: synthetic data only. Without the packages in the skill's requirements.txt
the conversion tests are skipped; argument and missing-dependency checks always run.

A sample input for a manual run:
    <python> tests/test_pdf_to_editable.py --write-sample <dir>
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "plugins/exo-docs/skills/pdf-to-editable"
SCRIPT = SKILL / "scripts/pdf_to_editable.py"
HEADING = "Moonlight Library: Summer Reading Programme"
BODY = "The fictional library opens its reading room every weekday afternoon."
ROWS = (("Week", "Theme", "Seats"), ("One", "Lighthouses", "12"), ("Two", "Comets", "18"))

spec = importlib.util.spec_from_file_location("pdf_to_editable", SCRIPT)
tool = importlib.util.module_from_spec(spec)
with mock.patch.object(sys, "dont_write_bytecode", True):
    spec.loader.exec_module(tool)

try:
    import pdf2docx  # noqa: F401
    import pymupdf
except ImportError as exc:
    MISSING = exc.name
else:
    MISSING = None


def write_pdf(path: Path, pages: int = 1) -> None:
    """A heading, a paragraph and a ruled table on each page; no pages' worth of real data."""
    import pymupdf

    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 90), HEADING, fontsize=15)
        page.insert_text((72, 130), BODY, fontsize=11)
        xs, ys = (72, 200, 380, 460), (170, 200, 230, 260)
        for x in xs:
            page.draw_line((x, ys[0]), (x, ys[-1]))
        for y in ys:
            page.draw_line((xs[0], y), (xs[-1], y))
        for r, row in enumerate(ROWS):
            for c, cell in enumerate(row):
                page.insert_text((xs[c] + 6, ys[r] + 20), cell, fontsize=11)
    doc.save(path)
    doc.close()


class ToolCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_tool(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = tool.main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue()


class Arguments(ToolCase):
    def test_bad_arguments_are_refused(self):
        pdf = self.dir / "in.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        text = self.dir / "in.txt"
        text.write_text("x", encoding="utf-8")
        existing = self.dir / "in_editable.docx"
        existing.write_bytes(b"edited by hand")
        for args, expected in (
            ((str(self.dir / "no.pdf"),), "file not found"),
            ((str(text),), "not a PDF"),
            ((str(pdf), "-o", str(self.dir / "out.pdf")), "must end in .docx"),
            ((str(pdf),), "output exists"),
        ):
            with self.subTest(expected=expected):
                code, output = self.run_tool(*args)
                self.assertEqual(code, 2, output)
                self.assertIn(expected, output)
        self.assertEqual(existing.read_bytes(), b"edited by hand")

    def test_a_missing_package_prints_the_install_command(self):
        pdf = self.dir / "in.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        # -S leaves site-packages off the path, so the package is missing on every machine.
        proc = subprocess.run([sys.executable, "-S", "-B", str(SCRIPT), str(pdf)],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 5, proc.stderr)
        # The interpreter is quoted as it reports itself, which under -S may be another path to it.
        requirements = re.escape(f'"{SKILL / "requirements.txt"}"')
        self.assertRegex(proc.stderr, '"[^"\n]*python[^"\n]*" -m pip install -r ' + requirements)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["in.pdf"])

    def test_text_and_tables_are_counted_from_the_docx_body(self):
        path = self.dir / "x.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", '<w:tbl><w:tblPr/><w:t xml:space="preserve">ab c</w:t>'
                                                  "<w:tab/></w:tbl><w:t>de</w:t>")
        self.assertEqual(tool.docx_stats(path), (5, 1))


@unittest.skipIf(MISSING, f"缺第三方套件 {MISSING}（見 skill 的 requirements.txt），略過")
class Conversion(ToolCase):
    def test_text_and_table_reach_the_docx(self):
        pdf = self.dir / "in.pdf"
        write_pdf(pdf)
        code, output = self.run_tool(str(pdf))
        self.assertEqual(code, 0, output)
        out = self.dir / "in_editable.docx"
        self.assertIn(f"DOCX_OK\t{out}\t", output)
        self.assertNotIn("WARN\t", output)
        with zipfile.ZipFile(out) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
        for expected in ("Moonlight", "reading room", "Lighthouses", "Comets"):
            self.assertIn(expected, body)
        self.assertGreaterEqual(tool.docx_stats(out)[1], 1)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["in.pdf", "in_editable.docx"])

    def test_a_page_without_text_is_warned_about(self):
        pdf = self.dir / "drawing.pdf"
        doc = pymupdf.open()
        doc.new_page().draw_rect((72, 72, 300, 300))
        doc.save(pdf)
        doc.close()
        code, output = self.run_tool(str(pdf))
        self.assertEqual(code, 0, output)
        self.assertIn("WARN\t", output)

    def test_one_failing_page_writes_nothing(self):
        from pdf2docx.page.Page import Page

        pdf = self.dir / "in.pdf"
        write_pdf(pdf, pages=2)
        real = Page.parse

        def parse(page, **kwargs):
            if page.id == 1:
                raise ValueError("synthetic page failure")
            return real(page, **kwargs)

        with mock.patch.object(Page, "parse", parse):
            code, output = self.run_tool(str(pdf))
        self.assertEqual(code, 1, output)
        self.assertIn("nothing written", output)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["in.pdf"])


if __name__ == "__main__":
    if "--write-sample" in sys.argv:
        target = Path(sys.argv[sys.argv.index("--write-sample") + 1])
        target.mkdir(parents=True, exist_ok=True)
        write_pdf(target / "library-programme.pdf", pages=2)
        print(target / "library-programme.pdf")
    else:
        unittest.main()
