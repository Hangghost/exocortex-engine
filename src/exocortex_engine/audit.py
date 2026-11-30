"""Health-check findings for ``exocortex_engine.day survey``.

A rule is a function ``check(ctx) -> Iterable[Finding]`` registered under a kebab-case
name; in ``survey``, ``ctx`` is an :class:`AuditCtx`. ``run_all(ctx)`` runs every
registered rule in registration order; a rule that raises yields one ``severity: error``
finding named after it and the other rules still run. This module is the framework only
and registers no rules: the engine's own live in :mod:`exocortex_engine.audit_rules`
(registered into ``REGISTRY`` on import, one ``register`` call plus one unit test each),
and a workspace adds its own in the ``.exocortex/audit/`` package
(:func:`load_workspace`). An empty ``findings`` list is a valid result, and
``rule_count() == 0`` ("no rules registered") must read differently from "rules ran,
nothing found".

JSON form of a finding (``Finding.to_dict``)::

    {"rule": "kebab-case-name", "severity": "info|warn|error",
     "subject": {"kind": "path|branch|project|ref", "id": "..."},
     "message": "one line",
     "suggest": {"command": "copyable command", "mutates": true} | null}

A ``suggest`` with ``mutates: true`` is printed, never run automatically.
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional

SEVERITIES = ("info", "warn", "error")
SUBJECT_KINDS = ("path", "branch", "project", "ref")
_RULE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
#: Version of the interface a workspace's ``register(registry)`` relies on.
API_VERSION = 1
#: Workspace rule names start with this; engine rules never do.
WORKSPACE_PREFIX = "ws-"
#: Module name the workspace package is imported under.
WORKSPACE_PACKAGE = "exocortex_workspace_audit"
#: The file (relative to the workspace root) whose presence enables workspace rules.
WORKSPACE_ENTRY = ".exocortex/audit/__init__.py"


@dataclass(frozen=True)
class Subject:
    kind: str  # path | branch | project | ref
    id: str

    def __post_init__(self) -> None:
        if self.kind not in SUBJECT_KINDS:
            raise ValueError(f"subject kind must be one of {', '.join(SUBJECT_KINDS)}: {self.kind!r}")
        if not isinstance(self.id, str):  # anything else would break ``survey --json``
            raise ValueError(f"subject id must be a str: {self.id!r}")


@dataclass(frozen=True)
class Suggest:
    command: str
    mutates: bool  # required: the presentation layer must not guess

    def __post_init__(self) -> None:
        if not isinstance(self.mutates, bool):
            raise ValueError("suggest.mutates must be a bool")
        if not isinstance(self.command, str) or not self.command.strip():
            raise ValueError("suggest.command must be a non-empty str")


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str  # info | warn | error
    subject: Subject
    message: str
    suggest: Optional[Suggest] = None

    def __post_init__(self) -> None:
        if not _RULE_RE.match(self.rule):
            raise ValueError(f"rule name must be kebab-case: {self.rule!r}")
        if self.severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {', '.join(SEVERITIES)}: {self.severity!r}")
        if not isinstance(self.subject, Subject):
            raise ValueError("subject must be a Subject")
        if not isinstance(self.message, str) or "\n" in self.message or not self.message.strip():
            raise ValueError("message must be one non-empty line")
        if self.suggest is not None and not isinstance(self.suggest, Suggest):
            raise ValueError("suggest must be a Suggest or None")

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "subject": {"kind": self.subject.kind, "id": self.subject.id},
            "message": self.message,
            "suggest": (
                {"command": self.suggest.command, "mutates": self.suggest.mutates} if self.suggest else None
            ),
        }


Check = Callable[[Any], Iterable[Finding]]


class Registry:
    """Named rules in registration order."""

    api_version = API_VERSION

    def __init__(self) -> None:
        self._rules: dict[str, Check] = {}

    def register(self, rule_name: str, check: Check) -> None:
        if not _RULE_RE.match(rule_name):
            raise ValueError(f"rule name must be kebab-case: {rule_name!r}")
        if rule_name in self._rules:
            raise ValueError(f"rule already registered: {rule_name}")
        if not callable(check):
            raise ValueError(f"check for {rule_name} is not callable")
        self._rules[rule_name] = check

    def names(self) -> list[str]:
        return list(self._rules)

    def __len__(self) -> int:
        return len(self._rules)

    def run_all(self, ctx: Any) -> list[Finding]:
        findings: list[Finding] = []
        for name, check in self._rules.items():
            try:
                got = list(check(ctx) or ())
                bad = [f for f in got if not isinstance(f, Finding) or f.rule != name]
                if bad:
                    raise TypeError(f"returned {len(bad)} item(s) that are not Findings of rule {name}")
            except (Exception, SystemExit) as exc:  # isolate: one broken rule never stops the others
                findings.append(Finding(
                    rule=name, severity="error", subject=Subject("ref", _subject_ref(ctx)),
                    message=f"rule failed: {_describe(exc)}",
                ))
                continue
            findings.extend(got)
        return findings


def _describe(exc: BaseException) -> str:
    """``ExcType: first line of its text`` (the type alone when it has no text)."""
    first = (str(exc).strip().splitlines() or [""])[0]
    return f"{type(exc).__name__}{': ' + first if first else ''}"


def _subject_ref(ctx: Any) -> str:
    """The ref a crashed rule was measured against (the main branch), for its subject."""
    main = getattr(ctx, "main", None)
    if isinstance(main, str) and main:
        return main[len("refs/heads/"):] if main.startswith("refs/heads/") else main
    return "HEAD"


#: The engine's registry, which ``survey`` reads; :mod:`exocortex_engine.audit_rules` fills it.
REGISTRY = Registry()


def register(rule_name: str, check: Check) -> None:
    REGISTRY.register(rule_name, check)


def run_all(ctx: Any) -> list[Finding]:
    return REGISTRY.run_all(ctx)


def rule_count() -> int:
    return len(REGISTRY)


# ---- what survey does with the registries ---------------------------------------------


class AuditCtx:
    """What a rule receives: every attribute of the CLI context (``git``, ``main``,
    ``today``, ``now``, ``push``) plus ``survey``, a copy of what ``day survey`` computed
    before the findings (``main``, ``worktree``, ``content_branches``, ``projects``)."""

    def __init__(self, ctx: Any, survey: Mapping[str, Any]) -> None:
        self._ctx = ctx
        self.survey = copy.deepcopy(dict(survey))  # a rule cannot change what survey prints

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._ctx, name)


class _WorkspaceRegistry(Registry):
    def register(self, rule_name: str, check: Check) -> None:
        if not str(rule_name).startswith(WORKSPACE_PREFIX):
            raise ValueError(f"workspace rule names must start with '{WORKSPACE_PREFIX}': {rule_name!r}")
        super().register(rule_name, check)


@dataclass
class WorkspaceAudit:
    state: str  # absent | loaded | failed | disabled
    registry: Registry  # empty unless loaded
    error: Optional[str] = None  # set only when failed


def load_workspace(root: Path) -> WorkspaceAudit:
    """Import ``<root>/.exocortex/audit/`` and call its ``register(registry)``.

    The package is workspace code and runs with the engine's own rights. Its rules count
    only when ``register`` returns; any failure leaves none of them. ``sys.path`` is not
    touched. No bytecode is written from here on (``sys.dont_write_bytecode`` stays set,
    since rules may import submodules while they run): a ``__pycache__`` in the workspace
    would make the working tree dirty."""
    path = Path(root) / WORKSPACE_ENTRY
    if not path.is_file():
        return WorkspaceAudit("absent", Registry())
    sys.dont_write_bytecode = True
    for name in [m for m in sys.modules if m == WORKSPACE_PACKAGE or m.startswith(WORKSPACE_PACKAGE + ".")]:
        del sys.modules[name]  # an earlier load in this process, possibly of another workspace
    staged = _WorkspaceRegistry()
    engine_rules = dict(REGISTRY._rules)
    try:
        with contextlib.redirect_stdout(sys.stderr):  # stdout is survey's machine-readable output
            spec = importlib.util.spec_from_file_location(
                WORKSPACE_PACKAGE, path, submodule_search_locations=[str(path.parent)])
            module = importlib.util.module_from_spec(spec)
            sys.modules[WORKSPACE_PACKAGE] = module
            spec.loader.exec_module(module)
            entry = getattr(module, "register", None)
            if not callable(entry):
                raise TypeError("no register(registry) function")
            entry(staged)
        if REGISTRY._rules != engine_rules:
            raise ValueError("register rules on the registry passed to register(), not with audit.register()")
    except (Exception, SystemExit) as exc:
        return WorkspaceAudit("failed", Registry(), _describe(exc))
    finally:
        REGISTRY._rules = engine_rules
    return WorkspaceAudit("loaded", staged)


def _snapshot(ctx: Any, root: Path) -> tuple[bytes, bytes]:
    """Every ref, and the working tree's status (with the branch HEAD is on)."""
    refs = ctx.git.run_bytes("for-each-ref", cwd=root).stdout
    status = ctx.git.run_bytes("status", "--porcelain", "--branch", "--untracked-files=all", cwd=root).stdout
    return refs, status


def _entry_finding(rule: str, message: str) -> Finding:
    return Finding(rule=rule, severity="error", subject=Subject("path", WORKSPACE_ENTRY), message=message)


def survey_audit(
    ctx: Any, root: Path, survey: Mapping[str, Any], registry: Registry, workspace: bool = True
) -> tuple[list[Finding], dict[str, Any]]:
    """The rule findings of one ``survey`` and its ``audit`` key: the engine rules first,
    then the workspace's (``workspace=False`` skips them). When workspace code ran, refs
    and working-tree status are compared before and after it."""
    findings = registry.run_all(AuditCtx(ctx, survey))
    loaded = WorkspaceAudit("disabled" if not workspace else "absent", Registry())
    if workspace and (Path(root) / WORKSPACE_ENTRY).is_file():
        before = _snapshot(ctx, root)
        loaded = load_workspace(root)
        if loaded.state == "failed":
            findings.append(_entry_finding("workspace-audit-load", f"workspace audit not loaded: {loaded.error}"))
        with contextlib.redirect_stdout(sys.stderr):
            findings.extend(loaded.registry.run_all(AuditCtx(ctx, survey)))
        after = _snapshot(ctx, root)
        changed = [what for what, a, b in zip(("refs", "working tree status"), before, after) if a != b]
        if changed:
            findings.append(_entry_finding(
                "workspace-audit-mutated",
                f"{' and '.join(changed)} changed while the workspace audit ran; audit rules must not write"))
    return findings, {
        "rules": len(registry) + len(loaded.registry),
        "engine_rules": len(registry),
        "workspace_rules": len(loaded.registry),
        "workspace": {"state": loaded.state, "error": loaded.error},
    }
