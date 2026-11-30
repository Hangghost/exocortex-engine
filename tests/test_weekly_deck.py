"""``exocortex_engine.weekly_deck``: the HTML and plain-text renderers (synthetic data only)."""
from __future__ import annotations

import copy
import re
import unittest
from html.parser import HTMLParser

import _workspace  # noqa: F401  (puts src/ on sys.path)
from exocortex_engine.weekly_deck import render_html, render_md

REPORT = {
    "week": "2026-W11", "start": "2026-03-09", "end": "2026-03-15", "generated": "2026-03-13",
    "summary": ["Kite frame is ready"],
    "projects": [
        {"name": "alpha", "baseline": "2026-W09", "progress": ["glued the spars"], "risks": [], "next": ["fly it"],
         "items": [{"title": "Order string", "state": "gone", "note": None},
                   {"title": "Paint the tail", "state": "new", "note": None},
                   {"title": "Build the frame", "state": "done", "note": "passed the shake test"},
                   {"title": "Sew the sail", "state": "ongoing", "note": None}]},
        {"name": "beta", "baseline": None, "progress": [], "risks": ["wind"], "next": [], "items": []},
    ],
}


class Tags(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.attrs: set[str] = set()
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs.update(name for name, _ in attrs)


class Deck(unittest.TestCase):
    def test_html_is_self_contained(self):
        page = render_html(REPORT)
        self.assertNotIn("http", page)
        for pattern in (r"\bsrc\s*=", r"\bhref\s*=", r"url\(", r"@import"):
            self.assertIsNone(re.search(pattern, page), pattern)
        parsed = Tags(page)
        self.assertFalse({"link", "img", "iframe", "object", "embed"} & set(parsed.tags))
        self.assertEqual(parsed.tags.count("section"), 4)  # cover, highlights, one per project
        for needle in ("@media print", "ArrowRight", "PageDown", '<meta charset="utf-8">'):
            self.assertIn(needle, page)

    def test_all_text_is_escaped(self):
        report = copy.deepcopy(REPORT)
        hostile = '<img src="http://example.invalid/x"> & </script><script>alert(1)</script>'
        report["summary"] = [hostile]
        project = report["projects"][0]
        project["name"] = hostile
        project["progress"] = project["risks"] = project["next"] = [hostile]
        project["items"] = [{"title": hostile, "state": "new", "note": hostile}]
        page = render_html(report)
        parsed = Tags(page)
        self.assertNotIn("img", parsed.tags)
        self.assertEqual(parsed.tags.count("script"), 1)
        self.assertFalse({"src", "href"} & parsed.attrs)
        self.assertEqual(page.count("</script>"), 1)
        self.assertIn("&lt;img src=&quot;", page)
        text = render_md(report)
        self.assertNotRegex(text, r"(?<!\\)<")
        report["summary"] = ["![x](picture) and\ntwo\x00lines"]
        self.assertIn("- !\\[x](picture) and two lines", render_md(report))

    def test_labels_order_and_baselines(self):
        text = render_md(REPORT)
        self.assertEqual(re.findall(r"^- \[(.+?)\] (.+)$", text, re.M), [
            ("完成", "Build the frame — passed the shake test"), ("進行中", "Sew the sail"),
            ("新增", "Paint the tail"), ("本週移出清單", "Order string")])
        page = render_html(REPORT)
        for out in (page, text):
            for needle in ("比對基準：2026-W09", "首次，無比對基準", "（本週清單沒有條目）", "（無）",
                           "2026-03-09 – 2026-03-15", "產出日：2026-03-13"):
                self.assertIn(needle, out)
        self.assertLess(page.index("Build the frame"), page.index("Order string"))

    def test_same_input_same_bytes(self):
        again = copy.deepcopy(REPORT)
        self.assertEqual(render_html(REPORT), render_html(again))
        self.assertEqual(render_md(REPORT), render_md(again))
        for out in (render_html(REPORT), render_md(REPORT)):
            self.assertNotIn("\r", out)
            self.assertTrue(out.endswith("\n"))


if __name__ == "__main__":
    unittest.main()
