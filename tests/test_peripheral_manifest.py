"""Structure shared by the peripheral plugins: marketplace entry, plugin.json, interpreter
option and what their skill directories may contain. They are independent of the engine, so
nothing here compares with the version in pyproject.toml."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from _workspace import ROOT

ENGINE_PLUGINS = ("exo",)
# A new peripheral plugin is added here; test_every_plugin_is_classified fails until it is.
PERIPHERAL = ("exo-docs", "exo-git", "exo-methods")

SEMVER = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?")
# Searched as bytes in every file of a skill directory, so binary assets need no decoding.
FORBIDDEN = ("uv run", "~/.claude/skills", "readlink", "需要的引擎版本")
ENGINE_USE = re.compile(rb"(?:\bimport|\bfrom|\s-m)[ \t]+exocortex_engine\b")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def manifest_problems(root: Path, name: str) -> list[str]:
    """What is wrong with one plugin's manifest and marketplace entry; empty when nothing is."""
    plugin = root / "plugins" / name
    manifest_path = plugin / ".claude-plugin/plugin.json"
    if not manifest_path.is_file():
        return [f"{name}: no .claude-plugin/plugin.json"]
    manifest = read_json(manifest_path)
    market = read_json(root / ".claude-plugin/marketplace.json")
    entries = [p for p in market["plugins"] if p.get("name") == name]
    problems = []
    if manifest.get("name") != name:
        problems.append("plugin.json name differs from the directory name")
    if not SEMVER.fullmatch(str(manifest.get("version", ""))):
        problems.append("plugin.json version is not semver")
    if not manifest.get("description") or not manifest.get("author"):
        problems.append("plugin.json needs a description and an author")
    if manifest.get("license") != "Apache-2.0":
        problems.append("plugin.json license is not Apache-2.0")
    python = manifest.get("userConfig", {}).get("python", {})
    if python.get("type") != "file" or not python.get("title") or not python.get("description"):
        problems.append("userConfig.python needs type 'file', a title and a description")
    if not (plugin / "README.md").is_file():
        problems.append("no README.md")
    if len(entries) != 1:
        problems.append(f"{len(entries)} marketplace entries with this name, expected 1")
    for entry in entries:
        if entry.get("source") != f"./plugins/{name}":
            problems.append("marketplace source does not point at the plugin directory")
        # The version lives in plugin.json only; a second copy here would drift from it.
        if "version" in entry:
            problems.append("marketplace entry must not set a version")
        if not entry.get("description") or entry.get("license") != "Apache-2.0":
            problems.append("marketplace entry needs a description and license Apache-2.0")
    return [f"{name}: {p}" for p in problems]


def skill_dirs(root: Path, name: str) -> list[Path]:
    skills = root / "plugins" / name / "skills"
    if not skills.is_dir():
        return []
    return sorted(d for d in skills.iterdir() if d.is_dir() and d.name != "__pycache__")


def skill_problems(skill: Path) -> list[str]:
    """What one skill directory is missing or must not contain; empty when nothing is."""
    problems = [] if (skill / "SKILL.md").is_file() else ["no SKILL.md"]
    for path in sorted(skill.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        data = path.read_bytes()
        found = [text for text in FORBIDDEN if text.encode("utf-8") in data]
        if ENGINE_USE.search(data):
            found.append("a use of exocortex_engine")
        rel = path.relative_to(skill).as_posix()
        problems += [f"{rel} contains {text}" for text in found]
    return [f"{skill.parent.parent.name}/{skill.name}: {p}" for p in problems]


class PeripheralManifests(unittest.TestCase):
    def test_every_plugin_is_classified(self):
        expected = sorted(ENGINE_PLUGINS + PERIPHERAL)
        directories = sorted(d.name for d in (ROOT / "plugins").iterdir() if d.is_dir())
        self.assertEqual(directories, expected, "directories under plugins/")
        market = read_json(ROOT / ".claude-plugin/marketplace.json")
        self.assertEqual(sorted(p["name"] for p in market["plugins"]), expected, "marketplace plugins")

    def test_manifests_and_marketplace_entries_agree(self):
        for name in PERIPHERAL:
            with self.subTest(plugin=name):
                self.assertEqual(manifest_problems(ROOT, name), [])


class PeripheralSkills(unittest.TestCase):
    def test_skill_directories_follow_the_rules(self):
        # A plugin without a skill is neither built nor listed in the marketplace.
        for name in PERIPHERAL:
            with self.subTest(plugin=name):
                self.assertTrue(skill_dirs(ROOT, name), f"{name} has no skill")
        skills = [skill for name in PERIPHERAL for skill in skill_dirs(ROOT, name)]
        for skill in skills:
            with self.subTest(skill=skill.relative_to(ROOT).as_posix()):
                self.assertEqual(skill_problems(skill), [])


class ChecksCatchViolations(unittest.TestCase):
    """The checks run against synthetic trees, so each rule is shown to fire."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = {
            "name": "sample-tools", "version": "0.1.0", "description": "Sample", "license": "Apache-2.0",
            "author": {"name": "Sample"},
            "userConfig": {"python": {"type": "file", "title": "Python", "description": "Path"}},
        }
        self.entry = {
            "name": "sample-tools", "source": "./plugins/sample-tools",
            "description": "Sample", "license": "Apache-2.0",
        }
        self.write("plugins/sample-tools/README.md", "# sample\n")

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def problems(self) -> list[str]:
        self.write("plugins/sample-tools/.claude-plugin/plugin.json", json.dumps(self.manifest))
        self.write(".claude-plugin/marketplace.json", json.dumps({"plugins": [self.entry]}))
        return manifest_problems(self.root, "sample-tools")

    def test_a_correct_manifest_has_no_problems(self):
        self.assertEqual(self.problems(), [])

    def test_each_manifest_rule_is_reported(self):
        cases = [
            (self.manifest, "name", "other", "differs from the directory name"),
            (self.manifest, "version", "1.0", "not semver"),
            (self.manifest, "userConfig", {}, "userConfig.python"),
            (self.entry, "version", "0.1.0", "must not set a version"),
            (self.entry, "source", "./plugins/other", "does not point at"),
            (self.entry, "name", "other", "0 marketplace entries"),
        ]
        for target, key, value, expected in cases:
            with self.subTest(key=key, value=value):
                before = dict(target)
                target[key] = value
                self.assertIn(expected, "\n".join(self.problems()))
                target.clear()
                target.update(before)

    def test_a_clean_skill_directory_has_no_problems(self):
        self.write("plugins/sample-tools/skills/sample/SKILL.md", "Mentions exocortex_engine only.\n")
        self.write("plugins/sample-tools/skills/sample/__pycache__/x.pyc", "readlink")
        [skill] = skill_dirs(self.root, "sample-tools")
        self.assertEqual(skill_problems(skill), [])

    def test_a_missing_skill_md_is_reported(self):
        self.write("plugins/sample-tools/skills/sample/notes.md", "text\n")
        [skill] = skill_dirs(self.root, "sample-tools")
        self.assertEqual(skill_problems(skill), ["sample-tools/sample: no SKILL.md"])

    def test_forbidden_text_is_reported_in_nested_files(self):
        self.write("plugins/sample-tools/skills/sample/SKILL.md", "text\n")
        [skill] = skill_dirs(self.root, "sample-tools")
        engine = ["import exocortex_engine", "from exocortex_engine import x", "python -m exocortex_engine.day"]
        for text in (*FORBIDDEN, *engine):
            with self.subTest(text=text):
                self.write("plugins/sample-tools/skills/sample/scripts/run.py", f"# {text}\n")
                [problem] = skill_problems(skill)
                self.assertIn("scripts/run.py contains", problem)


if __name__ == "__main__":
    unittest.main()
