# `/exo:report weekly`

A weekly report for a manager, across several projects: what was done this week, what is
finished, what is stuck, what comes next. Same package and plugin as
[`/exo:project`](exo-project.md); stdlib only, Python 3.10+, macOS, Linux and native Windows.
Nothing is published, sent or scheduled, no outside tracker or code repository is read, no
model is run as a subprocess, and nothing decides on its own that something is done.

It is a command of its own (not part of `/exo:eod` or `/exo:next`): the reader is a manager,
the rhythm is weekly, it spans projects and keeps its own record from week to week.

## Division of work

`python -m exocortex_engine.weekly_report` does everything deterministic: reading,
comparing, validating, rendering, writing. The command's prose
([`plugins/exo/commands/report.md`](../plugins/exo/commands/report.md)) asks and writes:

1. `gather` prints the data.
2. One question for the facts: each vanished entry was finished, rewritten (as which one) or
   dropped; which entries the manager should not see; anything blocked or needing help.
3. The session writes the narrative from that data and those answers only, shows the whole
   text and asks "確認寫檔並提交？".
4. It writes the input file outside the workspace, runs `render`, then
   `/exo:content commit --only <the week's files>`.

## CLI

```
<python> -m exocortex_engine.weekly_report version
<python> -m exocortex_engine.weekly_report gather [--week YYYY-Www] [--project NAME]...
<python> -m exocortex_engine.weekly_report render [--week YYYY-Www] [--project NAME]... --input FILE
```

Common options (`--repo`, `--main`, `--remote`, `--json`, `--today`, `--now`), the first line
`result: …` and the exit codes (0 ok, 1 refused, 2 usage error) are those of
`exocortex_engine.project`.

- `--week` defaults to the ISO week of today; a later week is a usage error.
- `--project` is repeatable and sets the page order. Without it, the project list of the
  latest snapshot up to that week is used (any latest one if there is none that early). With
  no snapshot at all the command refuses and lists the INDEX projects whose status is
  `active`: projects are **never** picked automatically. An unknown name is refused.
- `gather` is read-only. With no entry, no work_log and no failed project it says
  `result: noop`. When `--week` was not given, today is a Monday and no chosen project has a
  work_log yet this week, `suggest_week` names the previous week.
- `render` computes everything again and refuses an input whose `digest` differs (a source
  changed while the questions were open, or `--week`/`--project` differ from that `gather`).
  It writes the three files into the working tree; `result: noop` when they already hold
  exactly that.

## Sources (git refs only)

| Source | Read from | Used for |
|---|---|---|
| `## 下一步` | `PROJECT.md` on `project/<name>`, else main | entries, compared with the last report |
| `## 現況` | the same file | `current`: material for the narrative, never rendered as is |
| the week's work_logs | main and local `content/*` (as `project load` finds them) | `### 進展` of each `## HH:MM` section, for files dated inside the week |
| earlier snapshots | `contexts/weekly_reports/*.json` on main, overlaid with what local `content/*` branches changed | the baseline |

For a week before the current one, `PROJECT.md` is read as of the last commit of that branch
up to Sunday 23:59:59 local time (`git rev-list -1 --first-parent --before`), never today's
list in its place. `### 經驗與觀察`, lesson files and `inbox/` never enter the output: private
observations are no material for a manager's report.

### Entries

`## 下一步` is read by the parser `/exo:next` and `board` use
([exo-next.md](exo-next.md#sources)), finished entries included. An entry is finished when it
is marked so: `[x]`, a leading `✅`, or struck through from end to end (a parenthesised note,
`✅` or a full stop may follow the strike). An entry that is only partly struck through is
reported as open, with a warning. A section that has text but no list entry (prose, such as
`/exo:project new --next` writes) is one entry, titled by its first actionable line, with a
warning.

A project whose `PROJECT.md` cannot be read, is not UTF-8 or has no `## 下一步` section is
`state: failed`: it is **not compared** (its whole list would look vanished) and `render`
refuses and names it. A section that exists and is empty is legally zero entries.

## Comparison

An entry's key is a hash of the project name and its normalized title (checkbox, `✅`, `~~`,
`**` removed, spaces collapsed); a repeated key in one week gets `~2`, `~3`. Each project is
compared with the latest snapshot of an **earlier** week that holds it, which need not be the
week before; the output names that week, or says there is nothing to compare with.

| Baseline | This week's list | `state` |
|---|---|---|
| none | open | `listed` (not called new) |
| none | finished | not reported; recorded in the snapshot as `done` |
| some | open; baseline lacks it, or has it `done`/`gone` | `new` |
| some | open; baseline has it open | `ongoing` |
| some | finished; baseline does not have it `done` | `done`, `evidence`: `checkbox`, `checkmark` or `strikethrough` |
| some | finished; baseline has it `done` | not reported; recorded as `done` |
| some | absent; baseline has it open | `gone` (shown as 本週移出清單) |

"Open in the baseline" means `listed`, `new` or `ongoing`. A rewritten title shows as one
`gone` entry plus one the baseline lacks; once the user confirms the pair it is one entry
(`renamed_from`): `new` becomes `ongoing`, `done` stays `done`. A `gone` entry the user
confirms as finished becomes `done` with `evidence: confirmed`. There is no other way to be
done: not vanishing, not the wording of a work_log, not a model's reading. An entry still on
the list is marked finished in `PROJECT.md` (`/exo:project update`), which stays the one
source.

## `gather --json`

```json
{ "week": "2026-W48", "start": "2026-11-23", "end": "2026-11-29", "digest": "…", "warnings": [],
  "projects": [ { "name": "alpha", "state": "ok", "ref": "project/alpha", "baseline": "2026-W47",
      "current": "…", "items": [ { "key": "1a2b3c4d5e", "title": "…", "state": "ongoing",
        "evidence": null, "raw": "- …", "hidden_before": false } ],
      "worklogs": [ { "date": "2026-11-24", "ref": "content/2026-11-24", "path": "…", "progress": "…" } ] } ],
  "existing": null, "suggest_week": null }
```

A failed project also has `note`. A `gone` entry has `raw: null`. `existing` is the input of
the week's snapshot when one is on a branch, for pre-filling a second run.

## `render --input`

```json
{ "digest": "…", "done_confirmed": ["key"], "renamed": [["gone-key", "new-key"]], "hidden": ["key"],
  "notes": { "key": "one sentence (at most 80 characters)" }, "summary": ["1 to 5 highlights"],
  "projects": { "alpha": { "progress": ["…"], "risks": [], "next": ["…"] } } }
```

`digest`, `summary` and `projects` are required; every selected project has a section with
exactly `progress`, `risks` and `next`, lists of one-line strings. There is **no state
field**: whoever writes the narrative cannot touch states. Refused, with nothing written: an
unknown key or item key, a key given twice in the JSON, `done_confirmed` naming an entry that
is not `gone`, a `renamed` pair that is not one `gone` entry and one entry of the same project
that the baseline lacks, an item key used twice across `done_confirmed`, `renamed` and
`hidden`, a note longer than 80 characters or on a key that was renamed away, a highlight
count outside 1–5, a missing or unknown project section.

`hidden` entries are left out of the HTML and the text but recorded in the snapshot, so next
week's comparison is unaffected and `hidden_before` suggests hiding them again.

## Output

| File in `contexts/weekly_reports/` | Content |
|---|---|
| `YYYY-Www.html` | one self-contained page: cover, highlights, one page per project; arrow, Page Up/Down, space, Home and End keys turn pages; prints one page per sheet; opens from `file://` and shows everything when scripts are off |
| `YYYY-Www.md` | the same content as plain text, to paste into mail or chat |
| `YYYY-Www.json` | the snapshot: `format: 1`, `week`, `generated`, per project its `baseline` and every entry's `key`, `title`, `state`, `evidence`, `hidden` (and `renamed_from`), and `input`: the answers and the narrative |

The layout is fixed. Each project page has the progress text, the entry table (state label,
title, note), blockers and risks, and next week. State labels come from the comparison. No
source path is printed, all text is escaped, and the renderer reads no clock: the same input
on the same day gives the same bytes. Files are UTF-8, LF, without BOM (a BOM is accepted on
reading). One file per week, so two weeks never touch the same file. Rendering a week again
overwrites its three files. They are committed by `/exo:content commit` like any other
content, which keeps what the manager was told that week.

## Guards

Checked before anything is written; any of them refuses.

- A weekly snapshot of an **earlier** week that differs in your checkout from what the
  branches hold, including one never committed: `/exo:content commit` it first. `gather`
  refuses too, so an old baseline is never used silently.
- A snapshot that does not parse or whose `format` is unknown: refused by name, never treated
  as no baseline.
- (`render`) An earlier local `content/<date>` that changed the week's files and has not
  landed: `land content <date>` first, or the two branches would conflict when landing.

## Privacy

There is no keyword or identifier filter. The user names the projects, hides entries one by
one and reads the full preview before anything is written.

## Compatibility

Workspace contract stays `1`: `contexts/weekly_reports/` is a new optional directory. No
worktree, background session, shell, `fcntl` or symlink is used; multi-line input goes
through `--input` only; nothing uses the network.

## Known limits

- Done depends on the user keeping the list or answering the question; under-reporting is
  preferred to over-claiming.
- Titles are the identity, so a week with many rewrites asks a few more pairing questions.
- Only local `content/*` branches are read.
- A work_log exists only for days with `/exo:project update` or `/exo:eod`; without one only
  the list states remain.

## Not in v1

Finished todos as "done this week", ROADMAP task ids as stable identity, ROADMAP phase
progress, publishing, sending, slide formats, scheduling, and reminders in `/exo:onboard` or
`/exo:eod`.
