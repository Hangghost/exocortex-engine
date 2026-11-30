# exo-docs

Standalone document tools for Claude Code. It needs no Exocortex workspace and does not
depend on the `exo` plugin.

## Skills

| Skill | What it does | Status |
|---|---|---|
| `meeting-minutes` | Structured meeting minutes in HTML from any transcript; PDF is optional | 建置中 (in progress) |
| `pdf-to-editable` | Rebuild a PDF as an editable DOCX | 建置中 (in progress) |
| `pdf-simp-to-trad` | Convert the Simplified Chinese text of a PDF to Traditional, keeping the layout | 建置中 (in progress) |

## Platforms

Native Windows is the baseline. Nothing here has been verified on Windows yet.

## Dependencies and licences

A skill that needs third-party packages ships a `requirements.txt` in its directory. When a
package is missing it prints the install command and stops: nothing is installed for you, and
`uv` is not required.

`pdf-to-editable` and `pdf-simp-to-trad` depend on PyMuPDF, which is offered under AGPL-3.0
or a commercial licence. This plugin does not include it; you install it yourself, so check
that its licence is acceptable where you work. `pdf-simp-to-trad` needs network access the
first time, to download fonts.

## Interpreter setting

Scripts run with the interpreter in the plugin option `python`: the full path of a Python
3.10+ executable, for example the one in a virtual environment made with `python -m venv`.

```sh
claude plugin install exo-docs@exocortex-engine --config python=<full path to python>
claude plugin configure exo-docs@exocortex-engine    # shows the options and which are unset
```

A skill that runs a script stops and explains how to set the option when it is unset or the
file does not exist. It does not guess a path, call a bare `python`, or use `uv run`.

Loading a skill reports neither case. Observed with Claude Code 2.1.332 on macOS, the plugin
loaded through `--plugin-dir`: an unset option leaves the placeholder text in the skill as
written, and a path to a missing file is substituted unchecked. A marketplace install and
Windows are not verified.

## Updating

```sh
claude plugin update exo-docs@exocortex-engine
```

Then run `/reload-plugins` (or restart Claude Code). Third-party marketplaces do not update
automatically by default. The plugin has its own version in `.claude-plugin/plugin.json`,
independent of the engine version.
