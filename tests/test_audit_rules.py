"""The engine's audit rules against synthetic workspaces: one hit and one miss each at least."""
from __future__ import annotations

import unittest

from _workspace import INDEX7, WorkspaceCase

from exocortex_engine import audit, audit_rules, day
from exocortex_engine.gitref import Git
from exocortex_engine.project import Ctx

DAY = WorkspaceCase.TODAY  # 2026-03-10
INDEX_ROW = "| {name} | {status} | 2026-03-01 | synthetic | box-a |  |  |\n"
NAMES = [
    "project-branch-without-index-row", "branch-unpushed", "branch-diverged", "project-branch-remote-only",
    "todo-triage-stale", "oversized-project-md", "worktree-off-main",
]


def suggest(command: str, mutates: bool = True) -> dict:
    return {"command": command, "mutates": mutates}


class RuleCase(WorkspaceCase):
    def found(self, rule: str) -> list[dict]:
        ctx = Ctx(git=Git(self.ws), main="refs/heads/main", today=DAY, now="09:30", push=False)
        return [f for f in day.survey_data(ctx)["findings"] if f["rule"] == rule]

    def assert_one(self, rule: str, severity: str, kind: str, subject: str, expected: dict) -> str:
        """Exactly one finding of ``rule`` with that shape; returns its message."""
        got = self.found(rule)
        self.assertEqual(len(got), 1, got)
        self.assertEqual({k: got[0][k] for k in ("severity", "subject", "suggest")},
                         {"severity": severity, "subject": {"kind": kind, "id": subject}, "suggest": expected})
        return got[0]["message"]

    def commit_on(self, branch: str, files: dict[str, str], base: str | None = None) -> str:
        """Commit ``files`` onto ``branch`` (created from ``base`` or main) without checking it out."""
        git = Git(self.ws)
        ref = f"refs/heads/{branch}"
        parent = git.rev(ref) or git.rev(base or "main")
        tree = git.build_tree(parent, git.blob_changes(files))
        commit = git.commit_tree(tree, [parent], f"synthetic on {branch}")
        self.git("update-ref", ref, commit)
        return commit

    def push(self, branch: str) -> None:
        self.git("push", "-q", "origin", f"{branch}:{branch}")

    def set_index(self, *rows: tuple[str, str]) -> None:
        """Add rows to the INDEX table on main."""
        extra = "".join(INDEX_ROW.format(name=n, status=s) for n, s in rows)
        marker = "\n## Planned (Roadmap)"
        self.commit_on("main", {"projects/INDEX.md": INDEX7.replace(marker, extra + marker)})
        self.git("reset", "-q", "--hard", "main")

    def remote_only(self, name: str) -> None:
        branch = f"project/{name}"
        if self.rev(branch) is None:
            self.git("branch", branch, "main")
        self.push(branch)
        self.git("branch", "-D", branch)

    def drop_remote(self) -> None:
        self.git("remote", "remove", "origin")


class RegistrationTests(RuleCase):
    def test_engine_registry_holds_the_rules_in_order(self):
        self.assertEqual(audit.REGISTRY.names(), NAMES)
        self.assertEqual([name for name, _ in audit_rules.RULES], NAMES)
        self.assertFalse([n for n in NAMES if n.startswith(audit.WORKSPACE_PREFIX)])

    def test_clean_workspace_has_no_findings(self):
        ctx = Ctx(git=Git(self.ws), main="refs/heads/main", today=DAY, now="09:30", push=False)
        self.assertEqual(day.survey_data(ctx)["findings"], [])


class WithoutIndexRowTests(RuleCase):
    RULE = "project-branch-without-index-row"

    def test_rows_of_any_status_and_invalid_names_do_not_hit(self):
        self.git("branch", "project/beta", "main")  # completed, still a row
        self.git("branch", "project/Not_A_Name", "main")
        self.git("branch", "project/nested/name", "main")
        self.assertEqual(self.found(self.RULE), [])

    HEAD = "project/delta (local branch) has no row in projects/INDEX.md on main"

    def row_on_branch(self) -> None:
        """project/delta gets a commit whose INDEX has delta's row, as ``/exo:project new`` makes it."""
        row = INDEX_ROW.format(name="delta", status="active")
        text = INDEX7.replace("\n## Planned (Roadmap)", row + "\n## Planned (Roadmap)")
        self.commit_on("project/delta", {"projects/INDEX.md": text, "projects/delta/PROJECT.md": "# Delta\n"})

    def assert_read_only(self, command: str) -> str:
        """The suggestion runs and changes no ref; returns its output."""
        before = self.refs()
        out = self.git(*command.split()[1:])
        self.assertEqual(self.refs(), before)
        return out

    def test_local_branch(self):
        """Made with plain ``git branch``: no row anywhere, and land would be a noop."""
        self.git("branch", "project/delta", "main")
        command = "git log --oneline main..project/delta"
        message = self.assert_one(self.RULE, "warn", "project", "delta", suggest(command, False))
        self.assertEqual(message, self.HEAD + "; the branch has no row either, so it was not made by "
                         "/exo:project new; delete it locally and on the remote if unwanted, "
                         "or set it up as a project yourself")
        self.assert_read_only(command)
        self.assertEqual(self.cli("land", "project", "delta", "m1", "--no-push").first, "result: noop")

    def test_landable_branch_lands_and_the_finding_goes(self):
        self.row_on_branch()
        message = self.assert_one(self.RULE, "warn", "project", "delta",
                                  suggest('/exo:project land project delta "<milestone>"'))
        self.assertEqual(message, self.HEAD)
        p = self.cli("land", "project", "delta", "m1", "--no-push")
        self.assertEqual((p.returncode, p.first), (0, "result: ok"), p.stdout)
        self.assertEqual(self.found(self.RULE), [])

    def test_row_removed_from_main_after_landing(self):
        self.row_on_branch()
        self.cli("land", "project", "delta", "m1", "--no-push")
        self.commit_on("main", {"projects/INDEX.md": INDEX7})
        self.git("reset", "-q", "--hard", "main")
        command = "git log --oneline -5 main -- projects/INDEX.md"
        message = self.assert_one(self.RULE, "warn", "project", "delta", suggest(command, False))
        self.assertEqual(message, self.HEAD + "; it was landed and the row was later removed from main; "
                         "restore the row to keep the project, or delete the branch")
        self.assertEqual(len(self.assert_read_only(command).splitlines()), 3)
        self.assertEqual(self.cli("land", "project", "delta", "m2", "--no-push").first, "result: noop")

    def test_unreadable_index_on_the_branch_counts_as_no_row(self):
        self.commit_on("project/delta", {"projects/INDEX.md": "no table here\n"})
        self.assert_one(self.RULE, "warn", "project", "delta",
                        suggest("git log --oneline main..project/delta", False))

    def test_the_index_on_main_decides(self):
        """A row on the project branch or in the checkout is not enough; one on main is."""
        row = INDEX_ROW.format(name="delta", status="active")
        text = INDEX7.replace("\n## Planned (Roadmap)", row + "\n## Planned (Roadmap)")
        self.commit_on("project/delta", {"projects/INDEX.md": text})
        self.write("projects/INDEX.md", text)
        self.assertEqual(len(self.found(self.RULE)), 1)
        self.git("checkout", "-q", "--", "projects/INDEX.md")
        self.set_index(("delta", "active"))
        self.assertEqual(self.found(self.RULE), [])

    def test_remote_only_branch(self):
        self.remote_only("epsilon")
        message = self.assert_one(self.RULE, "warn", "project", "epsilon",
                                  suggest("git branch project/epsilon origin/project/epsilon"))
        self.assertIn("(on origin only)", message)

    def test_local_branch_is_reported_without_a_remote(self):
        self.git("branch", "project/delta", "main")
        self.drop_remote()
        self.assertEqual([f["subject"]["id"] for f in self.found(self.RULE)], ["delta"])


class UnpushedAndDivergedTests(RuleCase):
    def move_remote_ahead(self, branch: str) -> None:
        """The remote-tracking ref gets a commit the local branch lacks."""
        old = self.rev(branch)
        self.commit_on(branch, {"remote-side.md": "elsewhere\n"})
        self.push(branch)
        self.git("update-ref", f"refs/heads/{branch}", old)

    def test_in_sync_behind_and_main_do_not_hit(self):
        self.move_remote_ahead("project/alpha")
        self.commit_on("main", {"LOCAL.md": "local\n"})  # main ahead is survey.main's business
        self.assertEqual((self.found("branch-unpushed"), self.found("branch-diverged")), ([], []))

    def test_ahead(self):
        self.commit_on("project/alpha", {"projects/alpha/context/n.md": "n\n"})
        message = self.assert_one("branch-unpushed", "warn", "branch", "project/alpha",
                                  suggest("git push origin project/alpha:project/alpha"))
        self.assertEqual(message, "project/alpha is 1 commit(s) ahead of origin/project/alpha")
        self.assertEqual(self.found("branch-diverged"), [])

    def test_branch_missing_on_the_remote(self):
        self.git("branch", f"content/{DAY}", "main")
        message = self.assert_one("branch-unpushed", "warn", "branch", f"content/{DAY}",
                                  suggest(f"git push origin content/{DAY}:content/{DAY}"))
        self.assertEqual(message, f"content/{DAY} is not on origin")

    def test_diverged(self):
        self.move_remote_ahead("project/alpha")
        self.commit_on("project/alpha", {"local-side.md": "here\n"})
        command = "git log --oneline --left-right project/alpha...origin/project/alpha"
        message = self.assert_one("branch-diverged", "error", "branch", "project/alpha", suggest(command, False))
        self.assertEqual(message, "project/alpha and origin/project/alpha have diverged (ahead 1, behind 1)")
        self.assertEqual(self.found("branch-unpushed"), [])
        self.assertEqual(len(self.git(*command.split()[1:]).splitlines()), 2)  # the suggestion runs

    def test_diverged_main_is_not_reported(self):
        self.move_remote_ahead("main")
        self.commit_on("main", {"local-side.md": "here\n"})
        self.assertEqual((self.found("branch-unpushed"), self.found("branch-diverged")), ([], []))

    def test_silent_without_a_remote(self):
        self.commit_on("project/alpha", {"local-side.md": "here\n"})
        self.drop_remote()
        self.assertEqual((self.found("branch-unpushed"), self.found("branch-diverged")), ([], []))


class RemoteOnlyTests(RuleCase):
    RULE = "project-branch-remote-only"

    def test_open_project_without_a_local_branch(self):
        self.assertEqual(self.found(self.RULE), [])  # alpha has both
        self.git("branch", "-D", "project/alpha")
        self.assert_one(self.RULE, "warn", "branch", "project/alpha",
                        suggest("git branch project/alpha origin/project/alpha"))

    def test_closed_or_unlisted_projects_do_not_hit(self):
        self.set_index(("old", "archived"))
        for name in ("beta", "old", "unlisted"):
            self.remote_only(name)
        self.assertEqual(self.found(self.RULE), [])

    def test_open_project_without_any_branch(self):
        self.set_index(("delta", "paused"))
        self.assertEqual(self.found(self.RULE), [])

    def test_silent_without_a_remote(self):
        self.git("branch", "-D", "project/alpha")
        self.drop_remote()
        self.assertEqual(self.found(self.RULE), [])


class TodoTriageTests(RuleCase):
    RULE = "todo-triage-stale"

    @staticmethod
    def todos(active: str, done: str = "") -> str:
        return f"# Todos\n\n## Active\n\n{active}\n## Done\n\n{done}"

    def entry(self, ticket: str, added: str | None, status: str = "needs-triage", project: str | None = None) -> str:
        tags = f"[{status}]" + (f"[project:{project}]" if project else "") + f"[ticket:{ticket}]"
        return f"- [ ] {tags}{f'[added:{added}]' if added else ''} **{ticket}**\n"

    def test_no_file(self):
        self.assertEqual(self.found(self.RULE), [])

    def test_fresh_triaged_and_done_entries_do_not_hit(self):
        active = (self.entry("seven-days", "2026-03-03") + self.entry("today", DAY)
                  + self.entry("old-but-ready", "2026-01-01", status="ready"))
        done = "### 2026-03-01\n\n- [x] [needs-triage][ticket:closed][added:2026-01-01] **closed**\n"
        self.commit_on("main", {"inbox/todos.md": self.todos(active, done)})
        self.assertEqual(self.found(self.RULE), [])

    def test_stale_entries_make_one_finding(self):
        active = (self.entry("eight-days", "2026-03-02", project="alpha") + self.entry("fresh", DAY)
                  + self.entry("no-date", None) + self.entry("bad-date", "soon", project="alpha")
                  + self.entry("fourth", "2026-01-01"))
        self.commit_on("main", {"inbox/todos.md": self.todos(active)})
        message = self.assert_one(self.RULE, "warn", "path", "inbox/todos.md", suggest("/exo:todo triage"))
        self.assertEqual(message, "4 needs-triage todo(s) added more than 7 days ago or without a readable "
                                  "added date (2 without one); by project: (no project) 2, alpha 2; "
                                  "first: eight-days, no-date, bad-date")

    def test_reads_where_todo_list_reads(self):
        """content/<today> wins over main, and the checkout's copy is ignored."""
        self.commit_on("main", {"inbox/todos.md": self.todos(self.entry("stale", "2026-01-01"))})
        self.commit_on(f"content/{DAY}", {"inbox/todos.md": self.todos("")})
        self.write("inbox/todos.md", self.todos(self.entry("in-checkout", "2026-01-01")))
        self.assertEqual(self.found(self.RULE), [])


class OversizedProjectMdTests(RuleCase):
    RULE = "oversized-project-md"
    PATH = "projects/alpha/PROJECT.md"

    @staticmethod
    def lines(n: int) -> str:
        return "line\n" * n

    def hit(self) -> str:
        return self.assert_one(self.RULE, "info", "path", self.PATH, suggest("/exo:project update alpha"))

    def test_limit(self):
        self.commit_on("project/alpha", {self.PATH: self.lines(250)})
        self.assertEqual(self.found(self.RULE), [])
        self.commit_on("project/alpha", {self.PATH: self.lines(251).replace("\n", "\r\n")})
        self.assertEqual(self.hit(), f"{self.PATH} has 251 lines (more than 250)")

    def test_project_branch_comes_first(self):
        self.commit_on("main", {self.PATH: self.lines(300)})  # the branch's short one counts
        self.assertEqual(self.found(self.RULE), [])

    def test_remote_tracking_branch_when_there_is_no_local_one(self):
        self.commit_on("project/alpha", {self.PATH: self.lines(300)})
        self.push("project/alpha")
        self.git("branch", "-D", "project/alpha")
        self.assertIn("300 lines", self.hit())

    def test_main_when_no_branch_has_the_file(self):
        self.git("push", "-q", "origin", ":project/alpha")
        self.git("branch", "-D", "project/alpha")
        self.commit_on("main", {self.PATH: self.lines(260)})
        self.assertIn("260 lines", self.hit())

    def test_closed_project_and_working_tree_do_not_hit(self):
        self.commit_on("main", {"projects/beta/PROJECT.md": self.lines(300)})
        self.write(self.PATH, self.lines(300))
        self.assertEqual(self.found(self.RULE), [])


class WorktreeOffMainTests(RuleCase):
    RULE = "worktree-off-main"

    def test_on_main(self):
        self.write("untracked.md", "dirty is not off main\n")
        self.assertEqual(self.found(self.RULE), [])

    def test_on_another_branch(self):
        self.git("switch", "-q", "project/alpha")
        message = self.assert_one(self.RULE, "warn", "branch", "project/alpha", suggest("git switch main"))
        self.assertEqual(message, "the working tree is on project/alpha, not main")

    def test_detached(self):
        self.git("switch", "-q", "--detach")
        message = self.assert_one(self.RULE, "warn", "ref", "HEAD", suggest("git switch main"))
        self.assertEqual(message, "the working tree is on a detached HEAD, not main")


if __name__ == "__main__":
    unittest.main()
