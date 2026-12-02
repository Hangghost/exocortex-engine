"""ogsm_lint, the structure check shipped with the ogsm-coach skill (synthetic tables only)."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _workspace import ROOT

SKILL = ROOT / "plugins/exo-methods/skills/ogsm-coach"
SCRIPT = SKILL / "scripts/ogsm_lint.py"
VALID = SKILL / "assets/sample-valid.md"
BROKEN = SKILL / "assets/sample-errors.md"
TEMPLATE = SKILL / "assets/ogsm-template.md"


def load_lint():
    spec = importlib.util.spec_from_file_location("ogsm_lint", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    # Keep __pycache__ out of the plugin directory.
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


ogsm_lint = load_lint()


def table(g: str = "- G1: 新客戶營收 500 萬 ｜ 期間: 2027-01-01~2027-06-30",
          s: str = "- S1 → G1: 經銷夥伴共售 ｜ 為何選: 補業務人力缺口",
          m: str = "- M1 → S1: 共售案件數 ｜ 目標: 12 件",
          o: str = "成為首選。",
          header: str = "") -> str:
    return f"# OGSM｜測試\n{header}\n## O 最終目的\n{o}\n\n## G 具體目標\n{g}\n\n## S 策略方法\n{s}\n\n## M 檢核\n{m}\n"


def found(text: str, severity: str | None = None) -> set[tuple[str, str]]:
    findings = ogsm_lint.lint(text).findings
    return {(f.rule, f.target) for f in findings if severity is None or f.severity == severity}


def rules(text: str) -> set[str]:
    return {rule for rule, _ in found(text)}


class ShippedFiles(unittest.TestCase):
    def test_valid_sample_has_no_findings(self):
        self.assertEqual(found(VALID.read_text(encoding="utf-8")), set())

    def test_broken_sample_reports_exactly_its_defects(self):
        text = BROKEN.read_text(encoding="utf-8")
        strategies = ("S1", "S2", "S3")
        errors = {("G-3", "G1"), ("S-3", "G1"), ("S-3", "G2"), ("M-2", "M1")}
        errors |= {(rule, sid) for rule in ("S-1", "M-3") for sid in strategies}
        warnings = {("G-5", "G2"), ("S-6", "S1"), ("S-6", "S2"), ("M-4", "M1")}
        warnings |= {("S-4", sid) for sid in strategies}
        self.assertEqual(found(text, ogsm_lint.ERROR), errors)
        self.assertEqual(found(text, ogsm_lint.WARN), warnings)

    def test_unfilled_template_is_rejected(self):
        self.assertIn(("STRUCT-3", "第 1 行"), found(TEMPLATE.read_text(encoding="utf-8"), ogsm_lint.ERROR))

    def test_every_rule_the_script_can_report_is_in_the_rubric(self):
        reported = set(re.findall(r'res\.add\("([A-Z]+-\d+)"', SCRIPT.read_text(encoding="utf-8")))
        rubric = (SKILL / "references/rubric.md").read_text(encoding="utf-8")
        scripted = set(re.findall(r"^\| ([A-Z]+-\d+) \| 🤖", rubric, re.M))
        self.assertEqual(reported, scripted)


class SkillInstructions(unittest.TestCase):
    def test_a_missing_interpreter_skips_only_the_structure_check(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        section = text.split("## 結構檢查腳本", 1)[1].split("\n## ", 1)[0]
        self.assertIn("未跑結構檢查", section)
        self.assertIn("其餘照做", section)
        self.assertIn("不要猜路徑", section)
        self.assertNotIn("**停下**", section)


class Rules(unittest.TestCase):
    def test_minimal_table_is_clean(self):
        self.assertEqual(found(table()), set())

    def test_structure_rules(self):
        self.assertIn(("STRUCT-1", "M"), found(table().replace("## M 檢核", "## 其他")))
        self.assertIn(("STRUCT-2", "M1"), found(table(s="- M1 → S1: 件數 ｜ 目標: 1 件")))
        duplicate = "- S1 → G1: 共售 ｜ 為何選: 補人力\n- S1 → G1: 聯名 ｜ 為何選: 補聲量"
        self.assertIn(("STRUCT-4", "S1"), found(table(s=duplicate)))

    def test_empty_sections(self):
        self.assertIn("O-1", rules(table(o="")))
        self.assertIn("G-1", rules(table(g="")))
        self.assertIn("M-1", rules(table(m="")))

    def test_numbers_in_objective_warn(self):
        self.assertIn("O-2", rules(table(o="三年內營收破 1 億。")))

    def test_goal_without_number_or_period_is_an_error(self):
        self.assertIn(("G-2", "G1"), found(table(g="- G1: 提升品牌知名度 ｜ 期間: 2027 年"), ogsm_lint.ERROR))
        self.assertIn(("G-3", "G1"), found(table(g="- G1: 新客戶 30 家"), ogsm_lint.ERROR))

    def test_a_date_in_the_goal_text_is_not_an_amount(self):
        goal = "- G1: 2027-06-30 前完成官網改版 ｜ 期間: 2027-01-01~2027-06-30"
        self.assertIn(("G-2", "G1"), found(table(g=goal), ogsm_lint.ERROR))

    def test_single_deadline_warns_about_the_range(self):
        self.assertIn(("G-4", "G1"), found(table(g="- G1: 新客戶 30 家 ｜ 期間: 2027-09-30")))

    def test_revenue_needs_a_segment(self):
        self.assertIn("G-5", rules(table(g="- G1: 營收 900 萬 ｜ 期間: 2027 年")))
        self.assertNotIn("G-5", rules(table(g="- G1: 重點客戶營收 900 萬 ｜ 期間: 2027 年")))

    def test_indicator_written_as_goal_warns(self):
        goal = "- G1: 維持準時出貨率 99% ｜ 期間: 2027-01-01~2027-12-31"
        self.assertIn(("G-6", "G1"), found(table(g=goal)))

    def test_cascade_without_inheritance_warns(self):
        header = "上層 O: 讓更多學校用得起教具。"
        self.assertIn(("C-1", "G"), found(table(header=header)))
        goal = "- G1: 新客戶 30 家 ｜ 期間: 2027 年 ｜ 承接: 上層 G2"
        self.assertNotIn("C-1", rules(table(g=goal, header=header)))

    def test_link_to_a_missing_or_wrong_item_is_an_error(self):
        broken = found(table(s="- S1 → G9: 經銷夥伴共售 ｜ 為何選: 補人力"), ogsm_lint.ERROR)
        self.assertLessEqual({("S-2", "S1"), ("S-3", "G1")}, broken)
        self.assertIn(("M-2", "M1"), found(table(m="- M1 → G1: 件數 ｜ 目標: 1 件")))

    def test_more_than_five_strategies_warn(self):
        strategies = "\n".join(f"- S{n} → G1: 方案 {n} ｜ 為何選: 理由" for n in range(1, 7))
        self.assertIn(("S-5", "S"), found(table(s=strategies)))

    def test_effort_wording_warns(self):
        self.assertIn(("S-6", "S1"), found(table(s="- S1 → G1: 加強拜訪客戶 ｜ 為何選: 以前有效")))

    def test_action_needs_an_owner_and_a_time(self):
        res = ogsm_lint.lint(table(m="- A1 → S1: 拜訪經銷夥伴"))
        self.assertEqual([f.rule for f in res.findings], ["M-5", "M-5"])

    def test_comparison_signs_are_not_template_slots(self):
        metric = "- M1 → S1: 回覆時間 <4 小時、滿意度 >90% ｜ 目標: <= 4 且 > 90"
        self.assertEqual(found(table(m=metric)), set())
        self.assertIn("STRUCT-3", rules(table(m="- M1 → S1: <指標> ｜ 目標: 3 件")))


class CommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ogsm lint ")  # a space in the path
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_script(self, *args: object, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            capture_output=True, encoding="utf-8", env={**os.environ, **env}, check=False,
        )

    def test_valid_and_broken_inputs_exit_differently(self):
        ok = self.run_script(VALID)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("語意檢查未涵蓋", ok.stdout)
        self.assertEqual(self.run_script(BROKEN).returncode, 1)

    def test_unreadable_input_exits_two(self):
        self.assertEqual(self.run_script(self.tmp / "missing.md").returncode, 2)
        legacy = self.tmp / "big5.md"
        legacy.write_bytes(table().encode("big5"))
        proc = self.run_script(legacy)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("UTF-8", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_a_byte_order_mark_is_accepted(self):
        path = self.tmp / "bom.md"
        path.write_text(table(o="").replace("# OGSM｜測試\n\n", ""), encoding="utf-8-sig")
        proc = self.run_script(path, "--json")
        self.assertEqual([f["rule"] for f in json.loads(proc.stdout)["findings"]], ["O-1"])

    def test_output_is_utf8_on_a_legacy_console_code_page(self):
        proc = self.run_script(VALID, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("結構檢查無問題", proc.stdout)

    def test_json_output(self):
        payload = json.loads(self.run_script(VALID, "--json").stdout)
        self.assertEqual(payload["summary"], {"error": 0, "warn": 0})
        self.assertTrue(payload["not_covered"])


if __name__ == "__main__":
    unittest.main()
