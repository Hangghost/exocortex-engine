"""Which branches are already contained in the target branch, measured with git.

It moves no ref and touches no working tree, so it deletes nothing: the skill runs each deletion
after the user confirms it. (`git merge-tree` may add unreferenced objects.) Standard library only.

    branch_state.py [<branch> ...] [--target <branch>] [--remote <name>] [--repo <path>]

JSON on stdout. Exit 2 with "error: ..." on stderr when an answer would be unreliable.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

LISTED_COMMITS = 20


class Refused(Exception):
    pass


def run(repo: str, *args: str) -> tuple[int, str]:
    """Exit code and stdout. stderr is dropped: it can repeat a remote URL with a token in it."""
    env = dict(os.environ, LC_ALL="C", GIT_OPTIONAL_LOCKS="0",
               GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    try:
        proc = subprocess.run(
            ["git", "-C", repo, *args], env=env, stdin=subprocess.DEVNULL, capture_output=True,
            encoding="utf-8", errors="replace", timeout=120,
        )
    except FileNotFoundError:
        raise Refused("git was not found on PATH") from None
    except subprocess.TimeoutExpired:
        return 124, ""
    return proc.returncode, proc.stdout


def output(repo: str, *args: str) -> str | None:
    code, text = run(repo, *args)
    return text.strip() if code == 0 else None


def commit_of(repo: str, ref: str) -> str | None:
    return output(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")


def pick_remote(repo: str, wanted: str | None) -> str:
    names = (output(repo, "remote") or "").split()
    if wanted:
        if wanted not in names:
            raise Refused(f"no remote named {wanted}")
        return wanted
    if "origin" in names:
        return "origin"
    if len(names) == 1:
        return names[0]
    raise Refused("several remotes and none is called origin; pass --remote" if names else "no remote is configured")


def remote_view(repo: str, remote: str) -> tuple[str | None, dict[str, str], str]:
    """(default branch, {branch: sha}, source): asks the remote, else uses the last fetch."""
    default, heads = None, {}
    code, text = run(repo, "ls-remote", "--symref", remote)
    if code == 0:
        source = "remote"
        for line in text.splitlines():
            value, _, name = line.partition("\t")
            if name == "HEAD" and value.startswith("ref: refs/heads/"):
                default = value[len("ref: refs/heads/"):]
            elif name.startswith("refs/heads/"):
                heads[name[len("refs/heads/"):]] = value
    else:
        source = "last-fetch"
        prefix = f"refs/remotes/{remote}/"
        refs = output(repo, "for-each-ref", "--format=%(refname) %(objectname)", prefix) or ""
        for line in refs.splitlines():
            name, sha = line.rsplit(" ", 1)
            if name != prefix + "HEAD":
                heads[name[len(prefix):]] = sha
    if default is None:
        head = output(repo, "symbolic-ref", "--quiet", f"refs/remotes/{remote}/HEAD")
        prefix = f"refs/remotes/{remote}/"
        default = head[len(prefix):] if head and head.startswith(prefix) else None
    return default, heads, source


def classify(repo: str, tip: str, target: str) -> str:
    """ancestor: every commit is in the target. same-content: merging would change nothing, as
    after a squash or rebase merge. not-merged: it would change something or conflict."""
    code, _ = run(repo, "merge-base", "--is-ancestor", tip, target)
    if code == 0:
        return "ancestor"
    if code != 1:
        return "unknown"
    code, text = run(repo, "merge-tree", "--write-tree", target, tip)
    if code == 1:
        return "not-merged"
    if code != 0 or not text:  # git older than 2.38, or unrelated histories
        return "unknown"
    same = text.splitlines()[0] == output(repo, "rev-parse", f"{target}^{{tree}}")
    return "same-content" if same else "not-merged"


def side(repo: str, sha: str, target: str) -> dict:
    """The state of one tip of a branch (the local one or the remote one)."""
    if not commit_of(repo, sha):
        return {"sha": sha, "state": "unknown", "commit_count": None, "commits": []}
    commits = (output(repo, "log", "--no-show-signature", "--format=%h %s", f"{target}..{sha}") or "").splitlines()
    return {
        "sha": sha,
        "state": classify(repo, sha, target),
        "commit_count": len(commits),
        "commits": commits[:LISTED_COMMITS],
    }


def worktrees(repo: str) -> dict[str, str]:
    """{branch: path} for every branch checked out in a worktree."""
    found, path = {}, ""
    for line in (output(repo, "worktree", "list", "--porcelain") or "").splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line.startswith("branch refs/heads/"):
            found[line[len("branch refs/heads/"):]] = path
    return found


def inspect(repo: str, branches: list[str], target: str | None, remote: str | None) -> dict:
    if run(repo, "rev-parse", "--git-dir")[0] != 0:
        raise Refused("not a git repository")
    remote = pick_remote(repo, remote)
    default, heads, source = remote_view(repo, remote)
    target = (target or "").removeprefix(f"{remote}/") or default
    if not target:
        raise Refused(f"the HEAD of {remote} does not say which branch is the default; pass --target")
    if target not in heads:
        raise Refused(f"{remote} has no branch {target}")
    target_sha = commit_of(repo, heads[target])
    if not target_sha:
        raise Refused(f"{target} on {remote} has commits that are not here; run git fetch {remote} first")

    refs = output(repo, "for-each-ref", "--format=%(refname)", "refs/heads/") or ""
    local = [name[len("refs/heads/"):] for name in refs.splitlines()]
    if not branches:
        branches = [name for name in local if name not in (target, default)]
    checked_out = worktrees(repo)
    head = output(repo, "symbolic-ref", "--quiet", "HEAD")
    changes = output(repo, "status", "--porcelain", "--untracked-files=no")

    result = []
    for name in branches:
        if name not in local:
            name = name.removeprefix(f"{remote}/")
        local_sha = commit_of(repo, f"refs/heads/{name}") if name in local else None
        remote_sha = heads.get(name)
        ahead = None
        if local_sha and remote_sha and commit_of(repo, remote_sha):
            ahead = int(output(repo, "rev-list", "--count", f"{local_sha}..{remote_sha}") or 0)
        result.append({
            "branch": name,
            "protected": "target" if name == target else "default" if name == default else None,
            "worktree": checked_out.get(name),
            "local": side(repo, local_sha, target_sha) if local_sha else None,
            "remote": side(repo, remote_sha, target_sha) if remote_sha else None,
            "remote_only_commits": ahead,
        })
    return {
        "remote_name": remote,
        "source": source,
        "default_branch": default,
        "target": target,
        "target_sha": target_sha,
        "current_branch": head.removeprefix("refs/heads/") if head else None,
        "uncommitted_changes": bool(changes),
        "branches": result,
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Read-only merge state of branches.")
    parser.add_argument("branches", nargs="*", help="default: every local branch but the target")
    parser.add_argument("--target", help="default: the branch the remote HEAD points to")
    parser.add_argument("--remote", help="default: origin, or the only remote")
    parser.add_argument("--repo", default=".", help="default: the current directory")
    args = parser.parse_args(argv)
    try:
        result = inspect(args.repo, args.branches, args.target, args.remote)
    except Refused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
