"""pdf-simp-to-trad: synthetic data only. Without the packages in the skill's requirements.txt
only the missing-dependency checks run; everything else is skipped.

A sample input for a manual run (downloads the font into the cache directory):
    <python> tests/test_pdf_simp_to_trad.py --write-sample <dir> --font-cache <dir>
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "plugins/exo-docs/skills/pdf-simp-to-trad"
SCRIPT = SKILL / "scripts/pdf_simp_to_trad.py"
SAMPLE_LINES = ("社区合唱团练习时间表", "请从后门进场，带乐谱与水壶", "发现问题请联络干事")


def load_script():
    spec = importlib.util.spec_from_file_location("pdf_simp_to_trad", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up while it executes
    try:
        with mock.patch.object(sys, "dont_write_bytecode", True):
            spec.loader.exec_module(module)
    except ImportError as exc:
        del sys.modules[spec.name]
        return None, exc.name
    return module, None


tool, MISSING = load_script()


class MissingDependencies(unittest.TestCase):
    def test_prints_the_install_command_and_stops(self):
        # -S leaves site-packages off the path, so the packages are missing on every machine.
        proc = subprocess.run([sys.executable, "-S", "-B", str(SCRIPT), "any.pdf"],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 5, proc.stderr)
        # The interpreter is quoted as it reports itself, which under -S may be another path to it.
        requirements = re.escape(f'"{SKILL / "requirements.txt"}"')
        self.assertRegex(proc.stderr, '"[^"\n]*python[^"\n]*" -m pip install -r ' + requirements)
        self.assertNotIn("Traceback", proc.stderr)


def square_font(shapes: dict[str, tuple[int, int, int, int]]):
    """A TrueType font whose glyph for each character is one rectangle."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    names = {ch: f"uni{ord(ch):04X}" for ch in shapes}
    glyphs = {".notdef": TTGlyphPen(None).glyph()}
    for ch, (x0, y0, x1, y1) in shapes.items():
        pen = TTGlyphPen(None)
        pen.moveTo((x0, y0))
        for point in ((x0, y1), (x1, y1), (x1, y0)):
            pen.lineTo(point)
        pen.closePath()
        glyphs[names[ch]] = pen.glyph()
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(list(glyphs))
    fb.setupCharacterMap({ord(ch): name for ch, name in names.items()})
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({name: (1000, 0) for name in glyphs})
    fb.setupHorizontalHeader(ascent=880, descent=-120)
    fb.setupNameTable({"familyName": "SampleSans", "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    return fb.font


def write_pdf(path: Path, font_path: Path, lines: tuple[str, ...]) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=420, height=300)
    for i, line in enumerate(lines):
        page.insert_text((40, 60 + 40 * i), line, fontsize=20, fontname="F0", fontfile=str(font_path))
    page.draw_line((40, 250), (380, 250))
    doc.save(path)


@unittest.skipUnless(tool, f"缺第三方套件 {MISSING}（見 skill 的 requirements.txt），略過")
class WithDependencies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_array_bfrange_is_parsed_and_survives_a_rewrite(self):
        raw = ("1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
               "2 beginbfrange\n<0001> <0003> [<7B80> <002E> <4F53>]\n<0010> <0011> <0041>\nendbfrange")
        before = {1: "简", 2: ".", 3: "体", 16: "A", 17: "B"}
        self.assertEqual(tool.parse_tounicode(raw), before)
        rebuilt = tool.rewrite_tounicode(raw, {1: ("简", "簡")})
        self.assertEqual(tool.parse_tounicode(rebuilt), {**before, 1: "簡"})

    def test_radicals_are_restored_but_fullwidth_punctuation_is_not(self):
        self.assertEqual(tool.real_char("⻅"), "见")
        self.assertEqual(tool.real_char("⼀"), "一")
        self.assertEqual(tool.real_char("（"), "（")

    def test_overrides_win_over_the_per_character_table(self):
        from opencc import OpenCC

        self.assertEqual(tool.build_conversion({"脏", "体", "a"}, {"脏": "臟"}, OpenCC("s2twp")),
                         {"脏": "臟", "体": "體"})

    def test_default_output_is_never_the_input(self):
        from opencc import OpenCC

        cc = OpenCC("s2twp")
        self.assertEqual(tool.default_output(self.dir / "form.pdf", cc).name, "form_繁體.pdf")
        self.assertEqual(tool.default_output(self.dir / "简历.pdf", cc).name, "簡歷.pdf")

    def run_tool(self, donor, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(tool, "donor_candidates", lambda *_: [("synthetic", donor)]), \
             mock.patch.object(sys, "argv", ["pdf_simp_to_trad.py", *args]), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = tool.main()
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue()

    def test_dry_run_then_conversion_with_the_three_checks(self):
        source = {"简": (100, 100, 500, 700), "体": (300, 0, 900, 400), "字": (200, 200, 800, 600)}
        embedded = self.dir / "sample.ttf"
        square_font(source).save(embedded)
        donor = square_font({**source, "簡": (100, 500, 900, 800), "體": (600, 100, 800, 800)})
        pdf = self.dir / "in.pdf"
        write_pdf(pdf, embedded, ("简体字",))
        original = pdf.read_bytes()
        out = self.dir / "new" / "out.pdf"

        code, text = self.run_tool(donor, str(pdf), "--dry-run")
        self.assertEqual(code, 0, text)
        self.assertIn("简→簡", text)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["in.pdf", "sample.ttf"])

        code, text = self.run_tool(donor, str(pdf), "-o", str(out), "--font-cache", str(self.dir / "cache"),
                                   "--report-dir", str(self.dir / "report"))
        self.assertEqual(code, 0, text)
        for label in ("驗收 A", "驗收 B", "驗收 C"):
            self.assertIn(label, text)
        self.assertTrue((self.dir / "report/diff_p0.png").is_file())
        self.assertEqual(pdf.read_bytes(), original)
        import pymupdf

        with pymupdf.open(out) as converted:
            self.assertEqual(converted[0].get_text().strip(), "簡體字")

    def test_two_embedded_fonts_with_spaced_names_each_keep_their_own_donor(self):
        import pymupdf

        shapes_a = {"简": (100, 100, 500, 700), "体": (300, 0, 900, 400)}
        shapes_b = {"们": (150, 50, 450, 650), "字": (200, 200, 800, 600)}
        target = {"簡": (100, 500, 900, 800), "體": (600, 100, 800, 800), "們": (500, 100, 900, 700)}
        everything = {**shapes_a, **shapes_b, **target}
        # PDF writes the spaces of "Sample Sans Light" as #20; both names start with the same word.
        for file, family, shapes in (("a.ttf", "Sample Sans Light", shapes_a), ("b.ttf", "Sample Sans Bold", shapes_b)):
            font = square_font(shapes)
            font["name"].setName(family, 1, 3, 1, 0x409)
            font["name"].setName(family, 4, 3, 1, 0x409)
            font["name"].setName(family.replace(" ", ""), 6, 3, 1, 0x409)
            font.save(self.dir / file)
        pdf = self.dir / "in.pdf"
        doc = pymupdf.open()
        page = doc.new_page(width=420, height=300)
        page.insert_text((40, 60), "简体", fontsize=20, fontname="F0", fontfile=str(self.dir / "a.ttf"))
        page.insert_text((40, 100), "们字", fontsize=20, fontname="F1", fontfile=str(self.dir / "b.ttf"))
        doc.save(pdf)
        with pymupdf.open(pdf) as src:
            names = [job.base for job in tool.collect_fonts(src)]
        self.assertEqual(sorted(names), ["Sample Sans Bold Regular", "Sample Sans Light Regular"])

        out_text = io.StringIO()
        out = self.dir / "out.pdf"

        # Each font gets a donor holding only the glyphs that font needs, so a donor that is
        # shared or overwritten by name lacks the other font's traditional characters.
        def per_font_donor(_base, needed):
            return [("synthetic", square_font({ch: everything[ch] for ch in needed if ch in everything}))]

        with mock.patch.object(tool, "donor_candidates", per_font_donor), \
             mock.patch.object(sys, "argv", ["pdf_simp_to_trad.py", str(pdf), "-o", str(out),
                                             "--font-cache", str(self.dir / "cache")]), \
             contextlib.redirect_stdout(out_text), contextlib.redirect_stderr(out_text):
            code = tool.main()
        self.assertEqual(code, 0, out_text.getvalue())
        with pymupdf.open(out) as converted:
            self.assertEqual(converted[0].get_text().split(), ["簡體", "們字"])

    def test_refuses_to_write_over_the_input_or_without_a_font_cache(self):
        embedded = self.dir / "sample.ttf"
        square_font({"简": (100, 100, 500, 700)}).save(embedded)
        pdf = self.dir / "in.pdf"
        write_pdf(pdf, embedded, ("简",))
        original = pdf.read_bytes()
        for args, expected in (
            (("-o", str(pdf), "--font-cache", str(self.dir)), "不覆蓋原檔"),
            ((), "--font-cache"),
            (("--font-cache", "${UNSET}/fonts"), "--font-cache"),
        ):
            with self.subTest(args=args):
                code, text = self.run_tool(None, str(pdf), *args)
                self.assertEqual(code, 2, text)
                self.assertIn(expected, text)
        self.assertEqual(pdf.read_bytes(), original)


def write_sample(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description="Write a synthetic Simplified Chinese PDF.")
    parser.add_argument("--write-sample", type=Path, required=True)
    parser.add_argument("--font-cache", type=Path, required=True)
    args = parser.parse_args(argv)
    if tool is None:
        parser.error(f"missing package {MISSING}")
    from fontTools.varLib.instancer import instantiateVariableFont

    tool.CACHE = args.font_cache
    chars = set("".join(SAMPLE_LINES))
    small = tool._subset(tool.fetch_donor("NotoSansSC"), chars)
    args.write_sample.mkdir(parents=True, exist_ok=True)
    font = args.write_sample / "sample-font.ttf"
    instantiateVariableFont(small, {"wght": 400}, updateFontNames=False).save(font)
    pdf = args.write_sample / "choir-schedule-simplified.pdf"
    write_pdf(pdf, font, SAMPLE_LINES)
    print(pdf)


if __name__ == "__main__":
    if "--write-sample" in sys.argv:
        sys.stdout.reconfigure(encoding="utf-8")
        write_sample(sys.argv[1:])
    else:
        unittest.main()
