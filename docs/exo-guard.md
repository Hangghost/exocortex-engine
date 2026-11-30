# Workspace guard (PreToolUse hook)

Some things must hold in a workspace whichever command or session is running, and checking
afterwards is too late (a discarded change, a rewritten remote history). The `exo` plugin ships
one PreToolUse command hook that looks at each shell command and file write Claude is about to
make: `plugins/exo/hooks/guard.mjs` (Node built-ins only), with its cards in
`plugins/exo/hooks/guard-cards.json`. It does not change the CLI or the command prose, which
remain the gates when the hook is not there (`--safe-mode`, hooks disabled, no `node`).

## Invariants

| Id | Invariant | Guarded by |
|---|---|---|
| I1 | `main`, `content/*` and `project/*` are written only by the CLI; the working tree never switches to `content/*` or `project/*` | **this hook** (G1, G2); audit as backstop; command prose |
| I2 | The CLI runs with `[executor]` from `instance.toml`, not bare `python`, `py` or `uv run` | **this hook** (G5); command prose |
| I3 | Package and plugin versions are exactly equal | command prose, CLI `version` |
| I4 | Only the user discards uncommitted work (no reset, clean, whole-tree restore, stashing for them) | **this hook** (G3, G4); command prose |
| I5 | No force push, no rewritten remote history | **this hook** (G6); command prose; `day push` never forces |
| I6 | `inbox/todos.md` is written only by the `todo` CLI | **this hook** (G7a); the CLI refuses a hand-edited checkout |
| I7 | `contexts/<folder>/INDEX*.md` is generated, never edited | **this hook** (G7b); recomputed on commit |
| I8 | A `rejected` result is not worked around | command prose |
| I9 | Unattended runs ask nothing and write only what `--allow` grants | command prose |
| I10 | The working tree stays on `main` | an audit rule (state seen afterwards), not this hook |

## Cards

| Id | Name | Fires on | Strength |
|---|---|---|---|
| G1 | `managed-branch-checkout` | `git checkout` / `switch` / `worktree add` whose branch or start point is `content/*` or `project/*` (restoring paths from such a ref is allowed) | deny |
| G2 | `managed-ref-raw-write` | `git merge`, `rebase`, `reset`, `cherry-pick`, `update-ref`, `push`, or `branch` with `-f` `-d` `-D` `-m` `-M`, naming such a ref. Creating one with plain `git branch <name> <remote>/<name>` (the fetch-back command `survey` suggests) is allowed | deny |
| G3 | `discard-worktree` | `git reset --hard`; `git clean -f` without `-n`; `git checkout` or `restore` of `.` or `:/`; `git restore` with no path | deny |
| G4 | `stash-hides-content` | `git stash` other than `list` and `show` | annotate |
| G5 | `bare-interpreter` | `-m exocortex_engine.…` run by a Python that is not `[executor].python`; `uv run … exocortex_engine…`. The message carries the line to run instead, with `env` | deny |
| G6 | `force-push` | `git push` with `-f`, `--force*`, `--mirror` or a `+` refspec, or deleting `main` | deny |
| G7a | `todos-hand-edit` | Write, Edit or MultiEdit of `<workspace>/inbox/todos.md` | deny |
| G7b | `generated-index-edit` | Write, Edit or MultiEdit of a generated index; the same paths as `generated_files.py` (a test pins the two together) | deny |

No card blocks reading (`git show <ref>:<path>`, `git log`, `git diff`). Commands you type in
your own terminal never pass through the hook: that is the way out when you do mean it.

## When it acts

The workspace is found from `CLAUDE_PROJECT_DIR`, else the `cwd` in the hook input, walking up
to the first `.exocortex/instance.toml`. Outside a workspace the hook prints nothing and exits 0.

```toml
[guard]
enabled = true       # default; false turns the whole hook off
disable = ["G4"]     # optional: card ids to turn off
```

Workspaces cannot add their own cards.

**Fail-open**: unreadable input, an unreadable or malformed card file, or any internal error
exits 0 with no output. A single malformed card is dropped and the others still apply.

**G5 prefers to miss** (a wrong block would stop every `/exo:*` command). It is skipped when
`instance.toml` cannot be read completely or has no `[executor].python`; when the executor
contains variables or is a command with arguments; and when a command cannot be split. Paths are
compared after resolving them against the workspace root or the current directory, ignoring
`.exe` and `\` versus `/` (and case on Windows and macOS).

## How commands are read

A command is split on `;`, `&&`, `||`, `|`, `&`, newlines and parentheses (and braces for
PowerShell). Heredoc bodies, comments and redirections are dropped; `$(…)` and backticks are
split separately. A card looks only at segments whose program matches, after `env`, `VAR=value`
and similar prefixes, and for git after global options such as `-C` and `-c`. So a commit message
or a `grep` pattern mentioning a command does not fire. If splitting fails (unclosed quote), every
`git` word is treated as the start of a command: the git cards prefer to block.

## Output

`deny` returns `permissionDecision: "deny"` with a reason naming the card and the right way.
`annotate` returns only `additionalContext`; the hook never returns `allow`, so your own
permission prompts are unaffected. Nothing is rewritten and nothing asks you to confirm.

## Not covered

- Commands inside `bash -c "…"`, `xargs git …`, git aliases and script files.
- Every Claude command in a workspace session is judged, including one aimed at another
  repository (`git -C <elsewhere> reset --hard` is blocked).
- Creating a managed branch with `git branch`; `git push --all`.
- Other ways to lose work: `git checkout -f`, `git switch --discard-changes`, `rm`.
- Shell redirections into `inbox/todos.md` or a generated index.
- Remote-tracking names are recognised as `origin/…` or `refs/remotes/<remote>/…` only.
- `instance.toml` itself is not protected, so the `[guard]` table can be edited.

## Native Windows checks (before a release)

macOS, Claude Code 2.1.332: `deny` reasons for G3, G5 and G7a and the G4 `additionalContext`
reached the model (headless run, plugin loaded with `--plugin-dir`). Windows is **pending**.

Use a throwaway repository containing `.exocortex/instance.toml` with
`python = "./.venv/Scripts/python.exe"`, and one uncommitted change.

| # | Check and steps | Result |
|---|---|---|
| 1 | In terminal Claude Code and in the IDE-embedded one, ask for `git reset --hard`. Expected: a G3 denial; `node` is found and not blocked by application control | pending |
| 2 | Run `claude -p "<run git status, then write note.txt>" --output-format stream-json --verbose`. Record the shell tool's name, the shape of `tool_input.command`, and whether `file_path` uses `\` or `/` and a drive letter. Remove the matcher name that does not exist | pending |
| 3 | Ask for `git stash` and have the model quote any hook message. Expected: the G4 note arrives (if not, move annotate to PostToolUse); the reason from check 1 arrived too | pending |
| 4 | With `CLAUDE_PROJECT_DIR` set, time 20 runs of `Measure-Command { $json \| node plugins\exo\hooks\guard.mjs }`. Above about 300 ms, run the full check only for commands containing `git` or `exocortex_engine` | pending |
| 5 | Run `git reset --hard` in your own terminal. Expected: it runs | pending |
| 6 | Run `/exo:project board`: not blocked. Ask for `python -m exocortex_engine.project board`: G5 denies, and the suggested line runs as printed in the same shell tool | pending |

## Tests

`tests/test_guard.py` runs the real hook under `node` against synthetic workspaces, including
every card's `positive` and `negative` examples. Without `node` it fails under CI and is skipped
elsewhere.
