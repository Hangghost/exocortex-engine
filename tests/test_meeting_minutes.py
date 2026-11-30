"""meeting-minutes: the template, the files the skill points at and the optional PDF step.
Synthetic data only; the rendering test is skipped without playwright and its Chromium.

A sample transcript for a manual run:
    <python> tests/test_meeting_minutes.py --write-sample <dir>
"""
from __future__ import annotations

import contextlib
import http.server
import importlib.util
import io
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "plugins/exo-docs/skills/meeting-minutes"
SCRIPT = SKILL / "scripts/html_to_pdf.py"
TEMPLATE = SKILL / "assets/meeting-minutes.template.html"
# Fictional meeting. It plants one case for each credibility rule: speakers without labels, a
# name read from a nickname, a number that may have lost a digit, a missing deadline, a
# decision that hangs on someone absent, and a remark attributed second-hand.
SAMPLE_TRANSCRIPT = """\
# 逐字稿（合成資料）：月光社區圖書館 × 河畔合唱團 場地合作討論
出席名單（行事曆）：林知秋（圖書館）、周映彤（圖書館）、許望舒（合唱團）、JT（合唱團）

[00:00:12] 說話者A：今天要定兩件事，閱覽室能不能借給你們練唱，還有借用費怎麼算。
[00:01:05] 說話者B：我們團長講的是，每週三晚上一定要，不然人湊不齊。
[00:02:40] 說話者A：週三可以，但閉館後沒有人可以開門，這要看周映彤能不能排班，她今天沒來。
[00:04:18] 說話者B：費用我們最多每次三百，超過就得回去開會。
[00:05:02] 說話者C：借用代碼我記得是 4021，之前舊系統是五碼，我不確定。
[00:06:30] 說話者A：那就先這樣，場地原則上可以，條件是有人排班。我下週把借用辦法寄給你們。
[00:07:11] 說話者B：我回去問鋼琴能不能放在你們那邊。
[00:08:45] 說話者C：消防那邊上次說超過三十人要另外申請，我們現在大概三十四個人。
"""

spec = importlib.util.spec_from_file_location("html_to_pdf", SCRIPT)
tool = importlib.util.module_from_spec(spec)
with mock.patch.object(sys, "dont_write_bytecode", True):
    spec.loader.exec_module(tool)


class Template(unittest.TestCase):
    def setUp(self):
        self.text = TEMPLATE.read_text(encoding="utf-8")

    def test_it_is_a_utf8_document_with_slots(self):
        self.assertTrue(self.text.startswith("<!doctype html>"))
        self.assertIn('<meta charset="utf-8">', self.text)
        self.assertIn("SLOT_", self.text)

    def test_opening_it_requests_nothing(self):
        self.assertNotRegex(self.text, r"(?i)https?://|<script|<link|@import|url\(")

    def test_navigation_matches_the_sections(self):
        sections = re.findall(r'<section id="(s\d+)">', self.text)
        self.assertEqual(re.findall(r'<a href="#(s\d+)">', self.text), sections)
        self.assertEqual(len(sections), 8)

    def test_the_provenance_footer_leaves_every_claim_to_be_filled_in(self):
        footer = self.text[self.text.index("<footer>") : self.text.index("</footer>")]
        items = re.findall(r"<li>(.*?)</li>", footer, re.S)
        self.assertEqual(len(items), 5)
        for item in items:
            self.assertIn("SLOT_", item)

    def test_dark_colours_never_reach_print(self):
        for rule in ("(prefers-color-scheme:dark)", ':root[data-theme="dark"]'):
            before = self.text[: self.text.index(rule)]
            self.assertRegex(before[-40:], r"@media screen(\s*\{\s*| and )$")

    def test_files_the_skill_points_at_exist(self):
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        paths = re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([\w./-]+)", skill)
        self.assertGreaterEqual(len(set(paths)), 4)
        for rel in paths:
            self.assertTrue((SKILL / rel).is_file(), rel)


class PdfStep(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.html = self.dir / "minutes.html"
        self.html.write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")

    def run_tool(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = tool.main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue()

    def test_bad_arguments_are_refused(self):
        note = self.dir / "note.md"
        note.write_text("x", encoding="utf-8")
        for args, expected in (
            ((str(self.dir / "no.html"),), "找不到檔案"),
            ((str(note),), "必須是 .html"),
            ((str(self.html), "-o", str(self.html)), "必須是 .pdf"),
        ):
            with self.subTest(expected=expected):
                code, output = self.run_tool(*args)
                self.assertEqual(code, 2, output)
                self.assertIn(expected, output)

    def test_a_missing_package_prints_both_install_commands(self):
        # -S leaves site-packages off the path, so the package is missing on every machine.
        proc = subprocess.run([sys.executable, "-S", "-B", str(SCRIPT), str(self.html)],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 5, proc.stderr)
        # The interpreter is quoted as it reports itself, which under -S may be another path to it.
        requirements = re.escape(f'"{SKILL / "requirements.txt"}"')
        self.assertRegex(proc.stderr, '"[^"\n]*python[^"\n]*" -m pip install -r ' + requirements)
        self.assertRegex(proc.stderr, '"[^"\n]*python[^"\n]*" -m playwright install chromium')
        self.assertEqual([p.name for p in self.dir.iterdir()], ["minutes.html"])

    def test_renders_a_pdf_without_touching_the_network(self):
        requests: list[str] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_response(404)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}"
        extra = f'<img src="{url}/pixel.png"><script src="{url}/script.js"></script></body>'
        self.html.write_text(self.html.read_text(encoding="utf-8").replace("</body>", extra), encoding="utf-8")

        code, output = self.run_tool(str(self.html))
        if code == 5:
            self.skipTest("缺 playwright 或 Chromium（見 skill 的 requirements.txt），略過")
        self.assertEqual(code, 0, output)
        self.assertTrue((self.dir / "minutes.pdf").read_bytes().startswith(b"%PDF"))
        self.assertIn("WARN\t", output)
        self.assertEqual(requests, [])


if __name__ == "__main__":
    if "--write-sample" in sys.argv:
        target = Path(sys.argv[sys.argv.index("--write-sample") + 1])
        target.mkdir(parents=True, exist_ok=True)
        (target / "library-choir-transcript.md").write_text(SAMPLE_TRANSCRIPT, encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
        print(target / "library-choir-transcript.md")
    else:
        unittest.main()
