"""/exo:eval: its only write is ``content commit --only <record>``; the skill prose stays
self-contained for a public repository. Synthetic workspaces only, no network."""
from __future__ import annotations

import re
import unittest

from _workspace import ROOT
from exocortex_engine import contexts_index, yaml_subset
from test_content_cli import CREF, DAY, ContentCase

SKILL = ROOT / "plugins/exo/skills/eval/SKILL.md"
NEW = f"contexts/thought_review/{DAY}_synthetic-operation.md"
T_INDEX = "contexts/thought_review/INDEX.md"


def skill_text() -> str:
    return SKILL.read_text(encoding="utf-8")


def template() -> str:
    return re.search(r"```markdown\n(---\n.*?)```", skill_text(), re.S).group(1)


def decision_values() -> list[str]:
    return re.search(r"^decision: <([^<>]+)>$", template(), re.M).group(1).split("|")


def record_from_template(topic: str, l0: str, decision: str = "script") -> str:
    """The record template in SKILL.md with its placeholders replaced."""
    text = template().replace("date: YYYY-MM-DD", f"date: {DAY}", 1)
    text = re.sub(r"^topic: .*$", lambda _: f"topic: {topic}", text, count=1, flags=re.M)
    text = re.sub(r"^l0: .*$", lambda _: f"l0: {l0}", text, count=1, flags=re.M)
    text = re.sub(r"^decision: .*$", f"decision: {decision}", text, count=1, flags=re.M)
    return re.sub(r"<[^<>\n]+>", "synthetic", text)


class RecordWrite(ContentCase):
    def test_template_record_is_committed_with_only(self):
        rec = record_from_template("synthetic operation", "script the synthetic operation")
        self.write(NEW, rec)
        self.write("inbox/unrelated.md", "not part of the evaluation\n")
        before = self.read_bytes(NEW)
        p = self.ok("commit", "--only", NEW, "-m", "docs: add eval record on synthetic operation")
        self.assertEqual(p.first, "result: ok", p.stdout)
        self.assertEqual(self.show(CREF, NEW), rec)
        self.assertIn("script the synthetic operation", self.show(CREF, T_INDEX) or "")
        self.assertIsNone(self.show(CREF, "inbox/unrelated.md"), "--only must leave other changes out")
        self.assertEqual(self.read_bytes(NEW), before, "the working tree is not changed")
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD").strip(), "main")
        self.assertEqual(self.rev(f"refs/heads/{CREF}"), self.rev(CREF, self.remote))


class RecordFrontmatter(unittest.TestCase):
    def test_every_decision_value_reads_back(self):
        for value in decision_values():
            with self.subTest(decision=value):
                rec = record_from_template("synthetic operation", "a conclusion", value)
                raw = contexts_index.parse_frontmatter_text(rec)["decision"]
                self.assertEqual(yaml_subset.resolve(raw), value)
                entry = contexts_index.entry("record.md", rec)
                self.assertEqual((entry.type, entry.date, entry.l0), ("eval", DAY, "a conclusion"))

    def test_quoting_rule_keeps_colon_and_hash_in_l0(self):
        l0 = "docs only: see note #2"
        quoted = record_from_template('"synthetic: operation"', f'"{l0}"')
        self.assertEqual(contexts_index.entry("record.md", quoted).l0, l0)
        # Why the prose asks for quotes: unquoted, the same text is not read back.
        unquoted = record_from_template("synthetic operation", l0)
        self.assertNotEqual(contexts_index.entry("record.md", unquoted).l0, l0)


class SkillProse(unittest.TestCase):
    """What would make the prose wrong in a public engine, checked mechanically."""

    def test_only_engine_commands_are_named(self):
        text = skill_text()
        plugin = ROOT / "plugins/exo"
        known = {p.stem for p in (plugin / "commands").glob("*.md")} | {
            p.parent.name for p in (plugin / "skills").glob("*/SKILL.md")}
        named = set(re.findall(r"/exo:([a-z-]+)", text))
        self.assertTrue(named <= known, f"unknown /exo: commands {sorted(named - known)}")
        # Backticked mentions count too.
        others = re.findall(r"(?<![\w./])/(?!exo:)[a-z]+:[a-z-]+", text)
        self.assertEqual(others, [], "slash commands outside this plugin")

    def test_no_environment_specific_paths_or_ids(self):
        text = skill_text()
        for pat in (r"\$EXO\b", r"EXOCORTEX_ROOT", r"~/", r"\binfra/", r"\bperiodic_jobs\b", r"personal-skills",
                    r"\bopenspec\b", r"MANIFEST", r"\bobserver\b", r"create-skill", r"\b(?:ctx|opsx|think):",
                    r"commit_record", r"content_commit", r"\b[atvm]\d{2}\b", r"\$CLAUDE_JOB_DIR"):
            self.assertIsNone(re.search(pat, text), pat)

    def test_the_write_is_content_commit_with_only(self):
        text = skill_text()
        calls = re.findall(r"`EXO (commit[^`]*)`", text)
        self.assertTrue(calls)
        for call in calls:
            self.assertIn("--only", call)
        self.assertIn(".exocortex/instance.toml", text)
        self.assertRegex(text, r"(?m)^description: ")

    def test_decision_table_matches_the_template(self):
        table = re.findall(r"^\| \*\*[^|]+\*\* \| `([a-z-]+)` \|", skill_text(), re.M)
        self.assertEqual(table, decision_values())


if __name__ == "__main__":
    unittest.main()
