"""exo-git / git-merge-cleanup: the merge state script, on throwaway repositories with a local
bare remote. The delete commands the skill prose gives are run here too."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest

from _workspace import ROOT, WorkspaceCase

SCRIPT = ROOT / "plugins/exo-git/skills/git-merge-cleanup/scripts/branch_state.py"


class BranchState(WorkspaceCase):
    def script(self, *args: str, repo=None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--repo", str(repo or self.ws), *args],
            env=self.env, capture_output=True, text=True, encoding="utf-8",
        )

    def state(self, *args: str) -> dict:
        proc = self.script(*args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def refusal(self, *args: str, repo=None) -> str:
        proc = self.script(*args, repo=repo)
        self.assertEqual((proc.returncode, proc.stdout), (2, ""), proc.stderr)
        return proc.stderr

    def entry(self, name: str, *args: str) -> dict:
        [found] = self.state(name, *args)["branches"]
        return found

    def commit(self, path: str, text: str) -> None:
        self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"change {path}")

    def feature(self, name: str, path: str) -> None:
        self.git("switch", "-q", "-c", name, "main")
        self.commit(path, f"{name}\n")
        self.git("push", "-q", "-u", "origin", name)
        self.git("switch", "-q", "main")

    def merge(self, name: str) -> None:
        self.git("merge", "-q", "--no-ff", "-m", f"merge {name}", name)
        self.git("push", "-q", "origin", "main")

    def squash(self, name: str) -> None:
        self.git("merge", "-q", "--squash", name)
        self.git("commit", "-q", "-m", f"squashed {name}")
        self.git("push", "-q", "origin", "main")

    def colleague_pushes(self, branch: str) -> None:
        other = self.tmp / "other"
        self.run_git(self.tmp, "clone", "-q", "-b", branch, str(self.remote), str(other))
        (other / "colleague.txt").write_text("more\n", encoding="utf-8")
        self.run_git(other, "add", "-A")
        self.run_git(other, "commit", "-q", "-m", "colleague commit")
        self.run_git(other, "push", "-q", "origin", branch)

    def delete_remote(self, branch: str, expected: str) -> subprocess.CompletedProcess:
        ref = f"refs/heads/{branch}"
        return self.run_git(self.ws, "push", f"--force-with-lease={ref}:{expected}", "origin", f":{ref}", check=False)

    def test_a_merged_branch_can_be_deleted_and_an_unmerged_one_is_reported(self):
        self.feature("feature/done", "done.txt")
        self.feature("feature/open", "open.txt")
        self.merge("feature/done")
        before = (self.refs(), self.refs(self.remote), self.status())
        data = self.state()
        self.assertEqual(before, (self.refs(), self.refs(self.remote), self.status()), "the script changed something")
        found = {item["branch"]: item for item in data["branches"]}
        self.assertEqual(sorted(found), ["feature/done", "feature/open", "project/alpha"])
        self.assertEqual((data["target"], data["source"], data["current_branch"]), ("main", "remote", "main"))
        done, still_open = found["feature/done"], found["feature/open"]
        self.assertEqual((done["local"]["state"], done["remote"]["state"]), ("ancestor", "ancestor"))
        self.assertEqual((still_open["local"]["state"], still_open["remote"]["state"]), ("not-merged", "not-merged"))
        self.assertEqual(still_open["local"]["commit_count"], 1)
        self.assertIn("change open.txt", still_open["local"]["commits"][0])

        self.git("branch", "-d", "feature/done")
        self.assertEqual(self.delete_remote("feature/done", done["remote"]["sha"]).returncode, 0)
        self.assertNotIn("refs/heads/feature/done", {**self.refs(), **self.refs(self.remote)})

    def test_a_squash_merge_is_same_content_even_after_the_target_moves_on(self):
        self.feature("feature/squashed", "squashed.txt")
        self.squash("feature/squashed")
        self.commit("later.txt", "unrelated\n")
        self.git("push", "-q", "origin", "main")
        found = self.entry("feature/squashed")
        self.assertEqual((found["local"]["state"], found["remote"]["state"]), ("same-content", "same-content"))
        self.assertEqual(found["local"]["commit_count"], 1)

    def test_a_rebase_merge_is_same_content(self):
        self.feature("feature/picked", "picked.txt")
        self.commit("first.txt", "target moved first\n")
        self.git("cherry-pick", "feature/picked")
        self.git("push", "-q", "origin", "main")
        self.assertEqual(self.entry("feature/picked")["local"]["state"], "same-content")

    def test_work_added_after_a_squash_merge_is_not_merged(self):
        self.feature("feature/more", "more.txt")
        self.squash("feature/more")
        self.git("switch", "-q", "feature/more")
        self.commit("extra.txt", "not in main\n")
        self.git("switch", "-q", "main")
        found = self.entry("feature/more")
        self.assertEqual(found["local"]["state"], "not-merged")
        self.assertEqual(found["remote"]["state"], "same-content")

    def test_git_branch_d_alone_does_not_prove_a_merge(self):
        """Why the skill goes by the script: git deletes a branch that is merged into its upstream."""
        self.feature("feature/open", "open.txt")
        self.assertEqual(self.entry("feature/open")["local"]["state"], "not-merged")
        self.assertEqual(self.run_git(self.ws, "branch", "-d", "feature/open", check=False).returncode, 0)

    def test_the_target_follows_the_remote_head_unless_given(self):
        self.git("push", "-q", "origin", "main:trunk")
        self.run_git(self.remote, "symbolic-ref", "HEAD", "refs/heads/trunk")
        self.git("branch", "trunk", "main")
        data = self.state("trunk", "main")
        self.assertEqual((data["target"], data["default_branch"]), ("trunk", "trunk"))
        self.assertEqual([item["protected"] for item in data["branches"]], ["target", None])
        data = self.state("trunk", "main", "--target", "origin/main")
        self.assertEqual(data["target"], "main")
        self.assertEqual([item["protected"] for item in data["branches"]], ["default", "target"])

    def test_a_remote_branch_that_moved_is_judged_on_its_own_and_not_deleted(self):
        self.feature("feature/shared", "shared.txt")
        self.merge("feature/shared")
        old = self.rev("feature/shared")
        self.colleague_pushes("feature/shared")
        found = self.entry("feature/shared")
        self.assertEqual((found["local"]["state"], found["remote"]["state"]), ("ancestor", "unknown"))
        self.git("fetch", "-q", "origin")
        found = self.entry("origin/feature/shared")
        self.assertEqual((found["remote"]["state"], found["remote_only_commits"]), ("not-merged", 1))
        self.assertNotEqual(self.delete_remote("feature/shared", old).returncode, 0)
        self.assertIn("refs/heads/feature/shared", self.refs(self.remote))

    def test_a_branch_already_deleted_on_the_server_has_no_remote_side(self):
        self.feature("feature/gone", "gone.txt")
        self.merge("feature/gone")
        self.run_git(self.remote, "branch", "-q", "-D", "feature/gone")
        self.assertIsNotNone(self.rev("refs/remotes/origin/feature/gone"), "the tracking ref is stale")
        self.assertIsNone(self.entry("feature/gone")["remote"])

    def test_a_target_that_was_not_fetched_is_refused(self):
        self.colleague_pushes("main")
        self.assertIn("run git fetch origin first", self.refusal())

    def test_an_unreachable_remote_falls_back_to_the_last_fetch(self):
        self.feature("feature/offline", "offline.txt")
        self.git("remote", "set-url", "origin", str(self.tmp / "missing.git"))
        self.assertIn("pass --target", self.refusal())
        data = self.state("feature/offline", "--target", "main")
        self.assertEqual(data["source"], "last-fetch")
        self.assertEqual(data["branches"][0]["remote"]["state"], "not-merged")

    def test_worktrees_and_uncommitted_changes_are_reported(self):
        self.feature("feature/elsewhere", "elsewhere.txt")
        tree = self.tmp / "tree"
        self.git("worktree", "add", "-q", str(tree), "feature/elsewhere")
        self.write("README.md", "edited\n")
        data = self.state("feature/elsewhere")
        self.assertTrue(data["uncommitted_changes"])
        self.assertEqual(data["branches"][0]["worktree"].replace("\\", "/").rsplit("/", 1)[1], "tree")

    def test_unknown_inputs_are_refused_or_empty(self):
        self.assertIn("no remote named nowhere", self.refusal("--remote", "nowhere"))
        self.assertIn("has no branch nowhere", self.refusal("--target", "nowhere"))
        self.assertIn("not a git repository", self.refusal(repo=self.tmp))
        found = self.entry("feature/never")
        self.assertEqual((found["local"], found["remote"]), (None, None))


if __name__ == "__main__":
    unittest.main()
