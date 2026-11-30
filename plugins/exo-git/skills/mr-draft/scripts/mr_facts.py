"""Facts for a merge request or pull request draft, measured from the git repository.

It runs git only: no push, no fetch, no platform API. The one network call is `git ls-remote`,
which reads the remote's branches. Nothing in the repository changes. It creates an empty
directory under the system temporary directory for the draft files. Standard library only.

    mr_facts.py [<branch> ...] [--base <branch>] [--remote <name>] [--repo <path>]
                [--platform github|gitlab] [--web-url <repository web address>]

JSON on stdout. Exit 2 with "error: ..." on stderr when the numbers would be unreliable.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, urlsplit

PLATFORMS = ("github", "gitlab")
NETLOC = re.compile(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(?::[0-9]+)?")
TEMPLATE = re.compile(
    r"(?:\.github/|docs/)?pull_request_template(?:\.md|\.txt|/[^/]+\.md)?"
    r"|\.gitlab/merge_request_templates/[^/]+\.md",
    re.IGNORECASE,
)
SHORTSTAT = {"files": r"(\d+) files? changed", "insertions": r"(\d+) insertion", "deletions": r"(\d+) deletion"}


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


def pick_remote(repo: str, wanted: str | None) -> str | None:
    names = (output(repo, "remote") or "").split()
    if wanted:
        if wanted not in names:
            raise Refused(f"no remote named {wanted}")
        return wanted
    if "origin" in names:
        return "origin"
    if len(names) > 1:
        raise Refused("several remotes and none is called origin; pass --remote")
    return names[0] if names else None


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


def web_address(url: str) -> tuple[str | None, str | None]:
    """(web URL without credentials, host) of a remote address; (None, None) when it is neither
    a web nor an SSH address, or when it cannot be told where the credentials end."""
    url = url.strip()
    if "://" in url:
        try:
            parts = urlsplit(url)
        except ValueError:
            return None, None
        scheme, netloc = parts.scheme.lower(), parts.netloc.rpartition("@")[2]
        path, rest = parts.path, parts.query + parts.fragment
        if scheme in ("ssh", "git+ssh", "ssh+git"):
            scheme, netloc = "https", re.sub(r":[0-9]+$", "", netloc)  # the SSH port is not the web port
        elif scheme not in ("http", "https"):
            return None, None
    else:  # scp-like: [user@]host:path
        head = url.split("/", 1)[0]
        netloc, colon, path = url[head.rfind("@") + 1:].partition(":")
        if not colon or len(netloc) < 2:  # a local path, including a Windows drive letter
            return None, None
        scheme, rest = "https", ""
    match = NETLOC.fullmatch(netloc)
    path = path.strip("/").removesuffix(".git")
    if not match or not path or "@" in path + rest:
        return None, None
    return f"{scheme}://{netloc}/{quote(path, safe='/~%')}", match[1]


def platform_of(host: str) -> str | None:
    for label in host.lower().split("."):
        for name in PLATFORMS:
            if label == name or label.startswith(f"{name}-"):
                return name
    return None


def create_url(web: str | None, platform: str | None, target: str, branch: str) -> str | None:
    """The browser address of the "new merge request" form. Opening it creates nothing."""
    if not web or not platform:
        return None
    if platform == "github":
        return f"{web}/compare/{quote(target)}...{quote(branch)}?expand=1"
    return (f"{web}/-/merge_requests/new?merge_request%5Bsource_branch%5D={quote(branch, safe='')}"
            f"&merge_request%5Btarget_branch%5D={quote(target, safe='')}")


def branch_facts(repo: str, remote: str | None, heads: dict[str, str], source: str,
                 name: str, base: str | None, default: str | None) -> dict:
    if not commit_of(repo, f"refs/heads/{name}"):
        name = name.removeprefix(f"{remote}/")
    local = commit_of(repo, f"refs/heads/{name}")
    pushed_sha = heads.get(name)
    tip = local or (commit_of(repo, pushed_sha) if pushed_sha else None)
    if not tip:
        raise Refused(f"no branch {name} here" + (f"; run git fetch {remote} first" if pushed_sha else ""))

    target = (base or "").removeprefix(f"{remote}/") or default
    if not target:
        raise Refused("the remote HEAD does not say which branch is the default; pass --base")
    if target == name:
        raise Refused(f"{name} is the target branch itself; there is nothing to merge")
    if target in heads:
        base_sha, base_source = commit_of(repo, heads[target]), source
        if not base_sha:
            raise Refused(f"{target} on {remote} has commits that are not here; run git fetch {remote} first")
    else:
        base_sha, base_source = commit_of(repo, f"refs/heads/{target}"), "local-only"
        if not base_sha:
            raise Refused(f"no branch {target} on the remote or here; pass --base, or fetch first")

    log = run(repo, "log", "--no-show-signature", "--encoding=UTF-8", "--reverse", "-z",
              "--format=%H%x1f%s%x1f%b", f"{base_sha}..{tip}")[1]
    commits = []
    for record in filter(None, log.split("\0")):
        sha, subject, body = record.split("\x1f", 2)
        commits.append({"sha": sha, "subject": subject, "body": body.strip()})
    code, stat = run(repo, "diff", "--no-ext-diff", "--shortstat", "-M", f"{base_sha}...{tip}")
    if code != 0:
        raise Refused(f"{name} and {target} have no common history")
    counts = {key: re.search(pattern, stat) for key, pattern in SHORTSTAT.items()}

    unpushed = remote_only = None
    if pushed_sha and commit_of(repo, pushed_sha):
        unpushed = int(output(repo, "rev-list", "--count", f"{pushed_sha}..{tip}") or 0)
        remote_only = int(output(repo, "rev-list", "--count", f"{tip}..{pushed_sha}") or 0)
    return {
        "branch": name,
        "branch_source": "local" if local else "remote",
        "head_sha": tip,
        "target": target,
        "base_sha": base_sha,
        "base_source": base_source,
        "commits": commits,
        "diffstat": {key: int(found[1]) if found else 0 for key, found in counts.items()},
        "pushed": bool(pushed_sha),
        "unpushed_commits": unpushed,
        "remote_only_commits": remote_only,
    }


def collect(repo: str, branches: list[str], base: str | None = None, remote: str | None = None,
            platform: str | None = None, web_url: str | None = None) -> dict:
    if run(repo, "rev-parse", "--git-dir")[0] != 0:
        raise Refused("not a git repository")
    remote = pick_remote(repo, remote)
    default, heads, source = remote_view(repo, remote) if remote else (None, {}, "no-remote")
    if not branches:
        head = output(repo, "symbolic-ref", "--quiet", "HEAD")
        if not head:
            raise Refused("HEAD is detached; name the branch")
        branches = [head.removeprefix("refs/heads/")]
    facts = [branch_facts(repo, remote, heads, source, name, base, default) for name in branches]

    reason = None
    if web_url:
        web, host = web_address(web_url) if "://" in web_url else (None, None)
        if not web:
            raise Refused("--web-url is not an http(s) repository address")
    else:
        url = output(repo, "remote", "get-url", remote) if remote else None
        web, host = web_address(url) if url else (None, None)
        if not web:
            reason = "the remote address gives no web address; pass --web-url" if url else "no remote is configured"
    platform = platform or (platform_of(host) if host else None)
    if web and not platform:
        reason = f"cannot tell the platform from the host {host}; pass --platform github or gitlab"

    # Platforms read templates from the default branch, so that version is the one listed.
    template_ref = commit_of(repo, heads[default]) if default in heads else None
    template_ref = template_ref or facts[0]["base_sha"]
    listing = run(repo, "ls-tree", "-r", "--name-only", "-z", "--full-tree", template_ref)[1]

    drafts = Path(tempfile.mkdtemp(prefix="mr-draft-"))
    for number, item in enumerate(facts, 1):
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", item["branch"])[:80]
        item["create_url"] = create_url(web, platform, item["target"], item["branch"])
        item["draft_file"] = str(drafts / f"{number:02d}-{slug}.md")
    return {
        "remote_name": remote,
        "remote_source": source,
        "default_branch": default,
        "repo_web_url": web,
        "platform": platform,
        "platform_reason": reason,
        "template_ref": template_ref,
        "templates": [path for path in listing.split("\0") if TEMPLATE.fullmatch(path)],
        "branches": facts,
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Facts for a merge request or pull request draft.")
    parser.add_argument("branches", nargs="*", help="default: the current branch")
    parser.add_argument("--base", help="target branch; default: the branch the remote HEAD points to")
    parser.add_argument("--remote", help="default: origin, or the only remote")
    parser.add_argument("--repo", default=".", help="default: the current directory")
    parser.add_argument("--platform", choices=PLATFORMS, help="for hosts whose name does not tell")
    parser.add_argument("--web-url", help="repository web address, when the remote address does not give it")
    args = parser.parse_args(argv)
    try:
        result = collect(args.repo, args.branches, args.base, args.remote, args.platform, args.web_url)
    except Refused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
