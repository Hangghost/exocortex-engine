#!/usr/bin/env python3
"""Rebuild a text-based PDF as an editable DOCX (paragraphs and tables) with pdf2docx.

Usage:
    <python> pdf_to_editable.py <input.pdf> [-o <out.docx>] [--overwrite]

Prints one tab-separated line: DOCX_OK, the path, bytes, text characters, tables. A second
line starting with WARN follows when the DOCX holds no text at all.

Exit codes: 0 written; 1 conversion failed; 2 bad arguments; 5 a package is missing.
Nothing is written unless every page converts, and nothing is sent anywhere.
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parent.parent / "requirements.txt"
EXIT_MISSING_DEPENDENCY = 5
TEXT_RUN = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")
TABLE = re.compile(r"<w:tbl>")


def load_converter():
    try:
        from pdf2docx import Converter
    except ImportError as exc:
        print(f"Missing package ({exc.name}). Nothing is installed automatically; run this and retry:\n"
              f'"{sys.executable}" -m pip install -r "{REQUIREMENTS}"', file=sys.stderr)
        sys.exit(EXIT_MISSING_DEPENDENCY)
    return Converter


def default_output(pdf: Path) -> Path:
    return pdf.with_name(f"{pdf.stem}_editable.docx")


def docx_stats(path: Path) -> tuple[int, int]:
    """Non-blank text characters and tables in the body of a DOCX."""
    with zipfile.ZipFile(path) as archive:
        body = archive.read("word/document.xml").decode("utf-8")
    chars = sum(len("".join(run.split())) for run in TEXT_RUN.findall(body))
    return chars, len(TABLE.findall(body))


def convert(pdf: Path, out: Path) -> None:
    """Convert every page, or raise and leave ``out`` untouched."""
    converter_class = load_converter()
    logging.getLogger().setLevel(logging.WARNING)  # the import turns per-page progress logging on
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".pdf-to-editable-",
                                     ignore_cleanup_errors=True) as scratch:
        partial = Path(scratch) / "partial.docx"
        converter = converter_class(str(pdf))
        try:
            # The library's default drops a page that fails and still reports success.
            converter.convert(str(partial), ignore_page_error=False)
        finally:
            converter.close()
        os.replace(partial, out)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Piped output on Windows defaults to an ANSI code page that cannot print every path.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description="Rebuild a text-based PDF as an editable DOCX.")
    parser.add_argument("pdf", type=Path, help="source PDF")
    parser.add_argument("-o", "--output", type=Path,
                        help="output .docx (default: <name>_editable.docx next to the PDF)")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing output file")
    args = parser.parse_args(argv)

    pdf = args.pdf.expanduser()
    if not pdf.is_file():
        parser.error(f"file not found: {pdf}")
    if pdf.suffix.lower() != ".pdf":
        parser.error(f"not a PDF: {pdf}")
    out = (args.output or default_output(pdf)).expanduser()
    if out.suffix.lower() != ".docx":
        parser.error(f"the output must end in .docx: {out}")
    if out.exists() and not args.overwrite:
        parser.error(f"output exists: {out} (choose another -o, or pass --overwrite)")

    try:
        convert(pdf, out)
    except Exception as exc:  # the library raises its own types and PyMuPDF's
        print(f"Conversion failed, nothing written: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    chars, tables = docx_stats(out)
    print(f"DOCX_OK\t{out}\t{out.stat().st_size} bytes\t{chars} text chars\t{tables} tables")
    if not chars:
        print("WARN\tThe DOCX holds no text. The PDF is probably scanned images, which need OCR first.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
