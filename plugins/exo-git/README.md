# exo-git

Standalone git chores for Claude Code. It needs no Exocortex workspace and does not depend on
the `exo` plugin.

## Skills

| Skill | What it does |
|---|---|
| `/exo-git:git-merge-cleanup` | Delete branches after a merge, or rebase a branch and resolve conflicts. A script measures whether each branch is in the target (including squash and rebase merges), every destructive step is confirmed on its own, and a remote branch that open requests still target is kept |
| `/exo-git:mr-draft` | Draft the title and description of a merge request or pull request for one or more branches, from facts a script measures. Text only: it never pushes or calls a platform API |

Both take the target branch from the remote HEAD unless you name one.

## Platforms

Native Windows is the baseline. The scripts are covered by tests run on macOS; nothing here has
been verified on Windows yet.

## Network

Both skills talk to your git remote (`git fetch`, `git ls-remote`). `git-merge-cleanup` also
pushes the deletions and force pushes you confirm, and may use `gh` or `glab` to look up
requests on the repository's own host. The skills contact nothing else.

## Dependencies and licences

Neither skill needs a third-party Python package, and nothing below is bundled or installed for
you.

| Program | Needed for | Licence | Windows | macOS |
|---|---|---|---|---|
| Git on `PATH` (2.38 or later to recognise squash and rebase merges) | both | GPL-2.0 | `winget install --id Git.Git -e --source winget` | `brew install git` |
| Python 3.10 or later | both | PSF License | installer from python.org | `brew install python` |
| GitHub CLI `gh`, optional | `git-merge-cleanup` | MIT | `winget install --id GitHub.cli --source winget` | `brew install gh` |
| GitLab CLI `glab`, optional | `git-merge-cleanup` | MIT | `winget install --id GLab.GLab -e` | `brew install glab` |

Without `gh` or `glab`, `git-merge-cleanup` asks you to check the web page before it deletes a
remote branch.

## Interpreter setting

Scripts run with the interpreter in the plugin option `python`: the full path of a Python
3.10+ executable, for example the one in a virtual environment made with `python -m venv`.

```sh
claude plugin install exo-git@exocortex-engine --config python=<full path to python>
claude plugin configure exo-git@exocortex-engine    # shows the options and which are unset
```

Both skills stop and explain how to set the option when it is unset or the file does not exist.
They do not guess a path, call a bare `python`, or use `uv run`.

Loading a skill reports neither case. Observed with Claude Code 2.1.332 on macOS, the plugin
loaded through `--plugin-dir`: an unset option leaves the placeholder text in the skill as
written, and a path to a missing file is substituted unchecked. A marketplace install and
Windows are not verified.

## Updating

```sh
claude plugin update exo-git@exocortex-engine
```

Then run `/reload-plugins` (or restart Claude Code). Third-party marketplaces do not update
automatically by default. The plugin has its own version in `.claude-plugin/plugin.json`,
independent of the engine version.
