# exo-docs

Standalone document tools for Claude Code. It needs no Exocortex workspace and does not
depend on the `exo` plugin.

## Skills

| Skill | What it does | Needs |
|---|---|---|
| `meeting-minutes` | Structured meeting minutes in HTML from any transcript; PDF is optional | Nothing for HTML; the interpreter and `playwright` with Chromium for PDF |
| `pdf-to-editable` | Rebuild a text-based PDF as an editable DOCX (no OCR, no upload) | The interpreter and `pdf2docx` |
| `pdf-simp-to-trad` | Convert the Simplified Chinese text of a PDF to Traditional, keeping the layout | The interpreter, the packages below, network on the first conversion |

## Platforms

Native Windows is the baseline, but **nothing here has been verified on Windows yet**. The
scripts were run on macOS with Python 3.10.

| Skill | Known limits |
|---|---|
| `meeting-minutes` | The PDF step needs a Chromium that `playwright` can download and start |
| `pdf-to-editable` | Complex forms, multi-column pages and floating objects can shift; scanned PDFs yield no text |
| `pdf-simp-to-trad` | Only embedded TrueType CID fonts. Reference fonts are Noto Serif SC and Noto Sans SC, plus some system fonts on macOS only, so a PDF set in another typeface can be refused until you accept a substitute |

## Dependencies and licences

This plugin contains no third-party packages or fonts. You install what a skill needs from its
`requirements.txt`, so check that the licences are acceptable where you work. When something is
missing the script prints the install command and stops: nothing is installed for you, and `uv`
is not required.

One virtual environment can serve all three skills. Quote the path of the interpreter if it
contains spaces (in PowerShell, put `&` in front of a quoted path):

```sh
<python> -m venv <venv directory>
<venv python> -m pip install -r <plugin directory>/skills/meeting-minutes/requirements.txt
<venv python> -m playwright install chromium
<venv python> -m pip install -r <plugin directory>/skills/pdf-to-editable/requirements.txt
<venv python> -m pip install -r <plugin directory>/skills/pdf-simp-to-trad/requirements.txt
```

**PyMuPDF** is offered under AGPL-3.0 or a commercial licence from Artifex. `pdf-simp-to-trad`
uses it directly and `pdf-to-editable` through `pdf2docx`. Using it inside a product or a
network service can put AGPL obligations on you.

Licences as declared by the releases checked on 2026-11-30:

| Skill | Package (checked release) | Licence |
|---|---|---|
| `meeting-minutes` | `playwright` (1.65.2) | Apache-2.0; its driver bundles Node.js (MIT) and other notices |
| | `greenlet`, pulled in by `playwright` | MIT and PSF-2.0 |
| | Chromium, downloaded by `playwright install` | BSD-style, with third-party notices shipped beside the binary |
| `pdf-to-editable` | `pdf2docx` (0.5.13) | MIT. Require 0.5.12 or later: 0.5.8 is GPL-3.0 and 0.5.9 to 0.5.11 are AGPL-3.0. Upstream says it is no longer actively maintained |
| | `PyMuPDF` (1.28.2), pulled in by `pdf2docx` | AGPL-3.0 or commercial |
| | `python-docx`, `termcolor`, pulled in | MIT |
| | `fire`, pulled in | Apache-2.0 |
| | `lxml`, pulled in | BSD-3-Clause |
| | `typing_extensions`, pulled in | PSF-2.0 |
| | `opencv-python-headless`, pulled in | Apache-2.0 (OpenCV), MIT (packaging); the wheel bundles third-party libraries, including FFmpeg under LGPL |
| both PDF skills | `fontTools` (4.65.0) | MIT |
| | `numpy` (2.2.6) | BSD-3-Clause, with bundled components |
| `pdf-simp-to-trad` | `PyMuPDF` (1.28.2) | AGPL-3.0 or commercial |
| | `opencc-python-reimplemented` (0.1.7) | Apache-2.0, including OpenCC dictionary data |
| | `pillow` (12.3.0) | MIT-CMU |
| | Noto Serif SC, Noto Sans SC fonts | SIL OFL 1.1 |

`pdf-simp-to-trad` downloads the two Noto fonts from `github.com/google/fonts` on the first
conversion and keeps them in the plugin data directory (`fonts/` under `${CLAUDE_PLUGIN_DATA}`).
A converted PDF embeds glyphs of the font it borrowed; when that is a system font, check its
embedding licence before passing the file on.

## Interpreter setting

Scripts run with the interpreter in the plugin option `python`: the full path of a Python
3.10+ executable, for example the one in a virtual environment made with `python -m venv`.

```sh
claude plugin install exo-docs@exocortex-engine --config python=<full path to python>
claude plugin configure exo-docs@exocortex-engine    # shows the options and which are unset
```

A skill that runs a script stops and explains how to set the option when it is unset or the
file does not exist. It does not guess a path, call a bare `python`, or use `uv run`.
Producing HTML minutes runs no script and needs no setting.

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
