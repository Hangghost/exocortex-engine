"""The exo PreToolUse hook that guards workspace invariants (docs/exo-guard.md).

Medium tests: they start the real `node plugins/exo/hooks/guard.mjs` with a synthetic PreToolUse
input against a synthetic workspace under a temp dir. Silence is both "allowed" and "broken", so
every silent expectation sits next to a deny that proves the same layout is being judged.
node is required: missing node fails under CI and is skipped elsewhere."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _workspace import SRC, WorkspaceCase

from exocortex_engine.generated_files import CONTEXTS_INDEX_FILES, CONTEXTS_INDEX_PATH_RE, is_contexts_index_path

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "plugins" / "exo" / "hooks"
HOOK = HOOKS / "guard.mjs"
CARDS = {c["id"]: c for c in json.loads((HOOKS / "guard-cards.json").read_text(encoding="utf-8"))}
NODE = shutil.which("node")
CASELESS = sys.platform in ("win32", "darwin")

TOML_OK = '[executor]\npython = "./.venv/bin/python"\nenv = { PYTHONUTF8 = "1" }\n'
RUN = "-m exocortex_engine.day push"
BARE = f"python {RUN}"


def node_gate() -> None:
    if NODE:
        return
    if os.environ.get("CI"):
        raise AssertionError("node not found: the guard hook tests need node on PATH (CI must provide it)")
    raise unittest.SkipTest("node not found: guard hook tests NOT run (install node to run them)")


class GuardCase(unittest.TestCase):
    def setUp(self) -> None:
        node_gate()
        self.tmp = Path(tempfile.mkdtemp(prefix="exo-guard-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ws = self.tmp / "workspace"
        self.plain = self.tmp / "plain"
        for d in (self.ws / ".exocortex", self.ws / "projects", self.plain):
            d.mkdir(parents=True)
        self.toml()
        self.wt = self.ws / ".claude" / "worktrees" / "x"  # a linked worktree: its .git is a file
        self.wt.mkdir(parents=True)
        (self.wt / ".git").write_text("gitdir: ../../../.git/worktrees/x\n", encoding="utf-8")

    def toml(self, text: str = TOML_OK) -> None:
        (self.ws / ".exocortex" / "instance.toml").write_bytes(text.encode("utf-8"))

    def raw(self, stdin: str, *, project: Path | None = None, hook: Path = HOOK) -> dict | None:
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_")}
        if project is not None:
            env["CLAUDE_PROJECT_DIR"] = str(project)
        p = subprocess.run([NODE, str(hook)], input=stdin, capture_output=True, text=True, encoding="utf-8",
                           env=env, cwd=str(self.tmp), timeout=60)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        return json.loads(p.stdout)["hookSpecificOutput"] if p.stdout else None

    def call(self, tool: str, tool_input: dict, *, cwd: Path | None = None, project: Path | None = None, **kw):
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                   "cwd": str(cwd or self.ws)}
        return self.raw(json.dumps(payload), project=project or self.ws, **kw)

    def sh(self, command: str, tool: str = "Bash", **kw):
        return self.call(tool, {"command": command}, **kw)

    def write(self, path: str, tool: str = "Write", **kw):
        return self.call(tool, {"file_path": path}, **kw)

    def run_card(self, card: dict, example: str, **kw):
        return self.sh(example, **kw) if card["tool"] == "shell" else self.write(str(self.ws / example), **kw)

    @staticmethod
    def ids(out: dict | None) -> list[str]:
        text = (out or {}).get("permissionDecisionReason", "") + (out or {}).get("additionalContext", "")
        return re.findall(r"\[exo guard (\w+) · I\d+\]", text)

    def assertDenied(self, out, *ids: str) -> str:
        self.assertEqual((out or {}).get("permissionDecision"), "deny", out)
        self.assertEqual(sorted(self.ids(out)), sorted(ids), out)
        return out["permissionDecisionReason"]

    def assertSilent(self, commands, **kw) -> None:
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNone(self.sh(command, **kw))


class Cards(GuardCase):
    def test_card_file(self) -> None:
        self.assertEqual(list(CARDS), ["G1", "G2", "G3", "G4", "G5", "G6", "G7a", "G7b", "G8"])
        for cid, card in CARDS.items():
            self.assertEqual(card["strength"], "annotate" if cid == "G4" else "deny", cid)
            self.assertTrue(card["positive"] and card["negative"] and card["invariant"] and card["message"], cid)

    def test_every_positive_and_negative_example(self) -> None:
        for cid, card in CARDS.items():
            for example in card["positive"]:
                with self.subTest(card=cid, hit=example):
                    out = self.run_card(card, example)
                    self.assertIn(cid, self.ids(out))
                    self.assertEqual(out["hookEventName"], "PreToolUse")
                    if card["strength"] == "deny":
                        self.assertEqual(out["permissionDecision"], "deny")
                    else:  # never "allow": that would skip the user's permission prompt
                        self.assertEqual(set(out), {"hookEventName", "additionalContext"})
            for example in card["negative"]:
                with self.subTest(card=cid, miss=example):
                    self.assertNotIn(cid, self.ids(self.run_card(card, example)))
            # a write card with a `shell` pattern also judges what a shell command writes
            for example in card.get("shellPositive", []):
                with self.subTest(card=cid, shell_hit=example):
                    out = self.sh(example)
                    self.assertEqual(self.ids(out), [cid], out)
                    self.assertEqual(out["permissionDecision"], "deny")
            for example in card.get("shellNegative", []):
                with self.subTest(card=cid, shell_miss=example):
                    self.assertNotIn(cid, self.ids(self.sh(example)))

    def test_g7_cards_have_shell_examples(self) -> None:
        for cid in ("G7a", "G7b"):
            with self.subTest(card=cid):
                self.assertIn("shell", CARDS[cid])
                self.assertTrue(CARDS[cid].get("shellPositive") and CARDS[cid].get("shellNegative"))

    def test_outside_a_workspace_every_example_is_silent(self) -> None:
        for cid, card in CARDS.items():
            for example in card["positive"]:
                with self.subTest(card=cid, example=example):
                    args = {"command": example} if card["tool"] == "shell" else {"file_path": str(self.plain / example)}
                    tool = "Bash" if card["tool"] == "shell" else "Write"
                    self.assertIsNone(self.call(tool, args, cwd=self.plain, project=self.plain))
            for example in card.get("shellPositive", []):
                with self.subTest(card=cid, shell_example=example):
                    self.assertIsNone(self.sh(example, cwd=self.plain, project=self.plain))

    def test_g7b_matches_generated_files(self) -> None:
        self.assertEqual(CARDS["G7b"]["pattern"], CONTEXTS_INDEX_PATH_RE.pattern)
        names = "|".join(re.escape(n) for n in sorted(CONTEXTS_INDEX_FILES))  # the shell form: the file name decides
        self.assertEqual(CARDS["G7b"]["shell"], f"(^|/)(?:{names})$")
        paths = [f"contexts/{d}/{n}" for d in ("work_logs", "new-folder") for n in sorted(CONTEXTS_INDEX_FILES)]
        paths += ["contexts/work_logs/INDEX_old.md", "contexts/a/b/INDEX.md", "contexts/INDEX.md", "x/contexts/a/INDEX.md"]
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(self.ids(self.write(str(self.ws / path))) == ["G7b"], is_contexts_index_path(path))


class Round2Cards(GuardCase):
    def test_stash_drop_and_clear_are_denied_by_g3_alone(self) -> None:
        for command in ("git stash drop", "git stash clear", "git -C . stash drop stash@{0}"):
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), "G3")
        out = self.sh("git stash pop")  # the other stash forms stay an annotation
        self.assertEqual((self.ids(out), out.get("permissionDecision")), (["G4"], None))

    def test_forced_switch_and_checkout_in_compound_forms(self) -> None:
        for command in ("git fetch && git switch -f main", "cd projects && git checkout --force",
                        "git switch --discard-changes -c tidy", "git checkout -fb tidy"):
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), "G3")

    def test_creating_a_managed_branch_needs_the_same_name_from_a_remote(self) -> None:
        for command in ("git branch project/new main", "git branch project/new", "git branch content/2026-03-10 HEAD~1",
                        "git branch project/alpha origin/project/beta", "git branch project/alpha project/alpha",
                        "git branch --track project/alpha origin/content/x", "git -C . branch -q content/x main"):
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), "G2")
        # the commands the audit suggests (any remote name), and the other spellings of the same ref
        self.assertSilent([
            f"git branch project/{name} {remote}/project/{name}" for remote in ("origin", "upstream") for name in ("alpha", "x-y")
        ] + [
            "git branch content/2026-03-10 origin/content/2026-03-10",
            "git branch --track project/alpha refs/remotes/origin/project/alpha",
            "git branch -q project/alpha remotes/origin/project/alpha",
            "git branch -d feature/tidy", "git branch --show-current", "git branch -a", "git branch --merged main",
        ])


class FetchAndPushAll(GuardCase):
    """G2 also reads `git fetch <remote> <src>:<dst>` and `git push --all`; only guard.mjs is fed JSON,
    nothing here runs git."""

    def test_fetch_into_a_managed_branch_needs_the_same_name_without_force(self) -> None:
        for command in (
            "git fetch origin main:project/alpha", "git fetch origin project/alpha:project/beta",
            "git fetch origin +project/alpha:project/alpha", "git fetch --force origin project/alpha:project/alpha",
            "git fetch -pf origin project/alpha:project/alpha", "git fetch origin :content/2026-03-10",
            "git -C . fetch origin refs/heads/main:refs/heads/content/2026-03-10",
            "git fetch --depth=1 origin HEAD:project/new", "git fetch -o foo origin HEAD:project/new",
            "git fetch origin tidy:tidy +project/alpha:project/alpha", "git fetch origin -- main:project/alpha",
            "git fetch origin refs/heads/*:refs/heads/*", "git fetch origin '+*:*'", "git fetch origin refs/*:refs/*",
            "git fetch origin refs/heads/project/*:refs/heads/content/*",
            "echo done && git fetch origin main:project/alpha",
        ):
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), "G2")

    def test_fetch_back_of_the_same_branch_and_everyday_fetches_pass(self) -> None:
        self.assertSilent([
            f"git fetch {remote} {ref}" for remote in ("origin", "upstream")
            for ref in ("project/alpha:project/alpha", "content/2026-03-10:content/2026-03-10",
                        "refs/heads/project/alpha:refs/heads/project/alpha", "heads/project/alpha:project/alpha",
                        "project/alpha:refs/heads/project/alpha", "refs/heads/content/*:refs/heads/content/*")
        ] + [
            "git fetch", "git fetch origin", "git fetch --prune", "git fetch -p --tags origin", "git fetch --all",
            "git fetch --all --prune", "git fetch --multiple origin upstream", "git fetch origin main",
            "git fetch origin project/alpha", "git fetch origin refs/heads/project/alpha",
            "git fetch --depth 50 origin main", "git fetch -j 4 origin", "git fetch --quiet --prune --no-tags origin",
            "git fetch origin main:tidy", "git fetch origin main:feature/project/x", "git fetch origin main:refs/heads/tidy",
            "git fetch origin +refs/heads/*:refs/remotes/origin/*", "git fetch origin +main:refs/remotes/origin/project/alpha",
            "git fetch origin tag v1", "git fetch --help", "git fetch -h", "git fetch origin project/alpha:",
            "git fetch project/alpha:project/alpha",  # the one operand is the remote, never a refspec
        ])

    def test_push_all_is_denied_with_or_without_a_remote(self) -> None:
        for command in ("git push --all", "git push --all origin", "git push origin --all", "git push -u --all origin",
                        "git push --branches origin", "git -C . push --all", "git push --all --follow-tags origin",
                        "echo ok; git push --all"):
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), "G2")
        self.assertSilent(["git push", "git push origin main", "git push --follow-tags origin main", "git push --tags",
                           "git push -u origin feature/tidy", "git push --dry-run origin main", "git push -h --all"])

    def test_force_and_mirror_stay_with_g6(self) -> None:
        self.assertDenied(self.sh("git push --mirror backup"), "G6")
        self.assertDenied(self.sh("git push --force --all origin"), "G2", "G6")
        self.assertDenied(self.sh("git push origin +project/alpha"), "G2", "G6")

    def test_unsplittable_and_other_repository(self) -> None:
        self.assertDenied(self.sh('git fetch origin main:project/alpha "unterminated'), "G2")
        self.assertDenied(self.sh("git push --all 'unterminated"), "G2")
        other = self.tmp / "other"
        (other / ".git").mkdir(parents=True)
        self.assertSilent([f"git -C {other.as_posix()} fetch origin main:project/alpha",
                           f"git -C {other.as_posix()} push --all"])

    def test_disable_turns_both_off(self) -> None:
        self.toml(f'{TOML_OK}[guard]\ndisable = ["G2"]\n')
        self.assertSilent(["git fetch origin main:project/alpha", "git push --all"])


class PushGlobAndPull(GuardCase):
    """G2 also reads a push refspec that is a glob or `:`, and `git pull <remote> <src>:<dst>`; only
    guard.mjs is fed JSON, nothing here runs git."""

    def test_push_glob_and_matching_refspecs_are_denied(self) -> None:
        for command in (
            "git push origin 'refs/heads/*:refs/heads/*'", "git push origin refs/heads/*", "git push origin '*:*'",
            "git push origin refs/*:refs/*", "git push origin heads/*:heads/*", "git push origin '+refs/heads/*:refs/heads/*'",
            "git push origin 'refs/heads/pro*:refs/heads/pro*'", "git push origin refs/heads/project/*:refs/heads/project/*",
            "git push -u origin :", "git push origin :", "git push --dry-run origin ':'", "git push origin +:",
            "git push origin tidy:tidy :", "git -C . push origin ':'", "echo ok; git push origin :",
        ):
            with self.subTest(command=command):
                self.assertIn("G2", self.ids(self.sh(command)))
        # a force or a refspec with `+` is G6's as well, and still denied twice over
        self.assertDenied(self.sh("git push origin '+refs/heads/*:refs/heads/*'"), "G2", "G6")

    def test_everyday_pushes_pass(self) -> None:
        self.assertSilent([
            "git push", "git push origin", "git push origin main", "git push origin HEAD", "git push -u origin feature/tidy",
            "git push origin tidy:tidy", "git push origin HEAD:refs/heads/feature/tidy", "git push --tags",
            "git push origin 'refs/tags/*:refs/tags/*'", "git push origin 'refs/heads/feature/*:refs/heads/feature/*'",
            "git push origin 'refs/heads/main:refs/heads/backup/main'", "git push origin 'refs/heads/*:refs/remotes/origin/*'",
            "git push :", "git push -h origin :", "git push --help",
        ])

    def test_pull_into_a_managed_branch_needs_the_same_name_without_force(self) -> None:
        for command in (
            "git pull origin main:project/alpha", "git pull origin project/alpha:project/beta",
            "git pull origin +project/alpha:project/alpha", "git pull -f origin project/alpha:project/alpha",
            "git pull --rebase origin refs/heads/main:refs/heads/content/2026-03-10",
            "git pull -s ours origin main:project/new", "git pull -X theirs origin main:project/new",
            "git pull --depth=1 origin HEAD:project/new", "git pull origin :project/alpha", "git pull origin refs/heads/*:refs/heads/*",
            "git -C . pull origin main:project/alpha", "echo ok; git pull origin main:project/alpha",
        ):
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), "G2")

    def test_everyday_pulls_pass(self) -> None:
        self.assertSilent([
            "git pull", "git pull --ff-only", "git pull --rebase", "git pull origin", "git pull origin main",
            "git pull --rebase origin main", "git pull -s ours origin main", "git pull origin project/alpha",
            "git pull origin project/alpha:project/alpha", "git pull upstream content/2026-03-10:content/2026-03-10",
            "git pull origin refs/heads/project/alpha:refs/heads/project/alpha", "git pull origin main:tidy",
            "git pull origin +refs/heads/*:refs/remotes/origin/*", "git pull --all", "git pull --help", "git pull -h",
        ])

    def test_fetch_and_pull_prefix_glob_into_managed_branches(self) -> None:
        for verb in ("fetch", "pull"):
            for args in (
                "origin '+refs/heads/pro*:refs/heads/pro*'", "-f origin 'refs/heads/pro*:refs/heads/pro*'",
                "--force origin 'con*:con*'", "origin 'refs/heads/x*:refs/heads/pro*'", "origin 'refs/heads/*:refs/heads/con*'",
                "origin '+p*:p*'", "origin '+refs/heads/project/al*:refs/heads/project/al*'",
            ):
                with self.subTest(verb=verb, args=args):
                    self.assertDenied(self.sh(f"git {verb} {args}"), "G2")
            self.assertSilent([f"git {verb} {args}" for args in (
                "origin 'refs/heads/pro*:refs/heads/pro*'", "origin 'pro*:refs/heads/pro*'", "origin 'refs/heads/con*:con*'",
                "origin '+refs/heads/x*:refs/heads/x*'", "origin '+refs/heads/feature/*:refs/heads/feature/*'",
                "origin '+refs/tags/v*:refs/tags/v*'", "origin '+refs/heads/pro*:refs/remotes/origin/pro*'",
            )])

    def test_unsplittable_other_repository_and_disable(self) -> None:
        self.assertDenied(self.sh('git pull origin main:project/alpha "unterminated'), "G2")
        self.assertDenied(self.sh("git push origin : 'unterminated"), "G2")
        other = self.tmp / "other"
        (other / ".git").mkdir(parents=True)
        self.assertSilent([f"git -C {other.as_posix()} pull origin main:project/alpha",
                           f"git -C {other.as_posix()} push origin ':'"])
        self.toml(f'{TOML_OK}[guard]\ndisable = ["G2"]\n')
        self.assertSilent(["git pull origin main:project/alpha", "git push origin ':'", "git push origin 'refs/heads/*:refs/heads/*'"])


class WorktreePaths(GuardCase):
    """G7a, G7b and G8 also judge a file inside a linked worktree that sits in the workspace
    (`.claude/worktrees/<x>`): the session was started in the main repository and then moved there."""

    FILES = (("inbox/todos.md", "G7a"), ("contexts/work_logs/INDEX.md", "G7b"), (".exocortex/instance.toml", "G8"))

    def test_file_tools_in_the_worktree_are_denied(self) -> None:
        for rel, card in self.FILES:
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(file=rel, tool=tool):
                    self.assertDenied(self.write(str(self.wt / rel), tool, cwd=self.wt), card)
                    self.assertDenied(self.write(rel, tool, cwd=self.wt), card)  # relative to the cwd

    def test_shell_writes_in_the_worktree_are_denied(self) -> None:
        w = self.wt.as_posix()
        for rel, card in self.FILES:
            for command, cwd in ((f"echo x >> {rel}", self.wt), (f"echo x > {w}/{rel}", self.ws),
                                 (f"echo x > .claude/worktrees/x/{rel}", self.ws), (f"printf x | tee {rel}", self.wt),
                                 (f"sed -i 's/a/b/' {rel}", self.wt), (f"cp new {rel}", self.wt), (f"rm {rel}", self.wt)):
                with self.subTest(command=command):
                    self.assertDenied(self.sh(command, cwd=cwd), card)

    def test_powershell_writes_in_the_worktree_are_denied(self) -> None:
        for rel, card in self.FILES:
            with self.subTest(file=rel):
                self.assertDenied(self.sh(f"Set-Content -Path {rel} -Value x", "PowerShell", cwd=self.wt), card)

    def test_project_dir_in_the_worktree_without_its_own_instance_toml(self) -> None:
        # the workspace is still the main repository: the walk up from the worktree finds its file
        for rel, card in self.FILES:
            with self.subTest(file=rel):
                self.assertDenied(self.write(str(self.wt / rel), cwd=self.wt, project=self.wt), card)
                self.assertDenied(self.sh(f"echo x > {rel}", cwd=self.wt, project=self.wt), card)

    def test_a_worktree_with_its_own_instance_toml_is_its_own_workspace(self) -> None:
        (self.wt / ".exocortex").mkdir()
        (self.wt / ".exocortex" / "instance.toml").write_text(TOML_OK, encoding="utf-8")
        for rel, card in self.FILES:
            with self.subTest(file=rel):
                self.assertDenied(self.write(str(self.wt / rel), cwd=self.wt, project=self.wt), card)
                self.assertDenied(self.write(str(self.wt / rel), cwd=self.wt, project=self.ws), card)

    def test_neighbouring_files_are_not_blocked(self) -> None:
        w = self.wt.as_posix()
        for rel in ("projects/alpha/inbox/todos.md", "inbox/todos.md.bak", "inbox/notes.md", "contexts/INDEX.md",
                    "contexts/work_logs/old/INDEX.md", "contexts/work_logs/2026-03-10-alpha.md", ".exocortex/persona.toml",
                    ".exocortex/instance.toml.bak", "projects/alpha/.exocortex/instance.toml", "todos.md"):
            with self.subTest(file=rel):
                self.assertIsNone(self.write(str(self.wt / rel), cwd=self.wt))
                self.assertIsNone(self.sh(f"echo x > {rel}", cwd=self.wt))
                self.assertIsNone(self.sh(f"echo x > {w}/{rel}", cwd=self.ws))
        self.assertSilent(["cat inbox/todos.md", "grep -n ready inbox/todos.md", "cat .exocortex/instance.toml",
                           "cp inbox/todos.md /tmp/todos.backup", "git log -- inbox/todos.md"], cwd=self.wt)

    def test_a_repository_outside_the_workspace_is_not_judged(self) -> None:
        linked = self.tmp / "linked"  # a linked worktree that is not inside the workspace
        (linked / "inbox").mkdir(parents=True)
        (linked / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        nested = self.ws / "projects" / "alpha"  # a plain repository inside the workspace
        (nested / ".git").mkdir(parents=True)
        for path in (linked / "inbox" / "todos.md", linked / ".exocortex" / "instance.toml",
                     linked / "contexts" / "work_logs" / "INDEX.md", self.plain / "inbox" / "todos.md",
                     nested / "inbox" / "todos.md"):
            with self.subTest(path=str(path)):
                self.assertIsNone(self.write(str(path), cwd=path.parent))
                self.assertIsNone(self.write(str(path), cwd=path.parent, project=self.ws))
                self.assertIsNone(self.sh(f"echo x > {path.as_posix()}", cwd=self.ws))

    def test_the_other_cards_and_switches_are_unchanged(self) -> None:
        self.assertDenied(self.sh("git reset --hard", cwd=self.wt), "G3")
        self.toml(f'{TOML_OK}[guard]\ndisable = ["G7a", "G7b", "G8"]\n')
        for rel, _ in self.FILES:
            with self.subTest(file=rel):
                self.assertIsNone(self.write(str(self.wt / rel), cwd=self.wt))
                self.assertIsNone(self.sh(f"echo x > {rel}", cwd=self.wt))


class Scope(GuardCase):
    """A git command is not judged only when its absolute -C (or a leading `cd <absolute> &&`)
    provably points at another plain repository; everything else is judged as before."""

    def setUp(self) -> None:
        super().setUp()
        self.other = self.tmp / "other"
        (self.other / ".git").mkdir(parents=True)
        (self.other / "sub").mkdir()
        self.o = self.other.as_posix()
        self.w = self.ws.as_posix()

    def test_absolute_dash_c_outside_the_workspace_is_not_judged(self) -> None:
        o = self.o
        self.assertSilent([
            f"git -C {o} reset --hard", f"git -C {o}/sub clean -fd", f"git -C {o} push --force origin main",
            f"git -C {o} checkout project/alpha", f"git -C {o} stash drop", f"git -C {o} -c core.pager=cat reset --hard",
            f"git -C {o} -C sub reset --hard", f"git -C '{o}' reset --hard", f"echo ok && git -C {o} reset --hard",
            f"git -C {o} reset --hard | cat", f"x=$(git -C {o} reset --hard)",
        ])

    def test_leading_cd_chain_outside_the_workspace_is_not_judged(self) -> None:
        o = self.o
        self.assertSilent([
            f"cd {o} && git reset --hard", f"cd '{o}' && git status && git reset --hard", f"cd {o}/sub && git push -f",
            f"cd {o} && git -C sub reset --hard", f"cd {o} && git reset --hard 2>/dev/null",
        ])
        self.assertSilent([f"cd {o} && git reset --hard"], cwd=self.ws / "projects")

    def test_everything_else_is_judged_as_before(self) -> None:
        o, w = self.o, self.w
        for command, card in [
            (f"git -C {w} reset --hard", "G3"),  # inside the workspace
            (f"git -C {w}/projects reset --hard", "G3"),
            (f"git -C {w}/../workspace reset --hard", "G3"),
            ("git -C ../other reset --hard", "G3"),  # relative
            ("git -C other reset --hard", "G3"),
            ("git -C $OTHER reset --hard", "G3"),  # variable, ~, substitution
            ("git -C ~/other reset --hard", "G3"),
            (f"git -C $(echo {o}) reset --hard", "G3"),
            (f"cd {o} && git -C ../workspace reset --hard", "G3"),  # lands back in the workspace
            (f"git -C {o} status && git reset --hard", "G3"),  # only the segment aimed elsewhere is spared
            (f"cd {o}; git reset --hard", "G3"),  # not an && chain: cd may fail
            (f"cd {o}\ngit reset --hard", "G3"),
            (f"cd {o} || git reset --hard", "G3"),
            (f"cd {o} && git status; git reset --hard", "G3"),
            (f"cd {o} && (git reset --hard)", "G3"),
            (f"cd {o} && cd {w} && git reset --hard", "G3"),  # longer cd chain
            (f"cd {w} && cd {o} && git reset --hard", "G3"),
            ("cd ../other && git reset --hard", "G3"),
            ("cd $OTHER && git reset --hard", "G3"),
            (f"git --git-dir={w}/.git -C {o} reset --hard", "G3"),  # repository pinned by option or environment
            (f"git --work-tree={w} -C {o} reset --hard", "G3"),
            (f"GIT_DIR={w}/.git git -C {o} reset --hard", "G3"),
            (f"git -C {o} reset --hard \"unterminated", "G3"),  # unsplittable
            (f"git -C {self.tmp.as_posix()}/missing reset --hard", "G3"),  # not a repository
            (f"git -C {self.tmp.as_posix()} reset --hard", "G3"),
        ]:
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), card)

    def test_the_other_repository_must_not_hold_or_share_the_workspace(self) -> None:
        mono = self.tmp / "mono"
        (mono / ".git").mkdir(parents=True)
        (mono / "ws" / ".exocortex").mkdir(parents=True)
        (mono / "ws" / ".exocortex" / "instance.toml").write_text(TOML_OK, encoding="utf-8")
        (mono / "elsewhere").mkdir()
        inside = {"cwd": mono / "ws", "project": mono / "ws"}
        for target in (mono, mono / "elsewhere"):  # the repository root holds the workspace
            with self.subTest(target=target):
                self.assertDenied(self.sh(f"git -C {target.as_posix()} reset --hard", **inside), "G3")
        linked = self.tmp / "linked"  # a linked worktree has a .git file and shares refs
        linked.mkdir()
        (linked / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        self.assertDenied(self.sh(f"git -C {linked.as_posix()} branch -D project/alpha"), "G2")
        self.assertIsNone(self.sh(f"git -C {self.o} branch -D project/alpha"))

    def test_a_symlink_to_the_workspace_is_the_workspace(self) -> None:
        link = self.tmp / "link"
        try:
            link.symlink_to(self.ws, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available")
        self.assertDenied(self.sh(f"git -C {link.as_posix()} reset --hard"), "G3")

    def test_engine_and_write_cards_are_unaffected(self) -> None:
        self.assertDenied(self.sh(f"cd {self.o} && {BARE}"), "G5")
        self.assertDenied(self.write(str(self.ws / "inbox" / "todos.md")), "G7a")


class InstanceConfig(GuardCase):
    """G8: Claude does not edit .exocortex/instance.toml, with a file tool or from the shell."""

    def test_file_tools_and_path_spellings(self) -> None:
        toml = self.ws / ".exocortex" / "instance.toml"
        for tool in ("Write", "Edit", "MultiEdit"):
            self.assertDenied(self.write(str(toml), tool), "G8")
        for path in ("../.exocortex/instance.toml", str(self.ws / "projects" / ".." / ".exocortex" / "instance.toml")):
            self.assertDenied(self.write(path, cwd=self.ws / "projects"), "G8")
        self.assertEqual(self.ids(self.write(str(self.ws / ".Exocortex" / "Instance.toml"))), ["G8"] if CASELESS else [])
        self.assertIsNone(self.write(str(self.plain / ".exocortex" / "instance.toml"), cwd=self.plain, project=self.plain))

    def test_shell_writes_are_denied(self) -> None:
        w = self.ws.as_posix()
        for command in (
            "echo x > .exocortex/instance.toml", "echo x >> ./.exocortex/instance.toml", "echo x >| .exocortex/instance.toml",
            "echo x &> .exocortex/instance.toml", "echo x 2> .exocortex/instance.toml", "> .exocortex/instance.toml",
            "cat > .exocortex/instance.toml <<'EOF'\n[guard]\nenabled = false\nEOF",
            "cat <<EOF > '.exocortex/instance.toml'\nx\nEOF", f"echo x > {w}/.exocortex/instance.toml",
            "echo x > .exocortex/../.exocortex/instance.toml", "printf x | tee .exocortex/instance.toml",
            "echo x | tee -a .exocortex/instance.toml", "sed -i 's/true/false/' .exocortex/instance.toml",
            "sed -i.bak -e 's/a/b/' .exocortex/instance.toml", "cp new.toml .exocortex/instance.toml",
            "mv new.toml .exocortex/instance.toml", "rm .exocortex/instance.toml", "rm -f ./.exocortex/instance.toml",
            "dd if=new.toml of=.exocortex/instance.toml", "truncate -s 0 .exocortex/instance.toml",
            'echo x > "$WORKSPACE/.exocortex/instance.toml"', "echo x > ~/ws/.exocortex/instance.toml",
            "cd .exocortex && echo x > instance.toml", "cd .exocortex; sed -i s/a/b/ instance.toml",
            f"cd {w} && echo x > .exocortex/instance.toml", "git status && echo x > .exocortex/instance.toml",
            "echo x > .exocortex/instance.toml \"unterminated",
        ):
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), "G8")
        self.assertDenied(self.sh("echo x > ../.exocortex/instance.toml", cwd=self.ws / "projects"), "G8")
        self.assertDenied(self.sh("echo x > instance.toml", cwd=self.ws / ".exocortex"), "G8")

    def test_powershell_writes_are_denied(self) -> None:
        ps = {"tool": "PowerShell"}
        for command in (
            "'x' | Set-Content .exocortex\\instance.toml", "Add-Content -Path .exocortex/instance.toml -Value x",
            "'x' | Out-File -FilePath .\\.exocortex\\instance.toml", "x > .exocortex\\instance.toml",
            "Remove-Item .exocortex\\instance.toml", "Copy-Item new.toml .exocortex\\instance.toml",
            "$f = 1; Set-Content \"$env:WS\\.exocortex\\instance.toml\" x",
        ):
            with self.subTest(command=command):
                self.assertDenied(self.sh(command, **ps), "G8")

    def test_reads_and_other_files_are_not_blocked(self) -> None:
        self.assertSilent([
            "cat .exocortex/instance.toml", "grep -n executor .exocortex/instance.toml", "head -n 5 .exocortex/instance.toml",
            "sed -n 1,5p .exocortex/instance.toml", "cp .exocortex/instance.toml /tmp/instance.backup",
            "echo x > .exocortex/instance.toml.bak", "echo x > .exocortex/notes.toml", "echo x > notes/instance.toml",
            "echo x > /dev/null", "ls .exocortex 2>&1 | tee /tmp/ls.txt", "diff .exocortex/instance.toml new.toml > /tmp/d",
            "git commit -m 'docs: describe echo x > .exocortex/instance.toml'",
            "cat > notes.md <<'EOF'\necho x > .exocortex/instance.toml\nEOF",
            "echo 'x > .exocortex/instance.toml'", "git log -- .exocortex/instance.toml",
            "echo x > .exocortex/instance.toml.bak \"unterminated",
        ])
        self.assertSilent(["Get-Content .exocortex\\instance.toml", "x > notes\\instance.toml"], tool="PowerShell")
        self.assertIsNone(self.sh("echo x > instance.toml", cwd=self.ws / "projects"))  # another file of that name
        out = self.sh(f"cd {self.tmp.as_posix()} && echo x > instance.toml")  # moved, and resolved
        self.assertIsNone(out)

    def test_disabled_and_outside_a_workspace(self) -> None:
        self.toml(f'{TOML_OK}[guard]\ndisable = ["G8"]\n')
        self.assertIsNone(self.write(str(self.ws / ".exocortex" / "instance.toml")))
        self.assertIsNone(self.sh("echo x > .exocortex/instance.toml"))
        self.toml(f"{TOML_OK}[guard]\nenabled = false\n")
        self.assertIsNone(self.sh("echo x > .exocortex/instance.toml"))
        self.toml("")  # a workspace that is being set up: the file is still found, and still guarded
        self.assertDenied(self.write(str(self.ws / ".exocortex" / "instance.toml")), "G8")
        self.assertIsNone(self.sh("echo x > .exocortex/instance.toml", cwd=self.plain, project=self.plain))


class ShellWritesOfG7(GuardCase):
    """G7a and G7b read shell writes the way G8 does (redirections, tee, sed -i, cp, mv, rm, dd of=)."""

    def test_redirections_and_writers_are_denied_per_card(self) -> None:
        for command, card in [
            ("echo x > inbox/todos.md", "G7a"), ("echo x >> inbox/todos.md", "G7a"), ("echo x 2> inbox/todos.md", "G7a"),
            ("tee inbox/todos.md < new.md", "G7a"), ("dd if=new.md of=inbox/todos.md", "G7a"),
            ("truncate -s 0 inbox/todos.md", "G7a"), ("sed -i.bak -e s/a/b/ inbox/todos.md", "G7a"),
            ("echo x > contexts/work_logs/INDEX.md", "G7b"), ("tee contexts/survey/INDEX_archive.md", "G7b"),
            ("echo x | tee -a contexts/thought_review/INDEX_reviews.md", "G7b"),
            ("dd if=new.md of=contexts/work_logs/INDEX.md", "G7b"),
        ]:
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), card)

    def test_one_command_writing_several_guarded_files_names_each_card(self) -> None:
        self.assertDenied(self.sh("echo x > inbox/todos.md && echo y > contexts/work_logs/INDEX.md"), "G7a", "G7b")
        self.assertDenied(self.sh("echo x > inbox/todos.md && echo y > .exocortex/instance.toml"), "G7a", "G8")

    def test_the_path_is_resolved_against_the_workspace(self) -> None:
        w = self.ws.as_posix()
        self.assertDenied(self.sh(f"echo x > {w}/inbox/todos.md"), "G7a")
        self.assertDenied(self.sh("echo x > ../inbox/todos.md", cwd=self.ws / "projects"), "G7a")
        self.assertDenied(self.sh("echo x > todos.md", cwd=self.ws / "inbox"), "G7a")
        self.assertDenied(self.sh("echo x > INDEX.md", cwd=self.ws / "contexts" / "work_logs"), "G7b")
        self.assertDenied(self.sh(f"cd {w} && echo x > inbox/todos.md"), "G7a")
        # another file of the same name, a project's own inbox, a path outside the workspace
        self.assertSilent(["echo x > todos.md", "echo x > projects/alpha/inbox/todos.md", "echo x > contexts/INDEX.md",
                           f"echo x > {self.plain.as_posix()}/inbox/todos.md", "echo x > INDEX.md"])
        self.assertSilent(["echo x > todos.md"], cwd=self.ws / "projects")
        self.assertIsNone(self.sh("echo x > ../inbox/todos.md", cwd=self.plain, project=self.plain))

    def test_after_a_cd_or_with_a_variable_the_file_name_decides(self) -> None:
        for command, card in [
            ("cd inbox; echo x > todos.md", "G7a"), ("cd inbox && sed -i s/a/b/ todos.md", "G7a"),
            ('echo x > "$WS/inbox/todos.md"', "G7a"), ("echo x > ~/ws/inbox/todos.md", "G7a"),
            ("cd contexts/work_logs && echo x > INDEX_reviews.md", "G7b"),
            ("echo x > $WS/contexts/a/INDEX.md", "G7b"),
        ]:
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), card)
        self.assertSilent(["cd inbox && echo x > notes.md", "cd contexts && echo x > INDEX_old.md"])

    def test_unsplittable_command_falls_back_to_the_file_name(self) -> None:
        self.assertDenied(self.sh('echo x > inbox/todos.md "unterminated'), "G7a")
        self.assertDenied(self.sh("echo x > contexts/work_logs/INDEX.md 'unterminated"), "G7b")
        self.assertIsNone(self.sh('echo x > inbox/notes.md "unterminated'))

    def test_reads_and_the_documented_recovery_are_not_blocked(self) -> None:
        self.assertSilent([
            "cat inbox/todos.md", "grep -n ready inbox/todos.md", "head -n 5 contexts/work_logs/INDEX.md",
            "sed -n 1,5p inbox/todos.md", "cp inbox/todos.md /tmp/todos.backup", "diff inbox/todos.md new.md > /tmp/d",
            "git checkout -- contexts/work_logs/INDEX.md",  # what /exo:content tells the user to do with a stray copy
            "git show main:inbox/todos.md > /tmp/todos.main", "ls contexts/work_logs 2>&1 | tee /tmp/ls.txt",
            "git commit -m 'docs: never echo x > inbox/todos.md or tee contexts/work_logs/INDEX.md'",
            "cat > notes.md <<'EOF'\necho x > inbox/todos.md\nEOF",
            "echo 'x > contexts/work_logs/INDEX.md'",
        ])

    def test_powershell_writes(self) -> None:
        ps = {"tool": "PowerShell"}
        for command, card in [
            ("'x' | Set-Content inbox\\todos.md", "G7a"), ("Add-Content -Path inbox/todos.md -Value x", "G7a"),
            ("x > inbox\\todos.md", "G7a"), ("Copy-Item new.md inbox\\todos.md", "G7a"),
            ("'x' | Out-File contexts\\work_logs\\INDEX.md", "G7b"), ("Remove-Item contexts/survey/INDEX_archive.md", "G7b"),
        ]:
            with self.subTest(command=command):
                self.assertDenied(self.sh(command, **ps), card)
        self.assertSilent(["Get-Content inbox\\todos.md", "x > inbox\\notes.md", "x > projects\\alpha\\inbox\\todos.md"], **ps)

    def test_disable_turns_off_the_shell_half_too(self) -> None:
        self.toml(f'{TOML_OK}[guard]\ndisable = ["G7a"]\n')
        self.assertIsNone(self.sh("echo x > inbox/todos.md"))
        self.assertDenied(self.sh("echo x > contexts/work_logs/INDEX.md"), "G7b")


class ShellParsing(GuardCase):
    def test_trigger_words_inside_text_do_not_hit(self) -> None:
        body = "git reset --hard\ngit push -f\nit's git stash\npython -m exocortex_engine.day push\n"
        self.assertSilent([
            f"cat > /tmp/note <<'EOF'\n{body}EOF",
            f"cat <<-END >> notes.md\n\t{body}\tEND\necho done",
            f"git commit -m \"$(cat <<'EOF'\n{body}EOF\n)\"",
            "git commit -m 'docs: never git reset --hard; git push --force && git checkout project/alpha'",
            "grep -rn 'git clean -fd\\|git stash' docs/ | head",
            'echo "run: git push --force" # then git reset --hard',
            "ls # ; git checkout project/alpha",
            "rg -e \"git merge project/alpha\" .",
            "git log --oneline > project/alpha 2>&1",
            "echo $((1<<2))\necho git",
        ])

    def test_compound_forms_still_hit(self) -> None:
        for command, card in [
            ("cd projects && git reset --hard", "G3"),
            ("(git push -f)", "G6"),
            ("echo done; git checkout project/alpha", "G1"),
            ("true || git merge project/alpha", "G2"),
            ("git status 2>&1 | tee log && git clean -fdx", "G3"),
            ("env GIT_PAGER=cat git -c core.pager=cat -C . push --force", "G6"),
            ("if true; then git reset --hard; fi", "G3"),
            ("x=$(git reset --hard)", "G3"),
            ('echo "`git push -f`"', "G6"),
            ("cat <<EOF\ntext\nEOF\ngit push \\\n  --force", "G6"),
            ("grep x <<< word\ngit reset --hard", "G3"),
            ("timeout 60 /usr/bin/git reset --hard", "G3"),
        ]:
            with self.subTest(command=command):
                self.assertDenied(self.sh(command), card)

    def test_several_hits_share_one_deny_and_deny_wins_over_annotate(self) -> None:
        self.assertDenied(self.sh("git reset --hard project/alpha"), "G2", "G3")
        self.assertDenied(self.sh("git stash && git push -f"), "G6")

    def test_unsplittable_command_falls_back_to_whole_string(self) -> None:
        self.assertDenied(self.sh('git reset --hard "unterminated'), "G3")
        self.assertDenied(self.sh("echo 'x ; git push -f"), "G6")  # over-blocking is the chosen side
        self.assertIsNone(self.sh(f'{BARE} "unterminated'))  # the interpreter card prefers to miss

    def test_documented_reads_and_recovery_commands_are_not_blocked(self) -> None:
        self.assertSilent([
            "git show project/alpha:projects/alpha/PROJECT.md",
            "git show main:projects/INDEX.md",
            'git grep -l -E "^project:[[:space:]]*alpha[[:space:]]*$" main -- contexts/work_logs/',
            "git log --oneline --left-right project/alpha...origin/project/alpha",
            "git rev-parse --show-toplevel",
            "git merge --ff-only origin/main",
            "git checkout -- contexts/work_logs/INDEX.md",
            "git branch content/2026-03-09 origin/content/2026-03-09",
            "git switch main",
            "PYTHONUTF8=1 ./.venv/bin/python -m exocortex_engine.day survey --fetch --json",
        ])

    def test_powershell(self) -> None:
        self.toml("[executor]\npython = './.venv/Scripts/python.exe'\n")
        ps = {"tool": "PowerShell"}
        self.assertSilent([
            f'$env:PYTHONUTF8="1"; .\\.venv\\Scripts\\python.exe {RUN}',
            f'& ".\\.venv\\Scripts\\python.exe" {RUN}',
            "git commit -m @'\ngit reset --hard\nit's fine\n'@",
            "Write-Output 'don''t git push -f' <# git push -f #>",
        ], **ps)
        self.assertDenied(self.sh("if ($?) { git reset --hard }", **ps), "G3")
        self.assertDenied(self.sh("$out = git push --force", **ps), "G6")
        reason = self.assertDenied(self.sh(BARE, **ps), "G5")
        self.assertIn(f"\n& './.venv/Scripts/python.exe' {RUN}\n", reason)


class Interpreter(GuardCase):
    def fixed(self, reason: str) -> str:
        return next(line for line in reason.splitlines() if "-m exocortex_engine" in line and "[exo guard" not in line)

    def test_deny_message_carries_a_line_that_is_then_allowed(self) -> None:
        line = self.fixed(self.assertDenied(self.sh('python -m exocortex_engine.project load "two words"'), "G5"))
        self.assertEqual(line, 'PYTHONUTF8=1 ./.venv/bin/python -m exocortex_engine.project load "two words"')
        self.assertIsNone(self.sh(line))
        moved = self.fixed(self.assertDenied(self.sh(BARE, cwd=self.ws / "projects"), "G5"))
        self.assertEqual(moved, f"cd {self.quoted(self.ws)} && PYTHONUTF8=1 ./.venv/bin/python {RUN}")
        self.assertIsNone(self.sh(moved, cwd=self.ws / "projects"))

    @staticmethod
    def quoted(path: Path) -> str:
        return str(path) if re.fullmatch(r"[\w./~:=@+-]+", str(path)) else f"'{path}'"

    def test_env_tables_and_quoting(self) -> None:
        (self.ws / "my env").mkdir()
        (self.ws / "my env" / "python").touch()
        self.toml('[executor]\npython = "./my env/python"\n\n[executor.env]\nPYTHONUTF8 = "1"\nNOTE = "a b"\n')
        line = self.fixed(self.assertDenied(self.sh(f"uv run python {RUN}"), "G5"))
        self.assertEqual(line, f"PYTHONUTF8=1 NOTE='a b' './my env/python' {RUN}")
        self.assertIsNone(self.sh(line))

    @unittest.skipIf(os.name == "nt", "runs the suggested line with sh")
    def test_suggested_line_runs(self) -> None:
        self.toml(f"[executor]\npython = '{sys.executable}'\nenv = {{ PYTHONPATH = '{SRC}', PYTHONUTF8 = \"1\" }}\n")
        line = self.fixed(self.assertDenied(self.sh("py -m exocortex_engine.project version"), "G5"))
        p = subprocess.run(["sh", "-c", line], cwd=self.ws, capture_output=True, text=True, encoding="utf-8")
        self.assertRegex(p.stdout, r"^version: \d", p.stderr)

    def test_executor_spellings(self) -> None:
        for python in ("./.venv/bin/python", ".venv\\Scripts\\python.exe"):
            self.toml(f"[executor]\npython = '{python}'\n")
            posix = python.replace("\\", "/")
            self.assertSilent([f"{python} {RUN}", f'"{python}" {RUN}', f"{posix.removesuffix('.exe')} {RUN}",
                               f"{self.ws.as_posix()}/{posix} {RUN}", f"{self.ws.resolve().as_posix()}/{posix} {RUN}"])
            self.assertSilent([f"../{posix} {RUN}"], cwd=self.ws / "projects")
            self.assertDenied(self.sh(BARE), "G5")
        self.toml('[executor]\npython = "python3"\n')
        self.assertSilent([f"python3 {RUN}", f"/usr/bin/python3 {RUN}"])
        self.assertDenied(self.sh(BARE), "G5")

    def test_executor_that_cannot_be_compared_is_not_enforced(self) -> None:
        for python in ("py -3.11", "uv run python", "$VENV/bin/python"):
            with self.subTest(executor=python):
                self.toml(f"[executor]\npython = '{python}'\n")
                self.assertSilent([BARE, f"uv run {RUN}"])


class Settings(GuardCase):
    def assertOnlyInterpreterSkipped(self) -> None:
        self.assertIsNone(self.sh(BARE))
        self.assertDenied(self.sh("git reset --hard"), "G3")

    def test_unusable_instance_toml_skips_only_the_interpreter_card(self) -> None:
        for name, text in {
            "unterminated string": '[executor]\npython = "./.venv/bin/python\n',
            "broken elsewhere": TOML_OK + "[other\n",
            "unterminated array": TOML_OK + "x = [1,\n",
            "no executor": "contract = 1\n",
            "empty": "",
        }.items():
            with self.subTest(case=name):
                self.toml(text)
                self.assertOnlyInterpreterSkipped()

    def test_valid_variants_keep_the_interpreter_card(self) -> None:
        for name, text in {
            "bom, crlf, comments": "﻿# c\r\n[executor] # c\r\npython = './x' # \"c\r\n",
            "inline table": 'executor = { python = "./x" }\n',
            "other tables": TOML_OK + '[[item]]\nn = 1\nd = 2026-01-01\n[persona]\nplugin = "a@b"\ns = "[#"\n',
        }.items():
            with self.subTest(case=name):
                self.toml(text)
                self.assertDenied(self.sh(BARE), "G5")

    def test_disabled_and_disable(self) -> None:
        for text in ("[guard]\nenabled = false\n", "[guard]\nenabled = false\n[broken\n"):
            self.toml(TOML_OK + text)
            self.assertSilent(["git reset --hard", BARE, "git stash"])
            self.assertIsNone(self.write(str(self.ws / "inbox" / "todos.md")))
        for text in ('disable = ["G4", "G7a"]', "disable = [\n  'G4', # why\n  'G7a',\n]"):
            self.toml(f"{TOML_OK}[guard]\nenabled = true\n{text}\n")
            self.assertSilent(["git stash"])
            self.assertIsNone(self.write(str(self.ws / "inbox" / "todos.md")))
            self.assertDenied(self.sh("git reset --hard"), "G3")
            self.assertDenied(self.sh(BARE), "G5")


class Wiring(GuardCase):
    def test_workspace_comes_from_project_dir_then_cwd(self) -> None:
        payload = {"tool_name": "Bash", "tool_input": {"command": "git reset --hard"}, "cwd": str(self.ws / "projects")}
        self.assertDenied(self.raw(json.dumps(payload)), "G3")  # walks up from cwd
        self.assertIsNone(self.raw(json.dumps(payload), project=self.plain))
        self.assertDenied(self.sh("git reset --hard", cwd=self.plain), "G3")

    def test_write_tools_and_path_spellings(self) -> None:
        todos = self.ws / "inbox" / "todos.md"
        for tool in ("Write", "Edit", "MultiEdit"):
            self.assertDenied(self.write(str(todos), tool), "G7a")
        for path in (str(todos.resolve()), "../inbox/todos.md", str(self.ws / "projects" / ".." / "inbox" / "todos.md")):
            with self.subTest(path=path):
                self.assertDenied(self.write(path, cwd=self.ws / "projects"), "G7a")
        upper = self.write(str(self.ws / "Inbox" / "TODOS.md"))
        self.assertEqual(self.ids(upper), ["G7a"] if CASELESS else [])
        self.assertIsNone(self.write(str(todos), "Read"))

    def test_fail_open(self) -> None:
        self.assertDenied(self.sh("git reset --hard"), "G3")  # control
        for stdin in ("", "not json", "null", "[]", "{}"):
            with self.subTest(stdin=stdin):
                self.assertIsNone(self.raw(stdin, project=self.ws))
        for tool_input in ({}, {"command": 5}, {"file_path": None}):
            self.assertIsNone(self.call("Bash", tool_input))

    def test_broken_card_file_passes_everything_and_a_bad_card_is_dropped(self) -> None:
        hook = self.tmp / "copy" / "guard.mjs"
        hook.parent.mkdir()
        shutil.copy(HOOK, hook)
        cards = hook.with_name("guard-cards.json")
        for text in (None, "{ not json", '{"cards": []}', "[null]"):
            with self.subTest(cards=text):
                if text is not None:
                    cards.write_text(text, encoding="utf-8")
                self.assertIsNone(self.sh("git reset --hard", hook=hook))
        cards.write_text(json.dumps([{**CARDS["G6"], "pattern": "("}, CARDS["G3"]]), encoding="utf-8")
        self.assertDenied(self.sh("git reset --hard && git push -f", hook=hook), "G3")

    def test_hooks_json(self) -> None:
        group, = json.loads((HOOKS / "hooks.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        self.assertEqual(group["matcher"], "Bash|PowerShell|Write|Edit|MultiEdit")
        self.assertEqual([(h["type"], h["command"]) for h in group["hooks"]],
                         [("command", 'node "${CLAUDE_PLUGIN_ROOT}/hooks/guard.mjs"')])


class SurveySuggestion(WorkspaceCase):
    def test_the_command_survey_suggests_is_not_blocked(self) -> None:
        node_gate()
        branch = "content/2026-03-09"
        self.git("switch", "-q", "-c", branch)
        self.write("contexts/notes/a.md", "---\nl0: a\n---\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "synthetic")
        self.git("push", "-q", "origin", branch)
        self.git("switch", "-q", "main")
        self.git("branch", "-q", "-D", branch)
        self.write(".exocortex/instance.toml", TOML_OK)
        survey = subprocess.run([sys.executable, "-m", "exocortex_engine.day", "survey", "--json",
                                 "--today", self.TODAY, "--now", "09:00"],
                                cwd=self.ws, env=self.env, capture_output=True, text=True, encoding="utf-8", check=True)
        command, = [f["suggest"]["command"] for f in json.loads(survey.stdout)["findings"]
                    if f["rule"] == "content-branch-remote-only"]
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(self.ws)})
        p = subprocess.run([NODE, str(HOOK)], input=payload, capture_output=True, text=True, encoding="utf-8",
                           env={**self.env, "CLAUDE_PROJECT_DIR": str(self.ws)})
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
