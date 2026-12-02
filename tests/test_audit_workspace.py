"""Workspace audit rules (``.exocortex/audit/``): loading, isolation, and the read-only check."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest

from _workspace import WorkspaceCase

from exocortex_engine import audit, day
from exocortex_engine.gitref import Git
from exocortex_engine.project import Ctx

DAY = WorkspaceCase.TODAY
ENTRY = ".exocortex/audit/__init__.py"
ENGINE = 7
HEAD = "from exocortex_engine.audit import Finding, Subject, Suggest\n"


def package(body: str, register: str = "    registry.register('ws-note', _check)\n", check: str = "") -> str:
    """A workspace package with one rule ``ws-note`` whose check starts with ``check``."""
    return (HEAD + body + "\ndef _check(ctx):\n" + check
            + "    yield Finding('ws-note', 'info', Subject('path', 'x/y.md'), 'noted')\n\n"
            + "def register(registry):\n" + register)


class WorkspaceAuditCase(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        flag = sys.dont_write_bytecode  # the loader sets it; keep other tests unaffected
        self.addCleanup(setattr, sys, "dont_write_bytecode", flag)

    def survey(self) -> dict:
        ctx = Ctx(git=Git(self.ws), main="refs/heads/main", today=DAY, now="09:30", push=False)
        return day.survey_data(ctx)

    def day_cli(self, *args: str, cwd=None) -> subprocess.CompletedProcess:
        # without these the "no __pycache__" assertions would pass whatever the loader does
        env = {k: v for k, v in self.env.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
        return subprocess.run(
            [sys.executable, "-m", "exocortex_engine.day", "survey", *args, "--today", DAY, "--now", "09:30"],
            cwd=cwd or self.ws, env=env, capture_output=True, text=True, encoding="utf-8")

    def day_json(self, *args: str, **kw) -> dict:
        p = self.day_cli(*args, "--json", **kw)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def audit_files(self, init: str, **modules: str) -> None:
        self.write(ENTRY, init)
        for name, text in modules.items():
            self.write(f".exocortex/audit/{name}.py", text)

    def pycache(self) -> list:
        return list(self.ws.rglob("__pycache__"))

    @staticmethod
    def key(state: str, workspace_rules: int = 0, error: str | None = None) -> dict:
        return {"rules": ENGINE + workspace_rules, "engine_rules": ENGINE, "workspace_rules": workspace_rules,
                "workspace": {"state": state, "error": error}}


class LoadTests(WorkspaceAuditCase):
    def test_absent(self):
        self.write(".exocortex/audit/helpers.py", "raise RuntimeError('no __init__.py: never imported')\n")
        data = self.survey()
        self.assertEqual((data["audit"], data["findings"]), (self.key("absent"), []))
        self.assertIn("audit: 7 engine rule(s)\n", self.day_cli().stdout)

    def test_loaded_with_relative_imports_and_a_clean_tree(self):
        init = HEAD + (
            "from .helpers import NOTE\n\n"
            "def _first(ctx):\n"
            "    yield Finding('ws-first', 'warn', Subject('project', 'alpha'), NOTE,\n"
            "                  Suggest('git status', mutates=False))\n\n"
            "def _lazy(ctx):\n"
            "    from . import later\n"
            "    return later.nothing()\n\n"
            "def register(registry):\n"
            "    assert registry.api_version == 1\n"
            "    registry.register('ws-first', _first)\n"
            "    registry.register('ws-lazy', _lazy)\n"
        )
        self.audit_files(init, helpers="NOTE = 'from a helper'\n", later="def nothing():\n    return []\n")
        for committed in (False, True):
            if committed:
                self.git("add", "-A")
                self.git("commit", "-q", "-m", "add workspace audit")
                self.git("push", "-q", "origin", "main")
            before = self.git("status", "--porcelain", "--untracked-files=all")
            data = self.day_json()
            self.assertEqual(data["audit"], self.key("loaded", 2))
            self.assertEqual(data["findings"], [{
                "rule": "ws-first", "severity": "warn", "subject": {"kind": "project", "id": "alpha"},
                "message": "from a helper", "suggest": {"command": "git status", "mutates": False},
            }])
            self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), before)
            self.assertEqual(self.pycache(), [])
        self.assertIn("audit: 7 engine + 2 workspace rule(s)\n", self.day_cli().stdout)

    def test_found_at_the_workspace_root_from_a_subdirectory(self):
        self.audit_files(package(""))
        self.assertEqual(self.day_json(cwd=self.ws / "projects")["audit"], self.key("loaded", 1))

    def test_sys_path_is_untouched(self):
        self.audit_files(package(""), json="raise RuntimeError('must not shadow the stdlib')\n")
        before = list(sys.path)
        self.assertEqual(self.survey()["audit"]["workspace"]["state"], "loaded")
        self.assertEqual(sys.path, before)

    def test_a_later_load_does_not_reuse_submodules(self):
        init = package("from .helpers import NOTE\n", check="    assert NOTE == ctx.survey['main']['branch']\n")
        self.audit_files(init, helpers="NOTE = 'stale'\n")
        self.assertIn("rule failed", self.survey()["findings"][0]["message"])
        self.write(".exocortex/audit/helpers.py", "NOTE = 'main'\n")
        self.assertEqual(self.survey()["findings"][0]["message"], "noted")

    def test_disabled(self):
        self.audit_files("raise RuntimeError('must not run')\n")
        data = self.day_json("--no-workspace-audit")
        self.assertEqual((data["audit"], data["findings"]), (self.key("disabled"), []))
        self.assertIn("audit: 7 engine rule(s) (workspace rules not checked)\n", self.day_cli("--no-workspace-audit").stdout)


class FailedLoadTests(WorkspaceAuditCase):
    def assert_failed(self, init: str, error: str) -> None:
        """Nothing of the package counts; the engine rules still run and survey stays ok."""
        self.audit_files(init)
        self.git("switch", "-q", "project/alpha")  # gives one engine rule something to report
        names = audit.REGISTRY.names()
        data = self.survey()
        message = data["audit"]["workspace"]["error"]
        self.assertTrue(message.startswith(error), message)
        self.assertEqual(data["audit"], self.key("failed", error=message))
        self.assertEqual([f["rule"] for f in data["findings"]], ["worktree-off-main", "workspace-audit-load"])
        self.assertEqual(data["findings"][1], {
            "rule": "workspace-audit-load", "severity": "error", "subject": {"kind": "path", "id": ENTRY},
            "message": f"workspace audit not loaded: {message}", "suggest": None,
        })
        self.assertEqual(audit.REGISTRY.names(), names)

    def test_syntax_error(self):
        self.assert_failed("def register(registry:\n", "SyntaxError: ")

    def test_import_error(self):
        self.assert_failed("import no_such_module_for_this_test\n",
                           "ModuleNotFoundError: No module named 'no_such_module_for_this_test'")

    def test_no_register(self):
        self.assert_failed("X = 1\n", "TypeError: no register(registry) function")

    def test_register_raising_halfway_merges_nothing(self):
        register = "    registry.register('ws-note', _check)\n    raise RuntimeError('halfway\\nsecond line')\n"
        self.assert_failed(package("", register), "RuntimeError: halfway")

    def test_name_without_the_prefix(self):
        register = ("    registry.register('ws-note', _check)\n"
                    "    registry.register('my-rule', _check)\n")
        self.assert_failed(package("", register), "ValueError: workspace rule names must start with 'ws-'")

    def test_duplicate_name(self):
        register = "    registry.register('ws-note', _check)\n" * 2
        self.assert_failed(package("", register), "ValueError: rule already registered: ws-note")

    def test_exit_during_import(self):
        self.assert_failed("raise SystemExit(3)\n", "SystemExit: 3")

    def test_registering_around_the_given_registry(self):
        init = package("from exocortex_engine import audit\naudit.register('sneaky-rule', print)\n")
        self.assert_failed(init, "ValueError: register rules on the registry passed to register()")

    def test_cli_result_stays_ok(self):
        self.audit_files("raise RuntimeError\n")
        p = self.day_cli()
        self.assertEqual((p.returncode, p.stdout.splitlines()[0]), (0, "result: ok"), p.stdout + p.stderr)
        self.assertIn("audit: 7 engine rule(s) (workspace rules failed to load)\n", p.stdout)
        self.assertIn("workspace audit not loaded: RuntimeError\n", p.stdout)
        self.assertEqual(self.pycache(), [])


class RunTests(WorkspaceAuditCase):
    def test_a_raising_rule_is_isolated(self):
        init = HEAD + (
            "def _boom(ctx):\n    raise KeyError('gone')\n\n"
            "def _exit(ctx):\n    raise SystemExit(2)\n\n"
            "def _path_object(ctx):\n"
            "    from pathlib import Path\n"
            "    yield Finding('ws-path-object', 'info', Subject('path', Path('x')), 'not serializable')\n\n"
            "def _fine(ctx):\n    yield Finding('ws-fine', 'info', Subject('ref', 'main'), 'ran')\n\n"
            "def register(registry):\n"
            "    for name, check in (('ws-boom', _boom), ('ws-exit', _exit),\n"
            "                        ('ws-path-object', _path_object), ('ws-fine', _fine)):\n"
            "        registry.register(name, check)\n"
        )
        self.audit_files(init)
        data = self.day_json()
        self.assertEqual([(f["rule"], f["severity"]) for f in data["findings"]],
                         [("ws-boom", "error"), ("ws-exit", "error"), ("ws-path-object", "error"), ("ws-fine", "info")])
        self.assertEqual(data["findings"][0]["message"], "rule failed: KeyError: 'gone'")
        self.assertEqual(data["audit"], self.key("loaded", 4))

    def test_context_and_snapshot(self):
        check = (
            "    assert (ctx.main, ctx.today, ctx.now) == ('refs/heads/main', '2026-03-10', '09:30')\n"
            "    assert ctx.git.rev(ctx.main)\n"
            "    assert sorted(ctx.survey) == ['content_branches', 'main', 'projects', 'worktree']\n"
            "    assert [p['name'] for p in ctx.survey['projects']] == ['alpha']\n"
            "    ctx.survey['projects'].clear()\n"
            "    ctx.survey['main']['branch'] = 'changed'\n"
        )
        self.audit_files(package("", check=check))
        data = self.survey()
        self.assertEqual([f["message"] for f in data["findings"]], ["noted"])
        self.assertEqual(([p["name"] for p in data["projects"]], data["main"]["branch"]), (["alpha"], "main"))

    def test_printing_does_not_corrupt_the_output(self):
        init = package("print('at import')\n", check="    print('in a rule')\n")
        self.audit_files(init)
        p = self.day_cli("--json")
        self.assertEqual(json.loads(p.stdout)["result"], "ok", p.stdout)
        self.assertIn("at import", p.stderr)
        self.assertIn("in a rule", p.stderr)


class MutationTests(WorkspaceAuditCase):
    def mutated(self) -> list[dict]:
        return [f for f in self.survey()["findings"] if f["rule"] == "workspace-audit-mutated"]

    def assert_mutated(self, what: str) -> None:
        self.assertEqual(self.mutated(), [{
            "rule": "workspace-audit-mutated", "severity": "error", "subject": {"kind": "path", "id": ENTRY},
            "message": f"{what} changed while the workspace audit ran; audit rules must not write",
            "suggest": None,
        }])

    def test_read_only_rules(self):
        self.audit_files(package("", check="    ctx.git.run('log', '--oneline', ctx.main)\n"))
        self.write("already-dirty.md", "dirty before the audit\n")
        self.assertEqual(self.mutated(), [])

    def test_writing_a_ref(self):
        self.audit_files(package("", check="    ctx.git.run('branch', 'ws-made-this', ctx.main)\n"))
        self.assert_mutated("refs")

    def test_writing_a_file_during_import(self):
        body = ("from pathlib import Path\n"
                "(Path(__file__).parent / 'cache.txt').write_text('x', encoding='utf-8')\n")
        self.audit_files(package(body))  # inside an untracked directory
        self.assert_mutated("working tree status")

    def test_switching_the_checkout(self):
        self.audit_files(package("", check="    ctx.git.run('switch', '-q', 'project/alpha')\n"))
        self.assert_mutated("working tree status")

    def test_writes_of_a_package_that_failed_to_load(self):
        self.audit_files(f"open({str(self.ws / 'made-by-audit.md')!r}, 'w').close()\n"
                         "raise RuntimeError('after writing')\n")
        self.assert_mutated("working tree status")


if __name__ == "__main__":
    unittest.main()
