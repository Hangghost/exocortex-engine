# exocortex-engine

The shared engine for Exocortex instances. Every push to this repository is a public
release, so the first thing in it is a gate that keeps private identifiers out.

## `/exo:project`

Project context management for a workspace repository (`new`, `load`, `update`, `board`,
`land`): the stdlib-only package `exocortex_engine` plus the Claude Code plugin `exo` in this
repository's marketplace. Contract, CLI and installation: [docs/exo-project.md](docs/exo-project.md).

## `/exo:content`

Commits what you wrote in the working tree to `content/<date>` and `project/<name>` without
switching branches, recomputes the `contexts/<folder>/INDEX.md` navigation index on the
branch, and lands it on `main` while the committed files stay in your working tree:
[docs/exo-content.md](docs/exo-content.md).

## `/exo:roadmap`

A project's structure as one checked file, `projects/<name>/ROADMAP.yaml` on its project
branch: `synthesize` drafts it, `revise` rewrites it from fresh material and shows what
changed, `diff` compares without writing. `/exo:content commit` refuses a ROADMAP that fails
the validator: [docs/exo-roadmap.md](docs/exo-roadmap.md).

## `/exo:todo`

Todos in one file, `inbox/todos.md`, one line per entry (`add`, `list`, `set`, `done`, and a
`triage` mode), written to `content/<today>` without switching branches; `list --json` is
what the other commands read: [docs/exo-todo.md](docs/exo-todo.md).

## `/exo:next`

One project's open items (ROADMAP tasks, `## 下一步` of `PROJECT.md`, the project's todos)
as one read-only inventory, merged and counted, and at most three waves to move them:
[docs/exo-next.md](docs/exo-next.md).

## `/exo:onboard`

The start of the day: a one-page digest (state of `main` and the working tree, unlanded past
days, health findings, board, todos, open items, suggested next steps), read-only unless you
agree to a commit or a fast-forward. The deterministic half is `python -m exocortex_engine.day`
([docs/exo-day.md](docs/exo-day.md)); the flow is in
[docs/exo-onboard-eod.md](docs/exo-onboard-eod.md).

## `/exo:eod`

The end of the day: land past dates, update the projects that moved, commit the working tree,
offer milestones, land today and push, then a report. It only orchestrates the existing
primitives and never forces; unattended runs need `--allow commit,land,push` and still never
write a work_log or pick a milestone: [docs/exo-onboard-eod.md](docs/exo-onboard-eod.md).

## `/exo:report`

`weekly`: one report for a manager across the projects you name. It reads each `## 下一步` and
the week's work_logs, compares the list with the last report, asks you once for the facts, and
renders one self-contained HTML deck plus a plain-text copy into `contexts/weekly_reports/`.
Nothing is reported as done unless the entry is marked so or you confirm it:
[docs/exo-report-weekly.md](docs/exo-report-weekly.md).

## `/exo:discuss`

A discussion partner: a decision tree asked one full round at a time, each question with a
recommended answer; it writes the outcome to `contexts/thought_review/` through
`/exo:content commit` and records where it was handed off. It does not implement anything:
[docs/exo-discuss.md](docs/exo-discuss.md).

## `/exo:eval`

An operation assessment (should this be automated, and in what form): side effects, script
versus agent, the form to use; after you confirm, one record in `contexts/thought_review/`
through `/exo:content commit`. It does not implement anything:
[docs/exo-eval.md](docs/exo-eval.md).

## `/exo:decision-ui`

Offline batch decisions: a deterministic renderer turns a queue of items into one
self-contained HTML page, you mark them in a browser, export a decisions JSON, and an applier
you write for that queue applies it (dry-run, fail-fast, idempotent). The package part is
`python -m exocortex_engine.decision_ui render|validate`
(`exocortex_engine.decision_ui`); the method is in
[plugins/exo/skills/decision-ui/SKILL.md](plugins/exo/skills/decision-ui/SKILL.md).

## `/exo:doc-formatter`

Formats pasted or drafted content into a workspace document (`work_log`, `survey`,
`thought_review`, `blog`): type, `l0` frontmatter for the navigation index, path and file
name under `contexts/<folder>/`; after you confirm the preview it commits through
`/exo:content`:
[plugins/exo/skills/doc-formatter/SKILL.md](plugins/exo/skills/doc-formatter/SKILL.md).

## Hooks

- **Persona check** (SessionStart): warns when the workspace declares a persona plugin in
  `.exocortex/instance.toml` that this Claude Code configuration does not have installed, has
  disabled, or cannot be checked: [docs/exo-persona.md](docs/exo-persona.md).
- **Guard** (PreToolUse): stops Claude's shell commands and file writes that would break a
  workspace invariant, such as switching to a managed branch, writing its ref by hand,
  discarding uncommitted work or force pushing:
  [docs/exo-guard.md](docs/exo-guard.md).

Both hooks run on `node`; the Python package still uses only the standard library.

## Install

```sh
claude plugin marketplace add Hangghost/exocortex-engine
claude plugin install exo@exocortex-engine --scope project
```

Setting up a workspace (Python dependency, executor, versions): [docs/exo-project.md](docs/exo-project.md#installing-in-a-workspace).
Cutting a release (integration branch, CI, fast-forward, tag): [docs/RELEASING.md](docs/RELEASING.md).

## 周邊工具 (peripheral tools)

Three more plugins in the same marketplace hold standalone tools. They need no Exocortex
workspace and not the `exo` plugin, each is installed on its own, and each has its own version.

```sh
claude plugin marketplace add Hangghost/exocortex-engine
claude plugin install exo-docs@exocortex-engine --config python=<full path to python>
claude plugin install exo-git@exocortex-engine --config python=<full path to python>
claude plugin install exo-methods@exocortex-engine --config python=<full path to python>
```

`python` is the interpreter that runs a plugin's scripts. To update one, run
`claude plugin update <plugin>@exocortex-engine`, then `/reload-plugins`.

Native Windows is the baseline; none of the skills below has been verified on it yet.

| Plugin | Skill | Needs | Status |
|---|---|---|---|
| [`exo-docs`](plugins/exo-docs/README.md) | `meeting-minutes` | nothing for HTML; Python with `playwright` and Chromium for PDF | available |
| `exo-docs` | `pdf-to-editable` | Python with `pdf2docx`, which pulls in PyMuPDF (AGPL-3.0 or commercial) | available |
| `exo-docs` | `pdf-simp-to-trad` | Python packages, including PyMuPDF; network for fonts on the first conversion | available |
| [`exo-git`](plugins/exo-git/README.md) | `git-merge-cleanup` | `git` (2.38+ for squash and rebase merges), Python; `gh` or `glab` optional | available |
| `exo-git` | `mr-draft` | `git`, Python | available |
| [`exo-methods`](plugins/exo-methods/README.md) | `ogsm-coach` | Python, for the structure check | available |
| `exo-methods` | `llm-eval-framework` | none | available |

The third-party packages and their licences are listed in each plugin's README.

The `impeccable` frontend design skill is not redistributed here; install it from its
upstream, [pbakaus/impeccable](https://github.com/pbakaus/impeccable).

## Private identifier gate

`tools/identifier_gate.py` is a single stdlib-only Python script (3.10+, macOS, Linux and
Windows; no packages to install). It checks content against two sets of regular expressions:

- **Built-in patterns** (`B1`, `B2`, ...): home-directory absolute paths (macOS and Windows)
  and tailnet addresses in the 100.64/10 range. These are in the script.
- **Private patterns** (`P1`, `P2`, ...): read at run time from an identifier list that lives
  **outside** this repository. The list itself is private and is never committed.

It **fails closed**: if the list is missing, unreadable, malformed, has no patterns, or
contains a pattern that does not compile or matches the empty string, the gate exits non-zero
and says why. It never treats "could not check" as "nothing found".

Exit codes: `0` clean, `1` identifiers found, `2` the gate could not check.

### What is checked where

| Layer | Hook / job | Checks |
|---|---|---|
| Local | `pre-commit` | staged file contents and paths, author and committer identity |
| Local | `commit-msg` | the commit message |
| Local | `pre-push` | every file version, path and commit (message, names, emails) reachable from what is being pushed |
| CI | `identifier-gate / gate` | the same as `pre-push`, for everything reachable from `HEAD` |
| CI | `identifier-gate / gate` | every file in `.githooks` is mode `100755` (git silently skips a hook that is not executable) |
| CI | `identifier-gate / tests` | unit tests on `ubuntu-latest` and `windows-latest` |
| CI | `identifier-gate / peripheral-deps` | the `exo-docs` tests with their packages and Chromium installed, on both systems; a skip fails it |

`git commit --no-verify` skips the local commit hooks; `pre-push` and CI are the backstops.
CI runs after the push, so it detects rather than prevents: keep the local hooks installed.

### Install the hooks

Once per clone:

```sh
git config core.hooksPath .githooks
```

Without it git runs none of the hooks and says nothing. The unit tests check it: outside
GitHub Actions, `python -m unittest discover -s tests` fails with the command above until
`core.hooksPath` points at `.githooks`.

The hooks look for `python3`, then `python`, then `py`, and set `PYTHONUTF8=1` so output works
on a cp950 Windows console. They run the script with the base interpreter, so no virtual
environment or launcher executable is involved.

### Identifier list

Location, in order of precedence:

1. the path in the environment variable `EXO_IDENTIFIERS_FILE`
2. `~/.config/exocortex/identifiers.yaml` (the home directory as Python's `Path.home()` sees
   it, which also works on Windows)

Keep it readable only by you (`chmod 600`). Format, a deliberately narrow YAML subset:

```yaml
# Lines starting with # are comments.
patterns:
  - 'single-quoted regex, '' escapes a quote'
  - "double-quoted regex, JSON escapes such as \\d"
  - bare-regex-to-end-of-line
```

Anything else is a format error. Patterns are Python regular expressions, case-sensitive,
matched line by line.

### CI secret

The CI job reads the same list from the Actions secret `EXO_IDENTIFIERS`, writes it to a file
under `$RUNNER_TEMP`, and points `EXO_IDENTIFIERS_FILE` at it. When you change your local list,
update the secret (run inside this clone; `gh` picks the repository from the `origin` remote,
or pass `--repo <owner>/exocortex-engine`):

```sh
gh secret set EXO_IDENTIFIERS < ~/.config/exocortex/identifiers.yaml
```

If the secret is unavailable (for example on a pull request from a fork) the job fails closed.

### Output

Locally the gate prints `location: pattern-id: 'matched text'` so you can fix it.

Under GitHub Actions (or with `--redact` / `EXO_GATE_REDACT=1`) it prints only the location
(`path:line`, or a commit and field) and the pattern id. It never prints the matched text or
a pattern, because Actions logs of a public repository are public. A path that itself matches
a pattern is replaced with a placeholder.

### Run it by hand

```sh
python tools/identifier_gate.py staged            # what pre-commit runs
python tools/identifier_gate.py message FILE      # what commit-msg runs
python tools/identifier_gate.py history HEAD      # what CI runs
python -m unittest discover -s tests -v           # tests use synthetic lists only
```

`--redact` (never print matched text) is a global option, so it goes before the subcommand:
`python tools/identifier_gate.py --redact staged`. Placed after it
(`identifier_gate.py staged --redact`), argparse rejects it with exit 2, which looks like a gate
block but is only a usage error.

## License

Apache License 2.0; see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
