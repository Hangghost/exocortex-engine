"""``exocortex_engine.weekly_report``: comparison, guards and the ``/exo:report weekly`` CLI
(synthetic data only: every name and word below is made up)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from _workspace import WorkspaceCase

from exocortex_engine.gitref import ZERO, Git, RefUpdate
from exocortex_engine.next_items import next_steps
from exocortex_engine.weekly_report import baseline_for, compare, dispose, item_key

REPORTS = "contexts/weekly_reports"
NO_SECTION = object()


def entries(body: str) -> list:
    return next_steps(body, include_closed=True)


def before(**states) -> list:
    """Baseline items of project alpha: ``title=state``."""
    return [{"key": item_key("alpha", t), "title": t, "state": s, "evidence": None, "hidden": False}
            for t, s in states.items()]


def states(items: list) -> dict:
    return {i["title"]: i["state"] for i in items}


class Compare(unittest.TestCase):
    def test_without_a_baseline(self):
        items, silent, _ = compare("alpha", entries("- one\n- [x] two\n- ✅ three\n- ~~four~~\n"), None)
        self.assertEqual(states(items), {"one": "listed"})
        self.assertEqual({i["title"]: (i["state"], i["evidence"]) for i in silent}, {
            "two": ("done", "checkbox"), "three": ("done", "checkmark"), "four": ("done", "strikethrough")})

    def test_open_entries_against_a_baseline(self):
        base = before(a="listed", b="new", c="ongoing", d="done", e="gone")
        items, silent, _ = compare("alpha", entries("- a\n- b\n- c\n- d\n- e\n- f\n"), base)
        self.assertEqual(states(items), {"a": "ongoing", "b": "ongoing", "c": "ongoing",
                                         "d": "new", "e": "new", "f": "new"})
        self.assertEqual(silent, [])

    def test_finished_and_missing_entries_against_a_baseline(self):
        base = before(a="listed", b="new", c="ongoing", d="done", e="ongoing", f="done", g="gone", h="listed",
                      i="new", j="gone")
        body = "- [x] a\n- ✅ b\n- ~~c~~ (2026-03-11)\n- [x] d\n- [x] j\n- [x] k\n"
        items, silent, _ = compare("alpha", entries(body), base)
        self.assertEqual({i["title"]: (i["state"], i["evidence"]) for i in items}, {
            "a": ("done", "checkbox"), "b": ("done", "checkmark"), "c": ("done", "strikethrough"),
            "j": ("done", "checkbox"), "k": ("done", "checkbox"),
            "e": ("gone", None), "h": ("gone", None), "i": ("gone", None)})
        self.assertEqual(states(silent), {"d": "done"})  # reported before, only recorded

    def test_markers_do_not_change_identity(self):
        for body in ("- the thing\n", "- [x] **the**  thing\n", "- ✅ the thing\n", "- ~~the thing~~（done）\n",
                     "- **~~the thing~~**\n", "- [ ] the thing ✅\n"):
            items, silent, _ = compare("alpha", entries(body), None)
            self.assertEqual([i["key"] for i in items + silent], [item_key("alpha", "the thing")], body)
        self.assertNotEqual(item_key("alpha", "the thing"), item_key("beta", "the thing"))

    def test_partial_strikethrough_is_never_done(self):
        items, silent, warnings = compare("alpha", entries("- ~~old way~~ new way\n"), before(x="listed"))
        self.assertEqual(states(items), {"old way new way": "new", "x": "gone"})
        self.assertEqual(silent, [])
        self.assertIn("only part of an entry is struck through", warnings[0])

    def test_duplicate_titles_and_prose(self):
        items, _, _ = compare("alpha", entries("- same\n- same\n- same\n"), None)
        key = item_key("alpha", "same")
        self.assertEqual([i["key"] for i in items], [key, f"{key}~2", f"{key}~3"])
        items, _, _ = compare("alpha", entries("先把風箏骨架做完，再縫帆。\n之後試飛。\n"), None)
        self.assertEqual(states(items), {"先把風箏骨架做完，再縫帆。": "listed"})
        self.assertIn("之後試飛。", items[0]["raw"])

    def test_baseline_is_per_project_and_may_skip_weeks(self):
        def snap(**projects):
            return {"projects": [{"name": n, "items": [i]} for n, i in projects.items()]}

        snaps = {"2025-W52": snap(alpha=1, beta=2), "2026-W03": snap(alpha=3), "2026-W09": snap(alpha=4)}
        self.assertEqual(baseline_for(snaps, "alpha", "2026-W09"), ("2026-W03", [3]))
        self.assertEqual(baseline_for(snaps, "beta", "2026-W09"), ("2025-W52", [2]))
        self.assertEqual(baseline_for(snaps, "alpha", "2026-W30"), ("2026-W09", [4]))
        self.assertEqual(baseline_for(snaps, "gamma", "2026-W09"), (None, None))
        self.assertEqual(baseline_for(snaps, "alpha", "2025-W52"), (None, None))

    def test_renaming(self):
        base = before(old="new", older="ongoing")
        items, _, _ = compare("alpha", entries("- renamed\n- [x] finished\n"), base)
        keys = {i["title"]: i["key"] for i in items}
        done = dispose(items, {"renamed": [[keys["old"], keys["renamed"]], [keys["older"], keys["finished"]]]})
        self.assertEqual(states(done), {"renamed": "ongoing", "finished": "done"})
        self.assertEqual([i["renamed_from"] for i in done], [keys["old"], keys["older"]])


class ReportCli(WorkspaceCase):
    def run_cli(self, module: str, *args: str, today: str = "2026-03-05"):
        cmd = [sys.executable, "-m", f"exocortex_engine.{module}", *args, "--today", today, "--json"]
        proc = subprocess.run(cmd, cwd=self.ws, env=self.env, capture_output=True, text=True, encoding="utf-8")
        self.assertTrue(proc.stdout, proc.stderr)
        return proc.returncode, json.loads(proc.stdout)

    def gather(self, *args: str, **kw):
        return self.run_cli("weekly_report", "gather", *args, **kw)

    def render(self, data, *args: str, **kw):
        path = self.tmpfile("input.json", data if isinstance(data, str) else json.dumps(data, ensure_ascii=False))
        return self.run_cli("weekly_report", "render", *args, "--input", path, **kw)

    def answer(self, gathered: dict, **extra) -> dict:
        return {"digest": gathered["digest"], "summary": ["a good week"],
                "projects": {p["name"]: {"progress": ["worked on it"], "risks": [], "next": ["go on"]}
                             for p in gathered["projects"]}, **extra}

    def commit_on(self, ref: str, files: dict, when: str = "") -> None:
        """A commit on ``ref`` (created from main) without touching the checkout."""
        git = Git(self.ws)
        tip = git.rev(ref)
        base = tip or git.rev("refs/heads/main")
        if when:
            os.environ["GIT_COMMITTER_DATE"] = f"{when}T12:00:00"
        try:
            tree = git.build_tree(base, git.blob_changes(files))
            commit = git.commit_tree(tree, [base], "fixture")
        finally:
            os.environ.pop("GIT_COMMITTER_DATE", None)
        git.update_refs([RefUpdate(ref, commit, tip or ZERO)])

    def set_next(self, body, name: str = "alpha", when: str = "") -> None:
        section = "" if body is NO_SECTION else f"## 下一步\n\n{body}\n"
        text = (f"---\nlast_updated: 2026-03-01\nstatus: active\nl0: x\n---\n\n# {name}\n\n"
                f"## 目標 / 動機\n\ng\n\n## 現況\n\nframe half built\n\n{section}")
        self.commit_on(f"refs/heads/project/{name}", {f"projects/{name}/PROJECT.md": text}, when)

    def worklog(self, day: str, progress: str = "- glued the spars", branch: str = "") -> None:
        text = (f"---\nl0: summary-not-for-report\nproject: alpha\ndate: {day}\ntype: update\n---\n\n# log\n\n"
                f"## 09:00\n\n### 進展\n\n{progress}\n\n### 經驗與觀察\n\n- private-observation\n\n### 下一步\n\n- n\n\n"
                "## 17:00\n\n### 進展\n\n- tied the knots\n\n### 經驗與觀察\n\n- private-second\n")
        self.commit_on(f"refs/heads/{branch or 'content/' + day}",
                       {f"contexts/work_logs/{day}_alpha_update.md": text})

    def snapshot(self, week: str, items=(), fmt: int = 1) -> str:
        return json.dumps({"format": fmt, "week": week, "generated": "2026-03-01", "input": {},
                           "projects": [{"name": "alpha", "baseline": None, "items": list(items)}]})

    def reports(self) -> list:
        d = self.ws / REPORTS
        return sorted(p.name for p in d.iterdir()) if d.exists() else []

    def assert_refused(self, result, needle: str) -> None:
        code, data = result
        self.assertEqual((code, data["result"]), (1, "rejected"), data)
        self.assertIn(needle, " ".join(data["messages"]))

    # ---- gather ----

    def test_gather_reads_refs_only_and_leaves_out_observations(self):
        self.set_next("- build the frame\n- [x] buy paper")
        self.worklog("2026-03-03")
        self.worklog("2026-02-27", "- last week")
        self.commit_on("refs/heads/content/2026-03-04", {"inbox/todos.md": "- [ ] inbox-secret\n"})
        self.write("projects/alpha/PROJECT.md", "uncommitted nonsense\n")
        self.write("contexts/work_logs/2026-03-04_alpha_update.md", "---\nproject: alpha\n---\nuncommitted\n")
        refs, status = self.refs(), self.status()
        code, d = self.gather("--project", "alpha")
        self.assertEqual((code, d["result"]), (0, "ok"), d)
        self.assertEqual((self.refs(), self.status()), (refs, status))
        self.assertEqual((d["week"], d["start"], d["end"]), ("2026-W10", "2026-03-02", "2026-03-08"))
        p = d["projects"][0]
        self.assertEqual((p["name"], p["state"], p["ref"], p["baseline"], p["current"]),
                         ("alpha", "ok", "project/alpha", None, "frame half built"))
        self.assertEqual([(i["title"], i["state"]) for i in p["items"]], [("build the frame", "listed")])
        self.assertEqual(p["worklogs"], [{"date": "2026-03-03", "ref": "content/2026-03-03",
                                          "path": "contexts/work_logs/2026-03-03_alpha_update.md",
                                          "progress": "- glued the spars\n- tied the knots"}])
        self.assertIsNone(d["existing"])
        whole = json.dumps(d, ensure_ascii=False)
        for secret in ("private-", "inbox-secret", "summary-not-for-report", "uncommitted", "last week"):
            self.assertNotIn(secret, whole)

    def test_project_list_week_and_noop(self):
        code, d = self.gather()
        self.assertEqual((code, d["active"]), (1, ["alpha"]), d)
        self.assert_refused(self.gather("--project", "nope"), "unknown project")
        for week in ("2026-10", "2026-W54", "2026-W12"):
            self.assertEqual(self.gather("--project", "alpha", "--week", week)[0], 2, week)
        self.set_next("<!-- 待填入 -->")
        code, d = self.gather("--project", "alpha")
        self.assertEqual((code, d["result"], d["suggest_week"]), (0, "noop", None), d)
        _, d = self.gather("--project", "alpha", today="2026-03-09")  # a Monday without work_logs
        self.assertEqual((d["week"], d["suggest_week"]), ("2026-W11", "2026-W10"))
        self.write(f"{REPORTS}/2026-W09.json", self.snapshot("2026-W09"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "an earlier report")
        _, d = self.gather()
        self.assertEqual([p["name"] for p in d["projects"]], ["alpha"])
        self.assertEqual(d["projects"][0]["baseline"], "2026-W09")

    def test_a_past_week_reads_the_list_of_that_week(self):
        self.set_next("- as of week nine", when="2026-02-25")
        self.set_next("- as of week ten", when="2026-03-04")
        _, d = self.gather("--project", "alpha", "--week", "2026-W09")
        self.assertEqual([i["title"] for i in d["projects"][0]["items"]], ["as of week nine"])
        self.assertIn("read as of 2026-W09", " ".join(d["warnings"]))
        _, d = self.gather("--project", "alpha")
        self.assertEqual([i["title"] for i in d["projects"][0]["items"]], ["as of week ten"])
        _, d = self.gather("--project", "alpha", "--week", "2026-W01")
        self.assertEqual(d["projects"][0]["state"], "failed")

    def test_a_failed_project_is_not_compared_and_blocks_render(self):
        old = {"key": item_key("alpha", "a"), "title": "a", "state": "ongoing", "evidence": None, "hidden": False}
        self.write(f"{REPORTS}/2026-W09.json", self.snapshot("2026-W09", [old]))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "an earlier report")
        for body, needle in ((NO_SECTION, "has no '## 下一步'"), (None, "not valid UTF-8")):
            if body is None:
                self.commit_on("refs/heads/project/alpha", {"projects/alpha/PROJECT.md": b"\xff\xfe bad"})
            else:
                self.set_next(body)
            code, d = self.gather("--project", "alpha", "--project", "beta")
            self.assertEqual((code, d["result"]), (0, "ok"), d)
            self.assertEqual([(p["state"], p["items"]) for p in d["projects"]], [("failed", []), ("failed", [])])
            self.assertIn(needle, d["projects"][0]["note"])
            self.assert_refused(self.render(self.answer(d), "--project", "alpha"), "cannot report on: alpha")
        self.assertEqual(self.reports(), ["2026-W09.json"])
        self.set_next("")  # present and empty: legally nothing, so the old entry is gone
        _, d = self.gather("--project", "alpha")
        self.assertEqual([i["state"] for i in d["projects"][0]["items"]], ["gone"])

    # ---- guards ----

    def test_unreadable_snapshots_are_refused(self):
        for text in ("{not json", self.snapshot("2026-W09", fmt=2), self.snapshot("2026-W08"), "[]"):
            self.commit_on("refs/heads/content/2026-03-01", {f"{REPORTS}/2026-W09.json": text})
            self.assert_refused(self.gather("--project", "alpha"), f"{REPORTS}/2026-W09.json on content/2026-03-01")

    def test_an_earlier_snapshot_that_differs_in_the_checkout(self):
        self.write(f"{REPORTS}/2026-W09.json", self.snapshot("2026-W09"))
        self.assert_refused(self.gather("--project", "alpha"), "2026-W09.json: your checkout differs")
        self.assert_refused(self.render({}, "--project", "alpha"), "your checkout differs")
        code, d = self.run_cli("content", "commit", "--only", f"{REPORTS}/2026-W09.json")
        self.assertEqual(code, 0, d)
        self.assertEqual(self.gather("--project", "alpha")[0], 0)
        self.write(f"{REPORTS}/2026-W09.json", self.snapshot("2026-W09") + "\n\n")
        self.assert_refused(self.gather("--project", "alpha"), "your checkout differs")
        # the target week itself may differ: rendering it again overwrites it
        self.assertEqual(self.gather("--project", "alpha", "--week", "2026-W09")[0], 0)
        self.assertEqual(self.reports(), ["2026-W09.json"])

    def test_an_unlanded_earlier_day_that_changed_the_week(self):
        _, d = self.gather("--project", "alpha")
        self.commit_on("refs/heads/content/2026-03-04", {f"{REPORTS}/2026-W10.md": "from yesterday\n"})
        self.assert_refused(self.render(self.answer(d), "--project", "alpha"), "land content 2026-03-04")
        self.assertEqual(self.reports(), [])
        self.assertEqual(self.run_cli("content", "land", "2026-03-04")[0], 0)
        _, d = self.gather("--project", "alpha")
        self.assertEqual(self.render(self.answer(d), "--project", "alpha")[0], 0)

    # ---- the input file ----

    def test_input_refusals_write_nothing(self):
        base = [{"key": item_key("alpha", t), "title": t, "state": "new", "evidence": None, "hidden": False}
                for t in ("stays", "vanishes", "vanishes too")]
        self.write(f"{REPORTS}/2026-W09.json", self.snapshot("2026-W09", base))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "an earlier report")
        self.set_next("- stays\n- appears")
        _, d = self.gather("--project", "alpha")
        k = {i["title"]: i["key"] for i in d["projects"][0]["items"]}
        good = self.answer(d)
        section = good["projects"]["alpha"]
        gone, gone2, new, stays = k["vanishes"], k["vanishes too"], k["appears"], k["stays"]
        cases = [
            ({"digest": "0" * 16}, "digest does not match"),
            ({"state": {}}, "unknown key(s): state"),
            ({"done_confirmed": [stays]}, "only a gone item"),
            ({"done_confirmed": ["feedface00"]}, "unknown item key"),
            ({"done_confirmed": gone}, "must be a list"),
            ({"renamed": [[stays, new]]}, "must pair a gone item"),
            ({"renamed": [[gone, stays]]}, "must pair a gone item"),
            ({"renamed": [[gone, gone2]]}, "must pair a gone item"),
            ({"renamed": [[gone]]}, "pairs"),
            ({"renamed": [[gone, new], [gone2, new]]}, "already has a disposition"),
            ({"renamed": [[gone, new]], "hidden": [new]}, "already has a disposition"),
            ({"done_confirmed": [gone], "hidden": [gone]}, "already has a disposition"),
            ({"renamed": [[gone, new]], "notes": {gone: "x"}}, "notes: unknown item key"),
            ({"notes": {stays: "字" * 81}}, "81 characters"),
            ({"notes": {stays: "two\nlines"}}, "one non-empty line"),
            ({"summary": []}, "summary"),
            ({"summary": ["a"] * 6}, "summary"),
            ({"projects": {}}, "no section for alpha"),
            ({"projects": {"alpha": section, "beta": section}}, "unknown project"),
            ({"projects": {"alpha": {**section, "state": "done"}}}, "must have exactly"),
            ({"projects": {"alpha": {"progress": []}}}, "must have exactly"),
        ]
        refs, status = self.refs(), self.status()
        for change, needle in cases:
            self.assert_refused(self.render({**good, **change}, "--project", "alpha"), needle)
        self.assert_refused(self.render("{", "--project", "alpha"), "not usable JSON")
        twice = json.dumps(good)[:-1] + ', "summary": ["again"]}'
        self.assert_refused(self.render(twice, "--project", "alpha"), "given twice")
        self.assertEqual((self.reports(), self.refs(), self.status()), (["2026-W09.json"], refs, status))
        self.set_next("- stays\n- appears\n- late addition")  # the source moves while the user answers
        refs = self.refs()
        self.assert_refused(self.render(good, "--project", "alpha"), "run gather again")
        self.assertEqual((self.reports(), self.refs(), self.status()), (["2026-W09.json"], refs, status))
        _, d = self.gather("--project", "alpha")
        code, out = self.render(self.answer(d, notes={stays: "字" * 80}), "--project", "alpha")
        self.assertEqual((code, out["result"]), (0, "ok"), out)

    # ---- end to end ----

    def week(self, today: str, **extra) -> tuple[dict, dict]:
        _, d = self.gather(today=today)
        keys = {i["title"]: i["key"] for i in d["projects"][0]["items"]}
        answer = self.answer(d, **{name: build(keys) for name, build in extra.items()})
        code, out = self.render(answer, today=today)
        self.assertEqual(code, 0, out)
        code, committed = self.run_cli("content", "commit", "--only", *out["files"], today=today)
        self.assertEqual((code, committed["result"]), (0, "ok"), committed)
        return d, answer

    def items(self, gathered: dict) -> dict:
        return {i["title"]: i["state"] for i in gathered["projects"][0]["items"]}

    def test_three_weeks(self):
        self.set_next("- frame\n- sail\n- string\n- old name\n- secret errand")
        self.worklog("2026-03-03")
        _, d = self.gather("--project", "alpha")
        code, out = self.render(self.answer(d), "--project", "alpha")
        self.assertEqual(out["files"], [f"{REPORTS}/2026-W10.{e}" for e in ("html", "md", "json")])
        self.assertEqual(self.render(self.answer(d), "--project", "alpha")[1]["result"], "noop")
        self.assertEqual(self.run_cli("content", "commit", "--only", *out["files"])[0], 0)

        self.set_next("- [x] frame\n- new name\n- secret errand\n- tail")
        second, answer = self.week(
            "2026-03-12",
            done_confirmed=lambda k: [k["sail"]],
            renamed=lambda k: [[k["old name"], k["new name"]]],
            hidden=lambda k: [k["secret errand"]],
            notes=lambda k: {k["frame"]: "passed the shake test", k["string"]: "wrong colour"})
        self.assertEqual(second["projects"][0]["baseline"], "2026-W10")
        self.assertEqual(self.items(second), {"frame": "done", "new name": "new", "secret errand": "ongoing",
                                              "tail": "new", "sail": "gone", "string": "gone", "old name": "gone"})
        page, text, snap = ((self.ws / REPORTS / f"2026-W11.{e}").read_bytes() for e in ("html", "md", "json"))
        for out in (page.decode(), text.decode()):
            for needle in ("frame", "sail", "new name", "wrong colour", "比對基準：2026-W10"):
                self.assertIn(needle, out)
            for absent in ("secret errand", "old name", "contexts/", "projects/", "private-"):
                self.assertNotIn(absent, out)
            self.assertNotIn(b"\r", page + text + snap)
        self.assertIn("- [完成] sail", text.decode())
        self.assertIn("- [本週移出清單] string — wrong colour", text.decode())
        self.assertIn("- [進行中] new name", text.decode())
        records = {i["title"]: i for i in json.loads(snap)["projects"][0]["items"]}
        self.assertEqual((records["sail"]["state"], records["sail"]["evidence"]), ("done", "confirmed"))
        self.assertEqual((records["secret errand"]["hidden"], records["secret errand"]["state"]), (True, "ongoing"))
        self.assertIn("renamed_from", records["new name"])
        self.assertNotIn("old name", records)
        _, again = self.gather(today="2026-03-12")
        self.assertEqual(again["existing"], {k: v for k, v in answer.items() if k != "digest"})

        for day in ("2026-03-05", "2026-03-12"):
            code, d = self.run_cli("content", "land", day, today="2026-03-19")
            self.assertEqual(code, 0, d)
        self.assertFalse([r for r in self.refs() if "/content/2026-03-1" in r])
        _, third = self.gather(today="2026-03-19")
        p = third["projects"][0]
        self.assertEqual(p["baseline"], "2026-W11")
        # finished entries are not reported twice, and neither are confirmed or dropped ones
        self.assertEqual(self.items(third), {"new name": "ongoing", "secret errand": "ongoing", "tail": "ongoing"})
        self.assertEqual({i["title"]: i["hidden_before"] for i in p["items"]},
                         {"new name": False, "secret errand": True, "tail": False})


if __name__ == "__main__":
    unittest.main()
