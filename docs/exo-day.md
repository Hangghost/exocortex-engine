# `exocortex_engine.day`: start and end of the day

The deterministic half of `/exo:onboard` (morning digest) and `/exo:eod` (end of day) for a
single-user, single-machine workspace. Same package as [`/exo:project`](exo-project.md) and
[`/exo:content`](exo-content.md); stdlib only, Python 3.10+, macOS, Linux and native Windows.

- `survey` is the one read-only snapshot both commands read, so they never compute state
  twice and drift apart.
- `sync` and `push` are the only new writes. Everything else the end of the day writes goes
  through the existing primitives (`project update apply`, `content commit`, `project land`).
- The CLI never asks and never decides for the user. Whether someone is present, and the
  unattended authorisation `--allow commit,land,push`, are handled by the command prose: it
  stops **before its first write** when a needed `--allow` is missing. With or without
  `--allow`, nothing writes a work_log or picks a milestone on the user's behalf.

## CLI

```
<python> -m exocortex_engine.day version
<python> -m exocortex_engine.day survey [--fetch] [--no-workspace-audit]
<python> -m exocortex_engine.day sync
<python> -m exocortex_engine.day push
```

`<python>` is the `[executor]` interpreter from `.exocortex/instance.toml`. Common options
(`--repo --main --remote --no-push --json --today --now`), the first output line
(`result: …`) and the exit codes (0 success, 1 refused, 2 usage error) are those of
`exocortex_engine.project`. `sync` adds `result: skipped` (exit 0): a gate did not hold and
nothing was written.

| Sub-command | Writes |
|---|---|
| `survey` | nothing; `--fetch` moves remote-tracking refs only (`git fetch --prune --no-tags`) |
| `sync` | moves the local `main` (fast-forward in the working tree) |
| `push` | remote refs; never forced |

## `survey`

Always computed from the live refs; nothing is cached. A failed `--fetch` does not stop it:
`fetch.ok` is `false`, `fetch.error` holds git's last stderr line, a `warning:` line is
printed, and the rest describes the last snapshot. `result: rejected` (exit 1) only when the
main branch does not exist or `projects/INDEX.md` cannot be parsed; `/exo:eod` stops then.

JSON keys (`--json`; also `result`, `command`, `messages`):

| Key | Content |
|---|---|
| `today` | the date used (`--today` or the local date) |
| `fetch` | `{requested, ok, error}`; `ok` is `null` without `--fetch` |
| `main` | `{branch, local, remote, ahead, behind, diverged, state}` against `<remote>/<main>`; `state` is `in-sync`, `ahead`, `behind`, `diverged`, `no-remote` (no remote-tracking ref) |
| `worktree` | `{branch, clean, to_commit, deletes[], waiting, not_handled[], refused[], plan}`: the dirty paths classified as `content status` does; `plan` is the same object `content status --json` prints (`targets`, `waiting`, `other`, `unlanded`). `clean` counts every dirty path, untracked and unhandled ones too |
| `content_branches[]` | oldest first, local ∪ remote `content/<YYYY-MM-DD>` (other names ignored): `{date, branch, location: local\|remote\|both, tips_match, commits, landed, past}`. `commits` is the number of commits main lacks; `landed` is true when landing would bring nothing main lacks (generated indexes ignored); `past` is `date < today`; `tips_match` is set only for `both` |
| `projects[]` | open projects: `projects/INDEX.md` rows on main that are not `completed`/`archived`, plus local `project/*` branches without a row; sorted by name |
| `projects[].progress` | `{branch, last_project_md_commit, commits_since_project_md, update_day, commits_since_update, uncommitted, uncommitted_since_update, today_worklog, today_worklog_on[], has_progress}` (below) |
| `projects[].milestone` | `{ahead, last_landed, last_landed_commit, days_since_landed, substantive, substantive_paths[], recommend, triggers[], reasons[]}` (below) |
| `findings[]` | health-check findings (below) |
| `audit` | `{rules, engine_rules, workspace_rules, workspace: {state, error}}` (see [Findings](#findings)) |

### Progress

An update covers what the project held when it ran: the tip of `project/<name>` and the
files under `projects/<name>/` still uncommitted in the checkout (`/exo:eod` updates
`PROJECT.md` first and commits the project's files after). `update apply` records both in
its commit, the tip as its parent and the files as `Exo-Pending:` trailers
([exo-project.md](exo-project.md)). No date is compared.

- `commits_since_project_md`: commits on `project/<name>` since `PROJECT.md` last changed
  there (since it left main when it never did).
- `update_day`: the committer date (`YYYY-MM-DD`) of the latest `update apply` commit
  (subject exactly `project(<name>): update <date>`) on the branch; `null` without one.
  Information only.
- `commits_since_update`: the commits after that update commit that bring material it had not
  seen. A commit counts when it leaves a path under `projects/<name>/`, other than the
  progress snapshots `PROJECT.md` and `ROADMAP.yaml`, with content (or a deletion) the
  update had not recorded. So:
  - committing the files the update saw is not progress, whenever it happens (the closing
    commit of an eod run, also after midnight);
  - work after the update is progress, on the same day too, including a further change to a
    recorded file;
  - commits of snapshots only (a roadmap revision, a hand edit of `PROJECT.md`) are not
    progress; notes under `context/` are.

  Without an update commit (`new`, then hand edits) it equals `commits_since_project_md`:
  every commit counts.
- `uncommitted`: working-tree paths that would go to `project/<name>`.
- `uncommitted_since_update`: those of them the update had not seen, by the rule of
  `commits_since_update`: a path that is not a snapshot, whose working-tree content (or
  deletion) is not what the update recorded. A file the update saw and nobody changed since
  does not count; a further edit, a new file, or a recorded deletion brought back does.
  Without an update commit it equals `uncommitted`.
- `today_worklog_on`: where today's work_log exists (`content/<today>`, `main`). Information
  only: `/exo:eod` notes "updated today" in its report, it does not filter on it.
- `has_progress`: `commits_since_update > 0 or uncommitted_since_update > 0`. This is all
  `/exo:eod` reads to decide whether to ask about a project: a second run the same day does
  not ask again, as everything the first run's update saw is covered, while work done after
  it is asked about that evening. The text output's `progress N commit(s)` prints
  `commits_since_update`, and `N uncommitted` adds `(M since the update)` when the two
  counts differ, so it agrees with `has_progress`; `--json` carries every count.

Limits: an update commit of engine 0.5.0 or older records no files, so every later commit
with material counts, its closing commit included (once, until the next update). Only the
checkout `update apply` ran in is recorded: files uncommitted in another worktree count when
they are committed.

### Milestone recommendation

For a project whose branch is ahead of main (`ahead` = commits on `project/<name>` that main
lacks), `recommend` is true when **any** of these holds; each one that holds is listed in
`triggers` with its actual value, and as a sentence in `reasons`:

| `rule` | Condition |
|---|---|
| `ahead` | `ahead >= 5` |
| `substantive` | the branch changed a path under `projects/<name>/` since it left main, other than `projects/<name>/context/**` (notes) and the progress snapshots `PROJECT.md` and `ROADMAP.yaml` (every update and revision rewrites them) |
| `never-landed` | main has no `Merge project/<name>: <milestone>` commit (the `new` merge does not count) |
| `days-since-landed` | at least 7 days since the latest such merge (its committer date) |

The thresholds are fixed in this release. `recommend` is only a suggestion: the command asks
one multi-select question and runs `land project` for what the user picks, with the name the
user gives.

### Findings

Each finding:

```json
{"rule": "kebab-case-name", "severity": "info|warn|error",
 "subject": {"kind": "path|branch|project|ref", "id": "..."},
 "message": "one line",
 "suggest": {"command": "copyable command", "mutates": true}}
```

`suggest` is `null` when there is nothing to suggest; when present, `mutates` is always set.
A suggestion with `mutates: true` is printed, **never run automatically**. The presentation
does not repeat a finding whose `subject` is already shown in another section.

Three sources, in this order:

1. **Built in to `survey`** (not counted in `audit.rules`):
   `content-branch-remote-only` (`warn`): a `content/<date>` exists on the remote only; the
   suggestion is `git branch content/<date> <remote>/content/<date>`. `land content` does not
   fetch it by itself.
2. **Engine rules** (module `exocortex_engine.audit_rules`, below).
3. **Workspace rules** (`.exocortex/audit/`, see the audit interface).

`audit` in the JSON output counts the registered rules (2 and 3):

```json
{"rules": 8, "engine_rules": 7, "workspace_rules": 1,
 "workspace": {"state": "loaded", "error": null}}
```

`rules` is the total; the engine rules are always registered, so it is never 0. The text
output prints the counts apart: `audit: 7 engine + 1 workspace rule(s)` when the workspace
rules loaded, otherwise `audit: 7 engine rule(s)`, followed by `(workspace rules failed to
load)` or `(workspace rules not checked)` for `failed` and `disabled`. `workspace.state`
is `absent` (no `.exocortex/audit/__init__.py`), `loaded`, `failed` (`error` holds
`<ExcType>: <first line>`) or `disabled` (`--no-workspace-audit`).

#### Engine rules

Relations to the remote are those of the last fetch, and without a remote the rules about it
report nothing. No rule reports the main branch as unpushed or diverged (that is `main`).
Every rule but `worktree-off-main` reads refs only, so the checked-out branch does not change
its result. "Open" means the projects `survey` lists (`projects[]`).

| `rule` | Condition | `severity` | `subject` | `suggest.command` (`mutates`) |
|---|---|---|---|---|
| `project-branch-without-index-row` | `project/<name>` (local or on the remote) exists and `projects/INDEX.md` on main has no row for it, whatever the status. Names that are not kebab-case are ignored | `warn` | `project:<name>` | by cause, read from the local branch tip. Its INDEX has the row and the tip is not in main yet: `/exo:project land project <name> "<milestone>"` (`true`; the placeholder is yours to fill in). It has the row but the tip is already in main (the row was removed from main later; restore it or delete the branch): `git log --oneline -5 <main> -- projects/INDEX.md` (`false`). It has no row (not made by `/exo:project new`; delete it locally and on the remote, or set it up as a project yourself): `git log --oneline <main>..project/<name>` (`false`). Remote only: `git branch project/<name> <remote>/project/<name>` (`true`; the next audit then gives one of the three above). `land` would not add the row in the two read-only cases |
| `branch-unpushed` | a local `project/*` or `content/*` is only ahead of the same-named remote-tracking ref, or the remote does not have it | `warn` | `branch:<branch>` | `git push <remote> <branch>:<branch>` (`true`) |
| `branch-diverged` | such a branch and the remote have both moved | `error` | `branch:<branch>` | `git log --oneline --left-right <branch>...<remote>/<branch>` (`false`; how to merge is your call) |
| `project-branch-remote-only` | an open project with an INDEX row has `project/<name>` on the remote only | `warn` | `branch:project/<name>` | `git branch project/<name> <remote>/project/<name>` (`true`) |
| `todo-triage-stale` | Active `needs-triage` todos added more than 7 days ago, or without a readable `added` date (counted separately). Read from where `todo list` reads. One finding for all of them: total, count per project, first 3 tickets | `warn` | `path:inbox/todos.md` | `/exo:todo triage` (`true`: it asks before writing) |
| `oversized-project-md` | an open project's `PROJECT.md` is longer than 250 lines, taken from the first of `project/<name>`, `<remote>/project/<name>` and main that has the file | `info` | `path:projects/<name>/PROJECT.md` | `/exo:project update <name>` (`true`) |
| `worktree-off-main` | the working tree is not on the main branch (`worktree.branch`) | `warn` | `branch:<current branch>`; detached: `ref:HEAD` | `git switch <main>` (`true`) |

The thresholds are fixed in this release. A new engine rule is one function in `RULES` plus
its unit tests; `survey` and the command prose do not change.

## `sync`

Fast-forwards the local main branch to `<remote>/<main>` as of the last fetch (run
`survey --fetch` first). `noop` when main is in sync with or ahead of it. Otherwise all three
gates must hold, and every one that does not is listed in `skip`:

1. the working tree is clean (no staged, unstaged or untracked path);
2. it is on the main branch;
3. main fast-forwards (not diverged).

Missing remote-tracking ref: `skipped`. The move is the same `git merge --ff-only` that the
other commands use for a checked-out main.

## `push`

Looks at the local `main`, `project/*` and `content/*` against their remote-tracking refs:

| `state` | Action |
|---|---|
| `ahead`, `new` (not on the remote) | pushed with `git push <remote> <ref>:<ref>` (no `+`, never forced) |
| `in-sync` | nothing |
| `behind` | listed in `behind`; nothing to push |
| `diverged` | listed in `diverged`, not pushed; for the user to resolve |

JSON: `branches[]` (`{branch, state, local, remote, push}`), `pushed[]`, `failed[]`,
`diverged[]`, `behind[]`. `noop` when nothing is ahead. A push the remote refuses (the
remote moved since the last fetch) fails without force: `result: rejected`, exit 1, the
branch in `failed`. `--no-push` lists the pushes as `disabled` and pushes nothing.

## Audit interface (`exocortex_engine.audit`)

A rule is `check(ctx)`, returning an iterable of `Finding` whose `rule` is the name it is
registered under (kebab-case, unique). Rules run in registration order. A rule that raises,
or returns anything else, yields one `severity: error` finding with its name (subject: the
main branch as a `ref`) and the other rules still run.

- `register(rule_name, check)`, `run_all(ctx)`, `rule_count()`: the engine's registry,
  `REGISTRY`, which `exocortex_engine.audit_rules` fills when imported.
- `Registry` is the same API on a private registry (tests).

### Workspace rules (`.exocortex/audit/`)

A workspace adds its own rules in a Python package at a fixed place. `survey` loads it when
`.exocortex/audit/__init__.py` exists at the root of the working tree.

**This runs workspace code.** It runs inside `survey`, with the same interpreter, user and
rights as the engine. Whatever is in `.exocortex/audit/` in your working tree, including
what you pulled from the remote, runs at the next `survey`: cloning somebody else's
workspace and running `/exo:onboard` executes their audit code.

```python
# .exocortex/audit/__init__.py
from exocortex_engine.audit import Finding, Subject, Suggest

def _check(ctx):
    if ctx.git.read_bytes(ctx.main, "contexts/reading-list.md") is None:
        yield Finding(rule="ws-reading-list", severity="info",
                      subject=Subject("path", "contexts/reading-list.md"),
                      message="no reading list on main", suggest=None)

def register(registry):
    registry.register("ws-reading-list", _check)
```

- Rule names must start with `ws-`; engine rules never do, so a later engine rule cannot
  collide with yours. Register on the `registry` passed in, not with `audit.register`.
- Relative imports within the package work (`from .helpers import ...`). `sys.path` is not
  changed, so a file name there cannot shadow the standard library. No bytecode is written
  (a `__pycache__/` would make the working tree dirty).
- Stable within 0.x: `Finding`, `Subject`, `Suggest`, `registry.register`,
  `registry.api_version` (integer, `1`) and these attributes of `ctx`: `git`, `main` (full
  ref name), `today`, `now`, `survey`. Nothing else is guaranteed.
- `ctx.survey` is a copy of what `survey` computed before the findings: `main`, `worktree`,
  `content_branches`, `projects`, shaped as in the output.
- What a rule prints goes to stderr; stdout belongs to `survey`'s output.
- The package is optional and changes no data format, so the workspace `contract` stays as
  it is.

**Loading** is all or nothing: the rules count only when `register` returns. A syntax or
import error, no `register`, an exception from it, a name without the prefix or used twice,
or a call to `audit.register` gives none of them and one finding: `workspace-audit-load`
(`error`, subject `path:.exocortex/audit/__init__.py`, message
`workspace audit not loaded: <ExcType>: <first line>`, no suggestion). `survey` still ends
`result: ok` and the engine rules run. `survey --no-workspace-audit` skips the package
(for debugging).

**Rules must not write** (no ref, no file). Engine rules run first; then, around loading and
running the workspace code, `survey` compares `git for-each-ref` and
`git status --porcelain --branch --untracked-files=all`. A difference gives
`workspace-audit-mutated` (`error`, same subject). This is a check after the fact, not a
sandbox: nothing is undone, and it does not see writes to ignored files, further edits to a
file that was already modified or untracked, anything outside the repository, or a push that
moves no local ref. A concurrent git command in the same repository can trigger it too.

Rules have no time limit; a slow one slows `survey` down.
