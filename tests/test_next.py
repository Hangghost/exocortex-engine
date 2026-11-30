"""``exocortex_engine.next_items``: the ``/exo:next`` inventory (synthetic data only: every
name and word below is made up)."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest

from _workspace import WorkspaceCase

from exocortex_engine import project_md
from exocortex_engine.next_items import SYNTHESIZE_AT, next_steps

ROADMAP = """\
project: alpha
revised: 2026-03-01
revised_by: synthetic
since: 2026-03-01
now:
  - build-core
  - old-step
phases:
  - id: p-zero
    title: Zero phase
    state: done
  - id: p-one
    title: First phase
    state: now
  - id: p-two
    title: Later phase
    state: later
lines:
  - id: impl
    title: Implementation
    clearer: me, by writing code
  - id: ask
    title: Decisions
    clearer: me, by deciding
tasks:
  - id: old-step
    title: Old step
    line: impl
    phase: p-zero
    status: done
  - id: build-core
    title: Build the core
    line: impl
    phase: p-one
    status: open
    due: 2026-03-05
  - id: pick-format
    title: Pick the format
    line: ask
    phase: p-one
    status: open
    after: [build-core, old-step]
  - id: ship-docs
    title: Ship the docs
    line: impl
    phase: p-two
    status: open
"""

PROJECT = (
    "---\nlast_updated: 2026-03-01\nstatus: active\nl0: alpha summary\n---\n\n# Alpha\n\n"
    "## 目標 / 動機\n\ngoal\n\n## 現況\n\nnow\n\n## 下一步\n\n{body}\n## 環境\n\nnone\n"
)

TODOS = (
    "# Todos\n\n## Active\n\n"
    "- [ ] [ready][project:alpha][ticket:build-core][added:2026-03-01] **Core from the inbox** — one line\n"
    "  - detail\n"
    "- [ ] [discuss-first][project:alpha][ticket:loose-end][due:2026-03-11] **A loose end**\n"
    "- [ ] [ready][project:other][ticket:not-ours] **Somebody else's**\n"
    "- [ ] [project:alpha] **No ticket here**\n"
    "\n## Done\n\n### 2026-03-02\n\n- [x] [project:alpha][ticket:gone] **Finished**\n"
)


class NextStepsParsing(unittest.TestCase):
    def test_what_counts(self):
        body = (
            "intro text\n> quote\n- [ ] open one\n  sub line\n- [x] checked\n- ~~struck~~ (done)\n"
            "- <!-- 待填入 -->\n<!--\n- in a comment\n-->\n### Later\n\n1. numbered build-core\n"
            "<details>\n<summary>old</summary>\n\n- hidden\n</details>\n```\n- in code\n```\n"
            "* star item\n  - nested is body\n"
        )
        got = next_steps(body)
        self.assertEqual([s["title"] for s in got], ["open one", "numbered build-core", "star item"])
        self.assertEqual(got[0]["raw"], "- [ ] open one\n  sub line")
        self.assertEqual([s["heading"] for s in got], [None, "Later", "Later"])
        self.assertEqual(got[2]["raw"], "* star item\n  - nested is body")
        self.assertEqual(next_steps(None), [])
        self.assertEqual(next_steps("<!-- 待填入 -->\n"), [])

    def test_prose_is_one_item(self):
        prose = "### Later\n\n> quote\n\n先把風箏骨架做完，再縫帆。\n之後試飛。\n"
        self.assertEqual(next_steps(prose), [
            {"title": "先把風箏骨架做完，再縫帆。", "heading": None, "raw": prose.strip()}])
        self.assertEqual(next_steps("- <!-- 待填入 -->\nbuild it\n")[0]["title"], "build it")
        self.assertEqual(next_steps("✅ built the frame\nnow the sail\n")[0]["title"], "now the sail")
        for nothing in ("### only a heading\n> a quote\n", "| a | b |\n", "短期：\n**Phase 2**\n",
                        "✅ all of it\n", "<details>\nold\n</details>\n", "```\ncode\n```\n"):
            self.assertEqual(next_steps(nothing), [], nothing)
        # a list, finished or not, is a list: the prose around it is not an item
        self.assertEqual(next_steps("intro\n- [x] done\n"), [])

    def test_finished_marks(self):
        body = ("- [x] boxed\n- ✅ ticked\n- **✅ bold tick**\n- [ ] ✅ ticked in a box\n- ~~struck~~\n"
                "- ~~noted~~（2026-03-01）\n- ~~half~~ still to do\n- trailing ✅\n")
        self.assertEqual([s["title"] for s in next_steps(body)], ["trailing ✅"])
        self.assertEqual([s["closed"] for s in next_steps(body, include_closed=True)], [
            "checkbox", "checkmark", "checkmark", "checkmark", "strikethrough", "strikethrough",
            "partial-strikethrough", None])

    def test_board_and_next_agree(self):
        cases = {
            "先把週報的契約寫完，再派實作。": "先把週報的契約寫完，再派實作。",
            "- [x] done-one\n- open-two\n": "open-two",
            "- ✅ marked\n- ~~struck~~\n- open\n": "open",
            "- **Ship it**\n- later\n": "**Ship it**",
            "- [x] only done\n": None,
        }
        for body, want in cases.items():
            steps = next_steps(body)
            self.assertEqual(project_md.first_actionable(body), want, body)
            self.assertEqual(steps[0]["title"] if steps else None, want, body)
        # an item that only introduces its sub-items shows the first open one
        self.assertEqual(project_md.first_actionable("- this week:\n  - [x] a\n  - b\n- c\n"), "b")
        self.assertEqual(project_md.first_actionable("- " + "x" * 200), "x" * 79 + "…")


class NextCli(WorkspaceCase):
    def nx(self, *args: str, today: str = "2026-03-10"):
        cmd = [sys.executable, "-m", "exocortex_engine.next_items", *args, "--today", today]
        proc = subprocess.run(cmd, cwd=self.ws, env=self.env, capture_output=True, text=True, encoding="utf-8")
        return proc

    def nx_json(self, *args: str, **kw) -> tuple[int, dict]:
        proc = self.nx(*args, "--json", **kw)
        return proc.returncode, json.loads(proc.stdout)

    def on_main(self, files: dict) -> None:
        for path, text in files.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "fixture")

    def on_project(self, files: dict) -> None:
        self.git("switch", "-q", "project/alpha")
        self.on_main(files)
        self.git("switch", "-q", "main")

    def body(self, *items: str) -> str:
        return "".join(f"- {i}\n" for i in items)

    def check_counts(self, data: dict) -> None:
        total = sum(r["count"] or 0 for r in data["source_summary"]) - data["merged"]
        self.assertEqual(total, data["count"])
        self.assertEqual(data["count"], len(data["items"]))
        self.assertEqual(sum(g["count"] for g in data["groups"]), data["count"])
        self.assertEqual(len({i["key"] for i in data["items"]}), data["count"])

    # ---- show ----

    def test_with_roadmap(self):
        self.on_project({
            "projects/alpha/ROADMAP.yaml": ROADMAP,
            "projects/alpha/PROJECT.md": PROJECT.format(body=self.body("Wire build-core into CI", "Write a blog post")),
        })
        self.on_main({"inbox/todos.md": TODOS})
        before, status = self.refs(), self.status()
        code, d = self.nx_json("show", "alpha")
        self.assertEqual((code, d["result"]), (0, "ok"), d)
        self.assertEqual((self.refs(), self.status()), (before, status))
        self.assertTrue(d["has_roadmap"])
        self.assertFalse(d["any_failed"])
        self.assertEqual({s["source"]: s["state"] for s in d["sources"]},
                         {"roadmap": "ok", "next_step": "ok", "todo": "ok"})
        self.assertEqual([g["title"] for g in d["groups"]],
                         ["First phase", "Later phase", "待辦（未排入規劃）", "下一步（未排入 ROADMAP）"])
        items = {i["key"]: i for i in d["items"]}
        self.assertEqual(list(items), ["build-core", "pick-format", "ship-docs", "loose-end", "todo-3", "next-2"])
        core = items["build-core"]
        self.assertEqual(core["origin"], "roadmap+next_step+todo")
        self.assertEqual([a["source"] for a in core["also"]], ["next_step", "todo"])
        self.assertEqual((core["now_rank"], core["tag"], core["overdue"]), (1, "📅", True))
        self.assertEqual(core["clearer"], "me, by writing code")
        self.assertIn("due: 2026-03-05", core["raw"])
        self.assertEqual(items["pick-format"]["after_open"], ["build-core"])
        self.assertEqual(items["loose-end"]["tag"], "📅")
        self.assertFalse(items["loose-end"]["overdue"])
        self.assertEqual(d["merged"], 2)
        self.assertEqual(d["count"], 6)
        self.check_counts(d)
        self.assertEqual({h["rule"]: h["objects"] for h in d["hygiene"]},
                         {"now-not-open": ["old-step"], "item-overdue": ["build-core"]})
        summary = {r["source"]: r for r in d["source_summary"]}
        self.assertEqual(summary["roadmap"]["breakdown"], [{"label": "impl", "count": 2}, {"label": "ask", "count": 1}])
        self.assertEqual(summary["todo"]["breakdown"],
                         [{"label": "ready", "count": 1}, {"label": "discuss-first", "count": 1}, {"label": "未標", "count": 1}])
        self.assertFalse(d["suggest_synthesize"])
        self.assertEqual(d["now"], ["build-core", "old-step"])
        self.assertEqual([ln["id"] for ln in d["lines"]], ["impl", "ask"])
        # the loose-end todo is overdue a day later, and the human output says so
        _, later = self.nx_json("show", "alpha", today="2026-03-12")
        self.assertEqual({h["rule"]: h["objects"] for h in later["hygiene"]}["item-overdue"], ["build-core", "loose-end"])
        proc = self.nx("show", "alpha")
        self.assertEqual(proc.stdout.splitlines()[0], "result: ok")
        self.assertIn("- build-core [roadmap+next_step+todo] Build the core due 2026-03-05 (overdue)", proc.stdout)

    def test_without_roadmap(self):
        self.on_project({"projects/alpha/PROJECT.md": PROJECT.format(body=self.body("one", "two"))})
        self.on_main({"inbox/todos.md": TODOS})
        code, d = self.nx_json("show", "alpha")
        self.assertEqual(code, 0)
        self.assertFalse(d["has_roadmap"])
        self.assertEqual(d["roadmap_state"], "absent")
        self.assertEqual([g["title"] for g in d["groups"]], ["下一步", "待辦"])
        self.assertEqual([i["key"] for i in d["items"]], ["next-1", "next-2", "build-core", "loose-end", "todo-3"])
        self.assertEqual(d["merged"], 0)
        self.check_counts(d)
        self.assertFalse(d["suggest_synthesize"])
        many = self.body(*[f"step {n}" for n in range(SYNTHESIZE_AT - 3)])
        self.on_project({"projects/alpha/PROJECT.md": PROJECT.format(body=many)})
        _, d = self.nx_json("show", "alpha")
        self.assertEqual(d["count"], SYNTHESIZE_AT)
        self.assertTrue(d["suggest_synthesize"])
        self.assertIn("consider /exo:roadmap alpha synthesize", self.nx("show", "alpha").stdout)

    def test_broken_roadmap(self):
        many = self.body(*[f"step {n}" for n in range(SYNTHESIZE_AT + 2)])
        self.on_project({
            "projects/alpha/ROADMAP.yaml": ROADMAP.replace("title: Ship the docs", "title: Ship #2 docs"),
            "projects/alpha/PROJECT.md": PROJECT.format(body=many),
        })
        code, d = self.nx_json("show", "alpha")
        self.assertEqual(code, 0)
        src = {s["source"]: s for s in d["sources"]}
        self.assertEqual(src["roadmap"]["state"], "failed")
        self.assertIn("yaml-hash-truncation", src["roadmap"]["note"])
        self.assertTrue(d["any_failed"])
        self.assertFalse(d["has_roadmap"])
        self.assertFalse(d["suggest_synthesize"])
        self.assertEqual([g["title"] for g in d["groups"]], ["下一步"])
        self.assertIsNone({r["source"]: r for r in d["source_summary"]}["roadmap"]["count"])
        self.check_counts(d)

    def test_todo_absent_and_failed(self):
        code, d = self.nx_json("show", "alpha")
        self.assertEqual(code, 0)
        src = {s["source"]: s for s in d["sources"]}
        self.assertEqual((src["todo"]["state"], src["roadmap"]["state"]), ("absent", "absent"))
        self.assertFalse(d["any_failed"])
        self.assertEqual([i["title"] for i in d["items"]], ["do the alpha thing"])
        self.check_counts(d)
        self.on_main({"inbox/todos.md": "# Todos\n\n- [ ] [project:alpha] **no headings**\n"})
        _, d = self.nx_json("show", "alpha")
        self.assertEqual({s["source"]: s["state"] for s in d["sources"]}["todo"], "failed")
        self.assertTrue(d["any_failed"])
        self.check_counts(d)

    def test_todo_reads_todays_content_branch(self):
        self.on_main({"inbox/todos.md": TODOS})
        self.git("switch", "-q", "-c", "content/2026-03-10")
        self.on_main({"inbox/todos.md": TODOS.replace("**A loose end**", "**A loose end, renamed**")})
        self.git("switch", "-q", "main")
        _, d = self.nx_json("show", "alpha")
        self.assertEqual({s["source"]: s.get("ref") for s in d["sources"]}["todo"], "content/2026-03-10")
        self.assertIn("A loose end, renamed", [i["title"] for i in d["items"]])

    def test_prose_next_step_is_counted_by_next_and_board(self):
        self.on_project({"projects/alpha/PROJECT.md": PROJECT.format(body="Finish the kite frame, then sew.\n")})
        code, d = self.nx_json("show", "alpha")
        self.assertEqual(code, 0, d)
        self.assertEqual([i["title"] for i in d["items"]], ["Finish the kite frame, then sew."])
        self.check_counts(d)
        self.assertEqual(self.cli_json("board")[1]["projects"][0]["next"], "Finish the kite frame, then sew.")
        self.on_project({"projects/alpha/PROJECT.md": PROJECT.format(body=self.body("✅ cut", "[x] glue", "sew"))})
        self.assertEqual([i["title"] for i in self.nx_json("show", "alpha")[1]["items"]], ["sew"])
        self.assertEqual(self.cli_json("board")[1]["projects"][0]["next"], "sew")

    # ---- todos on a content branch that has not landed ----

    def todos(self, *tickets: str, done: str = "", project: str = "alpha") -> str:
        active = "".join(f"- [ ] [ready][project:{project}][ticket:{t}] **{t}**\n" for t in tickets)
        finished = f"- [x] [project:{project}][ticket:{done}] **{done}**\n" if done else ""
        return f"# Todos\n\n## Active\n\n{active}\n## Done\n\n{finished}"

    def on_content(self, day: str, text: str) -> None:
        self.git("switch", "-q", "-c", f"content/{day}", "main")
        self.on_main({"inbox/todos.md": text})
        self.git("switch", "-q", "main")

    def test_unlanded_content_todos_are_mentioned_not_counted(self):
        self.on_main({"inbox/todos.md": self.todos("old-one", "closed-on-main")})
        self.on_content("2026-03-08", self.todos("old-one", "closed-on-main", "added-sunday"))
        self.on_content("2026-03-09", self.todos("old-one", "closed-on-main", "added-monday", "added-sunday",
                                                  "finished-since"))
        self.on_main({"inbox/todos.md": self.todos(done="finished-since")
                      .replace("## Active\n\n", "## Active\n\n- [ ] [ready][project:alpha][ticket:old-one] **o**\n")})
        before, status = self.refs(), self.status()
        code, d = self.nx_json("show", "alpha")
        self.assertEqual((code, d["result"]), (0, "ok"), d)
        self.assertEqual((self.refs(), self.status()), (before, status))
        self.assertEqual([(u["branch"], u["count"], u["tickets"]) for u in d["unlanded_todos"]], [
            ("content/2026-03-08", 1, ["added-sunday"]), ("content/2026-03-09", 1, ["added-monday"])])
        self.assertEqual([i["key"] for i in d["items"]], ["next-1", "old-one"])  # not listed, not counted
        self.check_counts(d)
        self.assertIn("1 more open todo(s) on unlanded content/2026-03-08", self.nx("show", "alpha").stdout)
        # the branch of today is the base the inventory reads, not an unlanded past one, and
        # what it already lists is not mentioned again for an earlier branch
        _, d = self.nx_json("show", "alpha", today="2026-03-09")
        self.assertEqual(d["unlanded_todos"], [])
        self.assertLessEqual({"added-monday", "added-sunday"}, {i["key"] for i in d["items"]})
        # nothing to say about another project
        self.assertEqual(self.nx_json("show", "beta")[1]["unlanded_todos"], [])

    def test_unlanded_remote_only_landed_and_unreadable_branches(self):
        self.on_content("2026-03-08", self.todos("only-remote"))
        self.git("push", "-q", "origin", "content/2026-03-08")
        self.git("branch", "-q", "-D", "content/2026-03-08")
        self.on_content("2026-03-09", "# Todos\n\n- [ ] [project:alpha] **no headings**\n")
        code, d = self.nx_json("show", "alpha")
        self.assertEqual(code, 0, d)
        self.assertEqual([(u["date"], u["count"]) for u in d["unlanded_todos"]],
                         [("2026-03-08", 1), ("2026-03-09", None)])
        self.assertIn("no '## Active' heading", d["unlanded_todos"][1]["note"])
        self.assertIn("cannot read the todos on unlanded content/2026-03-09", self.nx("show", "alpha").stdout)
        self.git("branch", "-q", "-D", "content/2026-03-09")
        self.git("branch", "-q", "content/2026-03-08", "origin/content/2026-03-08")
        self.assertEqual(self.cli("land", "content", "2026-03-08").returncode, 0)
        _, d = self.nx_json("show", "alpha")
        self.assertEqual(d["unlanded_todos"], [])
        self.assertIn("only-remote", [i["key"] for i in d["items"]])

    def test_unknown_project(self):
        for cmd in ("show", "target"):
            code, d = self.nx_json(cmd, "alpah")
            self.assertEqual((code, d["result"], d["name"]), (1, "rejected", None), d)
            self.assertEqual(d["suggestions"], ["alpha"])
        self.assertIn("did you mean: alpha?", self.nx("show", "alpah").stdout)
        self.assertEqual(self.nx("show", "Not_Kebab").returncode, 2)
        # /exo:onboard tells a refusal from a missing module by a JSON stdout with `result`
        code, d = self.nx_json("show", "Not_Kebab")
        self.assertEqual((code, d["result"]), (2, "usage-error"), d)

    # ---- target ----

    def test_target(self):
        code, d = self.nx_json("target")
        self.assertEqual((code, d["name"], d["defaulted"]), (0, "alpha", True))
        code, d = self.nx_json("target", "beta")
        self.assertEqual((code, d["name"], d["defaulted"], d["status"]), (0, "beta", False, "completed"))
        index = self.show("main", "projects/INDEX.md").replace(
            "| beta | completed |", "| beta | active |")
        self.on_main({"projects/INDEX.md": index})
        before = self.refs()
        code, d = self.nx_json("target")
        self.assertEqual((code, d["name"], d["active"]), (1, None, ["alpha", "beta"]))
        self.assertEqual(self.refs(), before)
        self.assertEqual(self.nx("version").stdout.splitlines()[0][:9], "version: ")


if __name__ == "__main__":
    unittest.main()
