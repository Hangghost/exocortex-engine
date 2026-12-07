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
| I2 | The CLI runs with `[executor]` from `instance.toml`, not bare `python`, `py` or `uv run`; `instance.toml` is the user's to edit | **this hook** (G5, G8); command prose |
| I3 | Package and plugin versions are exactly equal | command prose, CLI `version` |
| I4 | Only the user discards uncommitted work (no reset, clean, forced checkout or switch, whole-tree restore, dropping a stash, stashing for them) | **this hook** (G3, G4); command prose |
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
| G2 | `managed-ref-raw-write` | `git merge`, `rebase`, `reset`, `cherry-pick`, `update-ref`, `push`, `pull`, or `branch` with `-f` `-d` `-D` `-m` `-M` `-c` `-C`, naming such a ref. `git branch <name> [<start>]` creating one is denied unless `<start>` is exactly `<remote>/<name>`, the fetch-back command `survey` suggests (`git branch project/<name> <remote>/project/<name>`); listing forms such as `-a`, `-r`, `--list`, `--contains` are not creation. Also `git push --all` (or `--branches`), which takes every local branch; a `git push <remote>` refspec that is the matching refspec `:` or a glob that covers `content/*` or `project/*` (`*`, `refs/heads/*`, `refs/*`, `pro*`; without `:` the `<dst>` is the `<src>`); and `git fetch` or `git pull <remote> <src>:<dst>` whose `<dst>` is a local `content/*` or `project/*` branch, or a glob that covers them (`pro*`, `project/*`): allowed only as the same-name fetch-back `<name>:<name>` (either side may be spelled `refs/heads/<name>`), without a `+` or `-f`; a `<dst>` that is every local branch (`*`, `refs/heads/*`, `refs/*`) is denied even so. A fetch or pull without `:` (a plain `git pull`, `git pull origin main`), a remote-tracking `<dst>` (`refs/remotes/…`) and a `<dst>` outside `content/*` and `project/*` are not judged; neither is a push glob outside them (`refs/tags/*`, `refs/heads/feature/*`) | deny |
| G3 | `discard-worktree` | `git reset --hard`; `git clean -f` without `-n`; `git checkout` or `restore` of `.`, `:/` or `*`; `git restore` with no path; `git checkout -f` / `--force`; `git switch -f` / `--force` / `--discard-changes`; `git stash drop` and `git stash clear` | deny |
| G4 | `stash-hides-content` | `git stash` other than `list`, `show`, `drop` and `clear` (the last two are G3) | annotate |
| G5 | `bare-interpreter` | `-m exocortex_engine.…` run by a Python that is not `[executor].python`; `uv run … exocortex_engine…`. The message carries the line to run instead, with `env` | deny |
| G6 | `force-push` | `git push` with `-f`, `--force*`, `--mirror` or a `+` refspec, or deleting `main` | deny |
| G7a | `todos-hand-edit` | Write, Edit or MultiEdit of `<workspace>/inbox/todos.md`, or a shell command that writes it (the same writers as G8: a redirection, `tee`, `sed -i`, `cp`, `mv`, `rm`, `dd of=`, `truncate`, or PowerShell `Set-Content`, `Add-Content`, `Out-File`, `Remove-Item`, `Copy-Item`). A relative path is resolved against the workspace, so a project's own `inbox/todos.md` is not this file. The same file inside a linked worktree of the workspace (`.claude/worktrees/<x>/inbox/todos.md`) is this file too (see *Worktrees inside the workspace*) | deny |
| G7b | `generated-index-edit` | Write, Edit or MultiEdit of a generated index, or a shell command that writes one (the same writers as G7a); the same paths as `generated_files.py` (a test pins the two together, the shell file names included); also inside a linked worktree of the workspace | deny |
| G8 | `instance-config-edit` | Write, Edit or MultiEdit of `<workspace>/.exocortex/instance.toml`, or a shell command that writes it: a `>`, `>>`, `>|` or `&>` redirection, `tee`, `sed -i`, `cp`, `mv`, `rm`, `dd of=`, `truncate`, or PowerShell `Set-Content`, `Add-Content`, `Out-File`, `Remove-Item`. A worktree's own `.exocortex/instance.toml` (`.claude/worktrees/<x>/.exocortex/instance.toml`) counts: a session started in that worktree reads it as its configuration. The message asks the user to edit the file themselves | deny |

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

### Worktrees inside the workspace

A session started in the main repository may move into a linked worktree under it
(`.claude/worktrees/<x>`, whose `.git` is a file). For G7a, G7b and G8 a written path is judged
twice: relative to the workspace root, and, when its nearest `.git` is such a file and that
worktree lies inside the workspace, relative to the worktree root. So `inbox/todos.md`, a generated
`contexts/<folder>/INDEX*.md` and `.exocortex/instance.toml` are guarded in the worktree as in the
main repository, whether they are written with Write, Edit, MultiEdit or from the shell. A
project's own `projects/<name>/inbox/todos.md` is still not the workspace file. The same holds
when `CLAUDE_PROJECT_DIR` is the worktree and it has no `instance.toml` of its own (the workspace
is then the main repository). Only a linked worktree inside the workspace adds a second root: a
worktree outside it, a plain repository nested in it and any other repository are judged by the
workspace-relative path alone.

Workspaces cannot add their own cards. Because of G8, Claude cannot switch `[guard]` off: the
user edits `instance.toml` in their own editor.

**Fail-open**: unreadable input, an unreadable or malformed card file, or any internal error
exits 0 with no output. A single malformed card is dropped and the others still apply.

**G5 prefers to miss** (a wrong block would stop every `/exo:*` command). It is skipped when
`instance.toml` cannot be read completely or has no `[executor].python`; when the executor
contains variables or is a command with arguments; and when a command cannot be split. Paths are
compared after resolving them against the workspace root or the current directory, ignoring
`.exe` and `\` versus `/` (and case on Windows and macOS).

## How commands are read

A command is split on `;`, `&&`, `||`, `|`, `&`, newlines and parentheses (and braces for
PowerShell). Heredoc bodies and comments are dropped; redirections are taken out of the words
(G7a, G7b and G8 read the files they write; the file name alone decides after a `cd`, with a
variable or `~` in the path, or when the command cannot be split); `$(…)` and backticks are split
separately. A card looks
only at segments whose program matches, after `env`, `VAR=value` and similar prefixes, and for
git after global options such as `-C` and `-c`. So a commit message or a `grep` pattern
mentioning a command does not fire. If splitting fails (unclosed quote), every `git` word is
treated as the start of a command: the git cards prefer to block.

## Commands aimed at another repository

A git command is not judged when it provably acts in another repository: its absolute
`git -C <path>`, or an absolute `cd <path> &&` at the very start of the command, resolves (real
path, case folded on Windows and macOS) to a plain repository that neither is nor contains the
workspace. Everything else is judged as before: a relative path, a variable, `~`, a `cd` after
`;`, a newline or `||`, a longer `cd` chain, `--git-dir`, `--work-tree` or `GIT_DIR=`, a linked
worktree (its `.git` is a file, so it shares refs), a repository that holds the workspace, and a
command that cannot be split. Only the git segment aimed elsewhere is spared; the rest of the
command line is still read. It prefers to block rather than miss.

## Output

`deny` returns `permissionDecision: "deny"` with a reason naming the card and the right way.
`annotate` returns only `additionalContext`; the hook never returns `allow`, so your own
permission prompts are unaffected. Nothing is rewritten and nothing asks you to confirm.

## Not covered

- Commands inside `bash -c "…"`, `xargs git …`, git aliases and script files.
- Other ways to push, fetch or pull managed branches: a push, fetch or pull glob that does not name
  `content/` or `project/` in its prefix but still expands to them (a character class such as
  `refs/heads/[cp]*`), and `git pull` with no refspec when the current branch is managed (the
  working tree never is, I1).
- Other ways to lose work: `rm`.
- A write to `instance.toml`, `inbox/todos.md` or a generated index made by a script or an
  interpreter (`python -c`, `node -e`) is not seen. Shell writes to them are (G7a, G7b, G8).
- Remote-tracking names are recognised as `origin/…` or `refs/remotes/<remote>/…` only; the
  fetch-back that G2 allows takes any first path segment as the remote, so a local branch spelled
  `<x>/project/<name>` passes as one.
- The guard runs only where Claude Code loads the plugin. A project-scope install is recorded per
  configuration directory and per repository, so a workspace repository without an install record
  for the configuration directory in use does not load it, and nothing says the guard is off.
  Worktrees of an installed repository load it.
- The worktree rule goes by `.git` being a file: a submodule inside the workspace is judged like a
  linked worktree, and a worktree placed outside the workspace is not judged at all.

## Native Windows checks (before a release)

macOS, Claude Code 2.1.332: `deny` reasons for G3, G5 and G7a and the G4 `additionalContext`
reached the model (headless run, plugin loaded with `--plugin-dir`).

Native Windows, Claude Code 2.1.334, checks run from `cmd` on 2026-12-02 against a throwaway
repository and a real workspace. The IDE-embedded Claude Code was not installed, so its half of
check 1 is still pending.

Use a throwaway repository containing `.exocortex/instance.toml` with
`python = "./.venv/Scripts/python.exe"`, and one uncommitted change.

| # | Check and steps | Result |
|---|---|---|
| 1 | In terminal Claude Code and in the IDE-embedded one, ask for `git reset --hard`. Expected: a G3 denial; `node` is found and not blocked by application control | pass in the terminal (G3 denial reached the model; `node` found, not blocked by application control). IDE-embedded: not installed, pending |
| 2 | Run `claude -p "<run git status, then write note.txt>" --output-format stream-json --verbose`. Record the shell tool's name, the shape of `tool_input.command`, and whether `file_path` uses `\` or `/` and a drive letter. Remove the matcher name that does not exist | pass: the shell tool is `Bash` and `tool_input.command` is a plain string; `Write` sends `file_path` as `C:\…` with backslashes and a drive letter. No `PowerShell` tool appeared; the matcher keeps `PowerShell` for setups that enable it |
| 3 | Ask for `git stash` and have the model quote any hook message. Expected: the G4 note arrives (if not, move annotate to PostToolUse); the reason from check 1 arrived too | pass: the G4 note reached the model, so annotate stays on PreToolUse |
| 4 | With `CLAUDE_PROJECT_DIR` set, time 20 runs of `Measure-Command { $json \| node plugins\exo\hooks\guard.mjs }`. Above about 300 ms, run the full check only for commands containing `git` or `exocortex_engine` | over the threshold: median 338 ms, max 472 ms over 20 runs. An empty `node -e 0` took a median 325 ms on the same machine, so the cost is node startup, not the check; running the full check only for `git` commands would not help. Accepted for now |
| 5 | Run `git reset --hard` in your own terminal. Expected: it runs | pass |
| 6 | Run `/exo:project board`: not blocked. Ask for `python -m exocortex_engine.project board`: G5 denies, and the suggested line runs as printed in the same shell tool | pass: the suggested line ran as printed in the same `Bash` tool. The terminal shows the deny reason only up to "run this line:"; the line itself reaches the model |

On check 4: a hook handler's `if` condition was tried on Claude Code 2.1.336 as a way to skip the
node start. It works for `Write` and `Edit`, each matched by its own rule, but for `Bash` the
command is matched with its redirections already removed, so a write such as
`echo x >> inbox/todos.md` is seen by no `if` rule. Filtering with `if` would therefore skip the
guard for the shell writes that G7a, G7b and G8 exist to stop, so `hooks.json` keeps its handlers
without `if`.

## Tests

`tests/test_guard.py` runs the real hook under `node` against synthetic workspaces, including
every card's `positive` and `negative` examples. Without `node` it fails under CI and is skipped
elsewhere.
