"""exo-git / mr-draft: the facts script, on throwaway repositories with a local bare remote.
Remote addresses that look like a hosting service are never contacted: the transport is off."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

from _workspace import ROOT, WorkspaceCase

SCRIPT = ROOT / "plugins/exo-git/skills/mr-draft/scripts/mr_facts.py"


def load_script():
    spec = importlib.util.spec_from_file_location("mr_facts_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


class WebAddresses(unittest.TestCase):
    def setUp(self):
        self.script = load_script()

    def test_remote_addresses_become_web_addresses_without_credentials(self):
        web = "https://github.com/example-org/recipe-box"
        short = "https://github/example-org/recipe-box"  # a host with no domain, as on an intranet
        cases = {
            "https://github.com/example-org/recipe-box.git": web,
            "https://github.com/example-org/recipe-box?private_token=s3cret": web,
            "github.com:example-org/recipe-box": web,
            "ssh://github.com:2222/example-org/recipe-box.git": web,
            "https://x-access-token:s3cret@github/example-org/recipe-box.git": short,
            "https://user@github/example-org/recipe-box/": short,
            "git@github:example-org/recipe-box.git": short,
            "ssh://git@github:2222/example-org/recipe-box.git": short,
            "http://forge.example.invalid:8080/team/app.git": "http://forge.example.invalid:8080/team/app",
            "git@gitlab:group/sub/app.git": "https://gitlab/group/sub/app",
        }
        for address, expected in cases.items():
            with self.subTest(address=address):
                self.assertEqual(self.script.web_address(address)[0], expected)

    def test_addresses_with_no_safe_web_form_give_nothing(self):
        for address in (
            "/srv/git/app.git", "../app.git", r"C:\repos\app.git", "C:/repos/app.git", "./odd:name",
            "file:///srv/git/app.git", "git://github.com/example-org/app.git", "https://github.com",
            # A secret holding an unescaped / ? or # would otherwise end up in the path or host.
            "https://user:pa/ss@github/example-org/app", "https://user:pa#ss@github/example-org/app",
            "https://user:pa?ss@github/example-org/app", "user:pa/ss@github:example-org/app",
            "https://[broken/app",
        ):
            with self.subTest(address=address):
                self.assertEqual(self.script.web_address(address), (None, None))

    def test_the_platform_comes_from_the_host_name_only(self):
        cases = {
            "github.com": "github", "github.example.invalid": "github", "gitlab.com": "gitlab",
            "gitlab-ce.example.invalid": "gitlab", "code.example.invalid": None, "notgithub.example.invalid": None,
        }
        for host, expected in cases.items():
            with self.subTest(host=host):
                self.assertEqual(self.script.platform_of(host), expected)


class Facts(WorkspaceCase):
    def setUp(self):
        super().setUp()
        self.temp = self.tmp / "temp"
        self.temp.mkdir()
        self.env.update(TMPDIR=str(self.temp), TEMP=str(self.temp), TMP=str(self.temp), GIT_ALLOW_PROTOCOL="file")

    def script(self, *args: str, repo: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--repo", str(repo or self.ws), *args],
            env=self.env, capture_output=True, text=True, encoding="utf-8",
        )

    def facts(self, *args: str, repo: Path | None = None) -> dict:
        proc = self.script(*args, repo=repo)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def only(self, *args: str) -> dict:
        [found] = self.facts(*args)["branches"]
        return found

    def commit(self, path: str, text: str, *message: str) -> None:
        self.write(path, text)
        self.git("add", "-A")
        args = [part for line in message or (f"change {path}",) for part in ("-m", line)]
        self.git("commit", "-q", *args)

    def feature(self, name: str = "feature/recipe-filter", start: str = "main", push: bool = True) -> str:
        self.git("switch", "-q", "-c", name, start)
        self.commit(f"{name.rsplit('/', 1)[1]}.txt", "one\ntwo\n", "add the filter", "so readers find quick dishes")
        if push:
            self.git("push", "-q", "-u", "origin", name)
        return name

    def hosted(self, address: str) -> None:
        """Point origin at a hosting address, keeping what the last fetch left behind."""
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.git("remote", "set-url", "origin", address)

    def test_a_pushed_branch_is_measured(self):
        name = self.feature()
        self.commit("README.md", "changed readme\n", "describe the filter")
        self.git("push", "-q", "origin", name)
        data = self.facts()
        [found] = data["branches"]
        self.assertEqual((data["default_branch"], found["branch"], found["target"]), ("main", name, "main"))
        self.assertEqual([c["subject"] for c in found["commits"]], ["add the filter", "describe the filter"])
        self.assertEqual(found["commits"][0]["body"], "so readers find quick dishes")
        self.assertEqual(found["diffstat"], {"files": 2, "insertions": 3, "deletions": 1})
        self.assertEqual((found["pushed"], found["unpushed_commits"], found["remote_only_commits"]), (True, 0, 0))
        self.assertEqual((found["base_source"], found["head_sha"]), ("remote", self.rev(name)))

    def test_an_unpushed_branch_is_reported_and_nothing_is_pushed(self):
        self.feature(push=False)
        self.write("README.md", "uncommitted\n")
        before = (self.refs(), self.refs(self.remote), self.status())
        found = self.only()
        self.assertEqual((found["pushed"], found["unpushed_commits"]), (False, None))
        self.assertEqual(before, (self.refs(), self.refs(self.remote), self.status()))

    def test_commits_on_one_side_only_are_counted(self):
        name = self.feature()
        other = self.tmp / "other"
        self.run_git(self.tmp, "clone", "-q", "-b", name, str(self.remote), str(other))
        self.run_git(other, "commit", "-q", "--allow-empty", "-m", "colleague commit")
        self.run_git(other, "push", "-q", "origin", name)
        self.commit("local.txt", "local\n")
        found = self.only()
        self.assertEqual((found["unpushed_commits"], found["remote_only_commits"]), (None, None))
        self.git("fetch", "-q", "origin")
        found = self.only()
        self.assertEqual((found["unpushed_commits"], found["remote_only_commits"]), (1, 1))

    def test_a_branch_that_exists_only_on_the_remote_can_be_described(self):
        name = self.feature()
        self.git("switch", "-q", "main")
        self.git("branch", "-q", "-D", name)
        found = self.only(f"origin/{name}")
        self.assertEqual((found["branch"], found["branch_source"], found["pushed"]), (name, "remote", True))
        self.assertEqual(len(found["commits"]), 1)

    def test_the_target_follows_the_remote_head_and_base_overrides_it(self):
        self.git("switch", "-q", "-c", "release/1.0", "main")
        self.commit("release.txt", "release\n")
        self.git("push", "-q", "origin", "release/1.0")
        name = self.feature(start="release/1.0")
        self.assertEqual(len(self.only(name)["commits"]), 2)
        for base in ("release/1.0", "origin/release/1.0"):
            with self.subTest(base=base):
                found = self.only(name, "--base", base)
                self.assertEqual((found["target"], len(found["commits"]), found["diffstat"]["files"]),
                                 ("release/1.0", 1, 1))
        self.run_git(self.remote, "symbolic-ref", "HEAD", "refs/heads/release/1.0")
        self.assertEqual(self.only(name)["target"], "release/1.0")

    def test_a_base_that_is_only_local_is_flagged(self):
        self.git("branch", "draft-base", "main")
        found = self.only(self.feature(), "--base", "draft-base")
        self.assertEqual(found["base_source"], "local-only")

    def test_each_branch_of_a_batch_is_measured_alone_with_its_own_draft_file(self):
        first = self.feature("feature/first")
        second = self.feature("feature/second")
        self.commit("extra.txt", "extra\n")
        one, two = self.facts(first, second)["branches"]
        self.assertEqual((one["diffstat"]["files"], two["diffstat"]["files"]), (1, 2))
        paths = [Path(item["draft_file"]) for item in (one, two)]
        self.assertNotEqual(paths[0], paths[1])
        for path in paths:
            self.assertTrue(path.parent.is_dir())
            self.assertFalse(path.exists(), "the skill writes the file, not the script")
            self.assertNotIn(self.ws.resolve(), path.resolve().parents)

    def test_unreliable_inputs_are_refused(self):
        name = self.feature()
        cases = [
            ((name, "--base", "no-such-branch"), "no branch no-such-branch"),
            (("no-such-branch",), "no branch no-such-branch here"),
            (("main",), "is the target branch itself"),
            ((name, "--remote", "nowhere"), "no remote named nowhere"),
            ((name, "--web-url", "not-a-url"), "--web-url"),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                proc = self.script(*args)
                self.assertEqual((proc.returncode, proc.stdout), (2, ""), proc.stderr)
                self.assertIn(expected, proc.stderr)
        self.git("switch", "-q", "--detach", name)
        self.assertIn("HEAD is detached", self.script().stderr)
        self.assertEqual(list(self.temp.glob("mr-draft-*")), [], "a refused run leaves no directory")

    def test_a_token_in_the_remote_address_is_never_printed(self):
        name = self.feature()
        self.hosted("https://oauth2:s3cret-token@gitlab/team/app.git")
        for args in ((name,), (name, "--base", "missing")):
            with self.subTest(args=args):
                proc = self.script(*args)
                self.assertNotIn("s3cret", proc.stdout + proc.stderr)
        data = self.facts(name)
        self.assertEqual((data["remote_source"], data["platform"]), ("last-fetch", "gitlab"))
        self.assertEqual(data["repo_web_url"], "https://gitlab/team/app")
        self.assertEqual(
            data["branches"][0]["create_url"],
            "https://gitlab/team/app/-/merge_requests/new"
            "?merge_request%5Bsource_branch%5D=feature%2Frecipe-filter&merge_request%5Btarget_branch%5D=main",
        )

    def test_an_unknown_host_gets_no_link_until_the_platform_is_given(self):
        name = self.feature()
        self.hosted("git@forge:team/app.git")
        data = self.facts(name)
        self.assertEqual((data["platform"], data["branches"][0]["create_url"]), (None, None))
        self.assertIn("--platform", data["platform_reason"])
        data = self.facts(name, "--platform", "github")
        self.assertIsNone(data["platform_reason"])
        self.assertEqual(
            data["branches"][0]["create_url"],
            "https://forge/team/app/compare/main...feature/recipe-filter?expand=1",
        )

    def test_the_web_address_can_be_given_when_the_remote_has_none(self):
        name = self.feature()
        data = self.facts(name)
        self.assertIsNone(data["repo_web_url"])
        self.assertIn("--web-url", data["platform_reason"])
        data = self.facts(name, "--web-url", "https://me:s3cret@github/example-org/app")
        self.assertEqual((data["repo_web_url"], data["platform"]), ("https://github/example-org/app", "github"))

    def test_templates_are_listed_from_the_default_branch(self):
        for path in (".github/pull_request_template.md", ".gitlab/merge_request_templates/Bug.md", "docs/guide.md"):
            self.commit(path, "## Why\n")
        self.git("push", "-q", "origin", "main")
        name = self.feature()
        self.commit(".gitlab/merge_request_templates/Later.md", "## Not on main\n")
        data = self.facts(name)
        self.assertEqual(
            data["templates"], [".github/pull_request_template.md", ".gitlab/merge_request_templates/Bug.md"]
        )
        self.assertEqual(data["template_ref"], self.rev("main"))

    def test_a_repository_without_a_remote_needs_a_base(self):
        self.feature(push=False)
        self.git("remote", "remove", "origin")
        self.assertIn("pass --base", self.script().stderr)
        data = self.facts("--base", "main")
        self.assertEqual((data["remote_source"], data["branches"][0]["pushed"]), ("no-remote", False))
        self.assertEqual(data["platform_reason"], "no remote is configured")


if __name__ == "__main__":
    unittest.main()
