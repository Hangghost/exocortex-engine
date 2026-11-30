# `/exo:eval`

An operation assessment: should this operation be automated, and in what form? It investigates
the side effects (direct, on failure, on whatever depends on it, and whether it can be undone),
weighs a script against an agent instruction, picks a form and, for a new slash command, where
it should live. The outcome is one record in a fixed format. It assesses only: it implements
nothing and creates no branches.

Same plugin as [`/exo:content`](exo-content.md) and [`/exo:discuss`](exo-discuss.md). It is a
plugin skill (`plugins/exo/skills/eval/SKILL.md`), so it is invoked as `/exo:eval`. Claude may
also offer it when you ask things like whether something is worth scripting, whether it should
become a skill or a command, or what side effects it has. It asks first; you can say no and carry
on.

```
/exo:eval [<operation to assess>]
```

For an open design discussion with several dependent decisions, use `/exo:discuss`.

## Where the record goes

The only write happens after you confirm the preview, in two steps:

1. The record is written to the working tree:
   `contexts/thought_review/<YYYY-MM-DD>_<topic>.md`.
2. It is committed with
   `<python> -m exocortex_engine.content commit --only <record> -m "<message>"`, so it goes to
   `content/<today>` like any other content (see `exo-content.md`), the
   `contexts/thought_review/INDEX.md` navigation index is recomputed on that branch, and the
   file stays in your working tree until `land`. `--only` keeps your other uncommitted changes
   out of it.

When `commit` refuses, the refusal is passed on as it is; nothing is written another way. The
executor comes from `.exocortex/instance.toml` and the engine version must match exactly, as for
the other commands. Without them the assessment still works, and the record is printed in the
conversation instead of written.

## Record

| Frontmatter | Value |
|---|---|
| `type` | `eval` |
| `date` | `YYYY-MM-DD` |
| `topic` | one line: what was assessed |
| `l0` | one line: the conclusion, shown in the navigation index |
| `decision` | `script`, `agent-instruction`, `skill`, `docs`, `hybrid` or `none` |

The body has five sections: background, side effects, judgement framework, decision, and next
steps.

If a persona plugin is installed, its axioms that bear on the question (script versus agent,
cost) are consulted as well; without one, the matrix in the skill is used on its own.
