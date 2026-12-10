"""The engine's own audit rules; importing this module registers them in ``audit.REGISTRY``.

Each rule reads only what the engine contract defines. Apart from ``worktree-off-main``
they read refs, never the working tree, so the result does not depend on the branch the
checkout is on. Relations to the remote are as of the last fetch; without a remote the
rules about it report nothing. The main branch is ``survey``'s own ``main`` key and no
rule here reports it as unpushed or diverged.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any, Iterator, Optional

from . import audit, index_md, project_md, todo_md
from .audit import Finding, Subject, Suggest
from .gitref import short_ref
from .project import INACTIVE, NAME_RE, project_ref
from .todo import resolve_base

#: thresholds (fixed in this release)
TRIAGE_DAYS = 7
PROJECT_MD_LINES = 250


def _refs(ctx: Any, *prefixes: str) -> dict[str, str]:
    """``{full ref name: sha}`` under ``prefixes``."""
    out = ctx.git.run("for-each-ref", "--format=%(refname) %(objectname)", *prefixes)
    return dict(line.split(" ", 1) for line in out.splitlines() if line)


def _project_branches(ctx: Any, prefix: str) -> set[str]:
    """Names of the ``project/<name>`` refs under ``prefix`` that are valid project names."""
    return {name for name in (r[len(prefix):] for r in _refs(ctx, prefix)) if NAME_RE.match(name)}


def _tip_has_row(ctx: Any, tip: str, name: str) -> bool:
    """Whether the INDEX at ``tip`` has a row for ``name``, read the way ``land project`` reads it."""
    text = ctx.git.read_text(tip, index_md.INDEX_PATH)
    try:
        return text is not None and index_md.get_row_line(text, name) is not None
    except index_md.IndexError_:
        return False


def _local_cause(ctx: Any, name: str) -> tuple[str, Suggest]:
    """Why the local ``project/<name>`` lacks a row on main, and a suggestion that works for that cause:
    land adds the row only from the branch tip and does nothing once the tip is in main."""
    main, branch = short_ref(ctx.main), f"project/{name}"
    tip, main_tip = ctx.git.rev(project_ref(name)), ctx.git.rev(ctx.main)
    if not _tip_has_row(ctx, tip, name):
        return ("the branch has no row either, so it was not made by /exo:project new; "
                "delete it locally and on the remote if unwanted, or set it up as a project yourself",
                Suggest(f"git log --oneline {main}..{branch}", mutates=False))
    if main_tip and ctx.git.is_ancestor(tip, main_tip):
        return (f"it was landed and the row was later removed from {main}; "
                "restore the row to keep the project, or delete the branch",
                Suggest(f"git log --oneline -5 {main} -- {index_md.INDEX_PATH}", mutates=False))
    return "", Suggest(f'/exo:project land project {name} "<milestone>"', mutates=True)


def project_branch_without_index_row(ctx: Any) -> Iterator[Finding]:
    rule, remote = "project-branch-without-index-row", ctx.git.remote
    local = _project_branches(ctx, "refs/heads/project/")
    tracked = _project_branches(ctx, f"refs/remotes/{remote}/project/") if ctx.git.has_remote() else set()
    text = ctx.git.read_text(ctx.main, index_md.INDEX_PATH)
    rows = {row.get("name") for row in index_md.rows(text)} if text is not None else set()
    for name in sorted((local | tracked) - rows):
        if name in local:
            where, (cause, suggest) = "local branch", _local_cause(ctx, name)
        else:
            where, cause = f"on {remote} only", ""
            suggest = Suggest(f"git branch project/{name} {remote}/project/{name}", mutates=True)
        message = f"project/{name} ({where}) has no row in {index_md.INDEX_PATH} on {short_ref(ctx.main)}"
        yield Finding(
            rule=rule, severity="warn", subject=Subject("project", name),
            message=f"{message}; {cause}" if cause else message, suggest=suggest,
        )


def _local_vs_remote(ctx: Any) -> Iterator[tuple[str, Optional[int], int]]:
    """``(branch, ahead, behind)`` of every local ``project/*`` and ``content/*`` that differs
    from the same-named remote-tracking ref; ``ahead`` is None when the remote lacks it."""
    if not ctx.git.has_remote():
        return
    prefix = f"refs/remotes/{ctx.git.remote}/"
    local = _refs(ctx, "refs/heads/project/", "refs/heads/content/")
    tracked = _refs(ctx, f"{prefix}project/", f"{prefix}content/")
    for ref, tip in sorted(local.items()):
        if ref == ctx.main:
            continue
        branch = short_ref(ref)
        other = tracked.get(prefix + branch)
        if other is None:
            yield branch, None, 0
        elif other != tip:
            ahead, behind = ctx.git.run("rev-list", "--left-right", "--count", f"{tip}...{other}").split()
            yield branch, int(ahead), int(behind)


def branch_unpushed(ctx: Any) -> Iterator[Finding]:
    remote = ctx.git.remote
    for branch, ahead, behind in _local_vs_remote(ctx):
        if ahead is None:
            message = f"{branch} is not on {remote}"
        elif ahead and not behind:
            message = f"{branch} is {ahead} commit(s) ahead of {remote}/{branch}"
        else:
            continue
        yield Finding(
            rule="branch-unpushed", severity="warn", subject=Subject("branch", branch), message=message,
            suggest=Suggest(f"git push {remote} {branch}:{branch}", mutates=True),
        )


def branch_diverged(ctx: Any) -> Iterator[Finding]:
    remote = ctx.git.remote
    for branch, ahead, behind in _local_vs_remote(ctx):
        if ahead and behind:
            yield Finding(
                rule="branch-diverged", severity="error", subject=Subject("branch", branch),
                message=f"{branch} and {remote}/{branch} have diverged (ahead {ahead}, behind {behind})",
                suggest=Suggest(f"git log --oneline --left-right {branch}...{remote}/{branch}", mutates=False),
            )


def project_branch_remote_only(ctx: Any) -> Iterator[Finding]:
    if not ctx.git.has_remote():
        return
    remote = ctx.git.remote
    tracked = _project_branches(ctx, f"refs/remotes/{remote}/project/")
    # survey's open projects without a local branch are all INDEX rows
    for p in ctx.survey["projects"]:
        name = p["name"]
        if p["progress"]["branch"] is None and name in tracked:
            yield Finding(
                rule="project-branch-remote-only", severity="warn", subject=Subject("branch", f"project/{name}"),
                message=f"project/{name} exists on {remote} only; {name} is open and has no local branch",
                suggest=Suggest(f"git branch project/{name} {remote}/project/{name}", mutates=True),
            )


def _age(today: str, added: Optional[str]) -> Optional[int]:
    try:
        return (date.fromisoformat(today) - date.fromisoformat(added or "")).days
    except ValueError:
        return None


def todo_triage_stale(ctx: Any) -> Iterator[Finding]:
    # the same base and filter as ``todo list --status needs-triage``
    todos = todo_md.read(ctx.git, resolve_base(ctx).commit).todos(status=todo_md.DEFAULT_STATUS)
    aged = [(t, _age(ctx.today, t["added"])) for t in todos]
    hits = [(t, days) for t, days in aged if days is None or days > TRIAGE_DAYS]
    if not hits:
        return
    undated = sum(1 for _, days in hits if days is None)
    projects = Counter(t["project"] or "(no project)" for t, _ in hits)
    per_project = ", ".join(f"{name} {n}" for name, n in sorted(projects.items()))
    first = ", ".join(t["ticket"] or "?" for t, _ in hits[:3])
    yield Finding(
        rule="todo-triage-stale", severity="warn", subject=Subject("path", todo_md.PATH),
        message=f"{len(hits)} needs-triage todo(s) added more than {TRIAGE_DAYS} days ago or without a "
                f"readable added date ({undated} without one); by project: {per_project}; first: {first}",
        suggest=Suggest("/exo:todo triage", mutates=True),
    )


def oversized_project_md(ctx: Any) -> Iterator[Finding]:
    for p in ctx.survey["projects"]:
        name = p["name"]
        path = project_md.project_path(name)
        local = project_ref(name)
        for ref in (local, f"refs/remotes/{ctx.git.remote}/{short_ref(local)}", ctx.main):
            data = ctx.git.read_bytes(ref, path)
            if data is None:
                continue
            lines = len(data.splitlines())
            if lines > PROJECT_MD_LINES:
                yield Finding(
                    rule="oversized-project-md", severity="info", subject=Subject("path", path),
                    message=f"{path} has {lines} lines (more than {PROJECT_MD_LINES})",
                    suggest=Suggest(f"/exo:project update {name}", mutates=True),
                )
            break  # the first ref that has the file is the one that counts


def worktree_off_main(ctx: Any) -> Iterator[Finding]:
    branch, main = ctx.survey["worktree"]["branch"], short_ref(ctx.main)
    if branch == main:
        return
    yield Finding(
        rule="worktree-off-main", severity="warn",
        subject=Subject("branch", branch) if branch else Subject("ref", "HEAD"),
        message=f"the working tree is on {branch or 'a detached HEAD'}, not {main}",
        suggest=Suggest(f"git switch {main}", mutates=True),
    )


#: in registration order
RULES = (
    ("project-branch-without-index-row", project_branch_without_index_row),
    ("branch-unpushed", branch_unpushed),
    ("branch-diverged", branch_diverged),
    ("project-branch-remote-only", project_branch_remote_only),
    ("todo-triage-stale", todo_triage_stale),
    ("oversized-project-md", oversized_project_md),
    ("worktree-off-main", worktree_off_main),
)

for _name, _check in RULES:
    audit.register(_name, _check)
