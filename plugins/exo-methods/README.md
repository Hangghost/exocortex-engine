# exo-methods

Standalone methods for Claude Code. It needs no Exocortex workspace and does not depend on
the `exo` plugin.

## Skills

The skill prose and the script output are in Traditional Chinese.

| Skill | What it does | Needs Python |
|---|---|---|
| `/exo-methods:ogsm-coach` | Draft, review, revise and cascade a one-page OGSM plan, with a structure check script | Yes, for the check |
| `/exo-methods:llm-eval-framework` | Method and criteria for choosing a model by evaluation; text only | No |

`ogsm-coach` is an **unofficial** summary compiled from public interviews and book notes. It
is not affiliated with any lecturer, author or organisation, and it contains no paid course
material. The sources are listed in
[`skills/ogsm-coach/references/method.md`](skills/ogsm-coach/references/method.md).

## Platforms

Native Windows is the baseline. The check script uses only the standard library, reads
UTF-8 (with or without a byte order mark) and writes UTF-8, and `llm-eval-framework` is text
only, so both are expected to work there. Nothing here has been verified on Windows yet.

## Dependencies and licences

Neither skill needs a third-party package, so there is no `requirements.txt`: `ogsm-coach`
needs Python 3.10+ and nothing else, and `llm-eval-framework` needs nothing.

`llm-eval-framework` names the following tools as **optional** choices. They are not shipped,
installed or required by this plugin. Install the ones you decide to use into a virtual
environment, with that environment's own Python in place of `<python>`.

| Tool | Licence | Install | Notes from the project |
|---|---|---|---|
| [DeepEval](https://github.com/confident-ai/deepeval) | Apache-2.0 | `<python> -m pip install deepeval` | Collects telemetry unless opted out; offers a login to a hosted service |
| [RAGAS](https://github.com/vibrantlabsai/ragas) | Apache-2.0 | `<python> -m pip install ragas` | Collects analytics unless opted out |
| [OpenCompass](https://github.com/open-compass/opencompass) | Apache-2.0 | `<python> -m pip install opencompass` | Benchmark datasets and models carry their own licences |
| [Label Studio](https://github.com/HumanSignal/label-studio) | Apache-2.0 | `<python> -m pip install label-studio` | Analytics and error reporting are on by default |

Licences and install names were checked on PyPI and in each upstream repository on
2026-11-30; they cover the projects themselves, not their own dependencies. How to turn the
reporting off is in the skill.

## Interpreter setting

Scripts run with the interpreter in the plugin option `python`: the full path of a Python
3.10+ executable, for example the one in a virtual environment made with `python -m venv`.

```sh
claude plugin install exo-methods@exocortex-engine --config python=<full path to python>
claude plugin configure exo-methods@exocortex-engine    # shows the options and which are unset
```

When the option is unset or the file does not exist, `ogsm-coach` skips only the structure
check: its output says the check did not run, why, and how to set the option, and the rest
of the work (drafting, review, revision, cascading, the monthly review) goes on as usual. It
does not guess a path, call a bare `python`, or use `uv run`.

Loading a skill reports neither case. Observed with Claude Code 2.1.332 on macOS, the plugin
loaded through `--plugin-dir`: an unset option leaves the placeholder text in the skill as
written, and a path to a missing file is substituted unchecked. A marketplace install and
Windows are not verified.

## Updating

```sh
claude plugin update exo-methods@exocortex-engine
```

Then run `/reload-plugins` (or restart Claude Code). Third-party marketplaces do not update
automatically by default. The plugin has its own version in `.claude-plugin/plugin.json`,
independent of the engine version.
