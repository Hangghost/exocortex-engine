#!/usr/bin/env python3
"""ogsm_lint: structure check for a one-page OGSM table (stdlib only, Python 3.10+).

Only what can be decided mechanically is checked: the four sections, the links between G, S
and M, whether numbers and periods are present, and a few wording traps (total revenue as a
goal, an indicator written as a goal, "try harder" strategies). Whether a strategy is any
good is not decided here; every run says so, so a clean result is not read as approval.
Rule IDs match references/rubric.md.

Usage:  ogsm_lint.py <ogsm.md> [--json]
Exit:   0 no ERROR, 1 at least one ERROR, 2 bad arguments or the file cannot be read.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

ERROR = "ERROR"
WARN = "WARN"

NOT_COVERED = [
    "S 是否新、有價值、不容易被照抄（S-8、S-9）",
    "S 是否呼應 O、成本撐不撐得起 G、份量是否足以補上差距（S-7、S-10、S-11）",
    "O 是否寫出對象、價值與首選理由；下層 O 是否對齊上層（O-3～O-5）",
    "G 的數字依據是否合理、能否由 O 推導（G-7、G-8）；M 是否真的量得到進度與效果（M-6～M-8）",
]

COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
# An unfilled template slot. A leading digit, space or "=" means a comparison ("<4 小時").
PLACEHOLDER_RE = re.compile(r"<(?![\s\d=])[^<>\n]{1,60}(?<!\s)>")
SECTION_RE = re.compile(r"^##\s*([OGSM])(?=[\s　]|$)")
ITEM_RE = re.compile(
    r"^\s*[-*]\s*([GSMA])(\d+)\s*"
    r"(?:(?:→|->)\s*([GSgs]\d+(?:\s*[,、，]\s*[GSgs]\d+)*))?"
    r"\s*[:：]\s*(.*)$"
)
HEADER_RE = re.compile(r"^\s*(上層\s*O|層級)\s*[:：]\s*(.*)$")
FIELD_SEP_RE = re.compile(r"\s*[｜|]\s*")
FIELD_RE = re.compile(r"^([^:：]{1,10}?)\s*[:：]\s*(.*)$")
LINK_SPLIT_RE = re.compile(r"\s*[,、，]\s*")

DIGIT_RE = re.compile(
    r"[0-9０-９]|[一二兩三四五六七八九十百千萬億]+\s*(?:萬|億|千|百|成|倍|次|場|家|位|個|公斤|元|%)"
)
PERIOD_RE = re.compile(
    r"\d{4}\s*[-/.]\s*\d{1,2}|\d{1,2}\s*/\s*\d{1,2}|\d{1,2}\s*月|[Qq][1-4]|第?\s*[一二三四1-4]\s*季"
    r"|上半年|下半年|年底|年中|年度|全年|今年|明年|\d{4}\s*年|(?:個月|週|天)內"
)
IMPLICIT_RANGE_RE = re.compile(
    r"[Qq][1-4]|第?\s*[一二三四1-4]\s*季|上半年|下半年|年度|全年|今年|明年"
    r"|\d{4}\s*年(?!\s*\d{1,2}\s*月)|(?:個月|週|天)內"
)
# A range needs a range word or two dates; "digits-digits" would match an ISO date itself.
RANGE_WORD_RE = re.compile(r"[~～〜]|至|到")
DATE_RE = re.compile(r"\d{4}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,2}|\d{1,2}\s*/\s*\d{1,2}|\d{1,2}\s*月\s*\d{1,2}\s*[日號]?")
ACTION_TIME_RE = re.compile(PERIOD_RE.pattern + r"|每\s*(?:週|月|天|日)|週[一二三四五六日]|\d{1,2}:\d{2}")
REVENUE_RE = re.compile(r"營收|營業額|業績")
REVENUE_QUALIFIER_RE = re.compile(
    r"新客|新產品|新品|新市場|新通路|指標性?客戶|重點客戶|大客戶|產品線|品項|區域|通路|海外|來自"
)
INDICATOR_GOAL_RE = re.compile(r"^(?:維持|保持|確保)|(?:維持|保持).{0,12}\d")
EFFORT_RE = re.compile(r"^(?:加強|強化|持續|努力|積極|全力|擴大|增加)|更多|加倍|全力")

FIELD_ALIASES = {
    "期間": "期間", "時間區段": "期間",
    "基準": "基準", "現況": "基準",
    "目標": "目標",
    "承接": "承接",
    "為何選": "為何選", "為什麼選": "為何選", "理由": "為何選",
    "捨棄": "捨棄", "不做": "捨棄", "沒選": "捨棄",
    "誰": "誰", "負責人": "誰", "owner": "誰",
    "何時": "何時", "時間": "何時", "期限": "何時", "deadline": "何時",
    "頻率": "頻率",
}
EXPECTED_SECTION = {"G": "G", "S": "S", "M": "M", "A": "M"}


@dataclass
class Finding:
    rule: str
    severity: str
    target: str
    message: str
    line: int | None = None


@dataclass
class Item:
    kind: str
    id: str
    links: list[str]
    main: str
    fields: dict[str, str]
    section: str | None
    line: int

    @property
    def full_text(self) -> str:
        return " ".join([self.main, *self.fields.values()])


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)

    def add(self, rule: str, severity: str, target: str, message: str, line: int | None = None) -> None:
        self.findings.append(Finding(rule, severity, target, message, line))

    def count(self, severity: str) -> int:
        return sum(1 for f in self.findings if f.severity == severity)


def _parse_item(match: re.Match[str], section: str | None, lineno: int) -> Item:
    kind, num, links_raw, rest = match.groups()
    links = [link.upper() for link in LINK_SPLIT_RE.split(links_raw.strip())] if links_raw else []
    parts = FIELD_SEP_RE.split(rest.strip())
    main_parts, fields = [parts[0]], {}
    for part in parts[1:]:
        fm = FIELD_RE.match(part)
        key = FIELD_ALIASES.get(fm.group(1).strip()) if fm else None
        if key:
            fields[key] = fm.group(2).strip()
        else:
            main_parts.append(part)
    return Item(kind, f"{kind}{num}", links, " ".join(main_parts).strip(), fields, section, lineno)


def lint(text: str) -> Result:
    res = Result()
    # Comments are blanked line by line so the reported line numbers stay true.
    body = COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)

    sections: dict[str, list[str]] = {}
    headers: dict[str, str] = {}
    items: list[Item] = []
    current: str | None = None
    for lineno, line in enumerate(body.splitlines(), 1):
        if PLACEHOLDER_RE.search(line):
            res.add("STRUCT-3", ERROR, f"第 {lineno} 行", "還有未填的模板佔位符 <…>", lineno)
        sm = SECTION_RE.match(line)
        if sm:
            current = sm.group(1)
            sections.setdefault(current, [])
            continue
        if line.startswith("#"):
            if re.match(r"^#\s", line):
                current = None
            continue
        hm = HEADER_RE.match(line)
        if hm and current is None:
            headers[re.sub(r"\s", "", hm.group(1))] = hm.group(2).strip()
            continue
        im = ITEM_RE.match(line)
        if im:
            items.append(_parse_item(im, current, lineno))
            continue
        if current is not None and line.strip():
            sections[current].append(line.strip())

    for letter in "OGSM":
        if letter not in sections:
            res.add("STRUCT-1", ERROR, letter, f"缺少「## {letter}」區段")

    seen: set[str] = set()
    for it in items:
        if it.id in seen:
            res.add("STRUCT-4", ERROR, it.id, "條目 ID 重複", it.line)
        seen.add(it.id)
        if it.section is not None and it.section != EXPECTED_SECTION[it.kind]:
            res.add("STRUCT-2", WARN, it.id, f"{it.id} 放在 {it.section} 區段，應放在 {EXPECTED_SECTION[it.kind]}", it.line)

    by_kind = {k: [it for it in items if it.kind == k] for k in "GSMA"}
    g_ids = {it.id for it in by_kind["G"]}
    s_ids = {it.id for it in by_kind["S"]}

    # O
    o_text = " ".join(sections.get("O", []))
    if "O" in sections and not o_text:
        res.add("O-1", ERROR, "O", "O 是空的")
    if o_text and re.search(r"\d+(?:\.\d+)?\s*(?:%|萬|億|元|倍)", o_text):
        res.add("O-2", WARN, "O", "O 出現數字目標；O 寫目的與樣貌，數字屬於 G")

    # G
    if not by_kind["G"]:
        res.add("G-1", ERROR, "G", "沒有任何 G 條目（格式：- G1: …）")
    for g in by_kind["G"]:
        full = g.full_text
        # Periods are removed before looking for an amount: the year in "期間: 2027 年" is not
        # a target. Full dates go first, or "2027-06-30" would leave "-30" behind.
        amount_text = " ".join(v for k, v in [("", g.main), *g.fields.items()] if k != "期間")
        if not DIGIT_RE.search(PERIOD_RE.sub(" ", DATE_RE.sub(" ", amount_text))):
            res.add("G-2", ERROR, g.id, "目標沒有數字：做到多少算達成？", g.line)
        if not PERIOD_RE.search(full):
            res.add("G-3", ERROR, g.id, "目標沒有時間：什麼時候之前？", g.line)
        elif not (RANGE_WORD_RE.search(full) or len(DATE_RE.findall(full)) >= 2 or IMPLICIT_RANGE_RE.search(full)):
            res.add("G-4", WARN, g.id, "時間看起來是單一截止點，建議寫成區段（從哪天到哪天）", g.line)
        if REVENUE_RE.search(full) and not REVENUE_QUALIFIER_RE.search(full):
            res.add("G-5", WARN, g.id, "營收／業績沒有限定是哪一塊；總營收會隨市場成長，看不出策略效果", g.line)
        if INDICATOR_GOAL_RE.search(g.main):
            res.add("G-6", WARN, g.id, "像是把指標寫成目標；維持這個數字是為了拿到什麼成果？", g.line)
    if headers.get("上層O") and by_kind["G"] and not any("承接" in g.fields for g in by_kind["G"]):
        res.add("C-1", WARN, "G", "有上層 O，但沒有任何 G 標示「承接: 上層 G#」")

    # S
    covered_g: set[str] = set()
    for s in by_kind["S"]:
        if not s.links:
            res.add("S-1", ERROR, s.id, "策略沒標示承接哪個 G（寫成 S1 → G1: …）", s.line)
        for link in s.links:
            if link not in g_ids:
                res.add("S-2", ERROR, s.id, f"承接的 {link} 不存在", s.line)
            else:
                covered_g.add(link)
        if "為何選" not in s.fields and "捨棄" not in s.fields:
            res.add("S-4", WARN, s.id, "沒寫為何選或捨棄了什麼；策略是選擇，不是清單", s.line)
        if EFFORT_RE.search(s.main):
            res.add("S-6", WARN, s.id, "措辭像是舊做法加量", s.line)
    for gid in sorted(g_ids - covered_g):
        res.add("S-3", ERROR, gid, "沒有任何 S 支撐這個目標")
    if len(by_kind["S"]) > 5:
        res.add("S-5", WARN, "S", f"S 有 {len(by_kind['S'])} 條；超過 5 條通常代表沒有做選擇")

    # M / A
    measures = by_kind["M"] + by_kind["A"]
    if not measures:
        res.add("M-1", ERROR, "M", "沒有任何指標（- M1 → S1: …）或行動計畫（- A1 → S1: …）")
    covered_s: set[str] = set()
    for m in measures:
        if not m.links:
            res.add("M-2", ERROR, m.id, "沒標示檢核哪個 S（寫成 M1 → S1: …）", m.line)
        for link in m.links:
            if link not in s_ids:
                res.add("M-2", ERROR, m.id, f"檢核的 {link} 不存在", m.line)
            else:
                covered_s.add(link)
        if m.kind == "M" and not DIGIT_RE.search(m.full_text):
            res.add("M-4", WARN, m.id, "指標沒有數字：看到多少代表有效？", m.line)
        if m.kind == "A":
            if "誰" not in m.fields:
                res.add("M-5", ERROR, m.id, "行動計畫沒寫負責人（誰: …）", m.line)
            if "何時" not in m.fields and not ACTION_TIME_RE.search(m.full_text):
                res.add("M-5", ERROR, m.id, "行動計畫沒寫時間（何時: …）", m.line)
    for sid in sorted(s_ids - covered_s):
        res.add("M-3", ERROR, sid, "這條策略沒有任何檢核：怎麼知道它有效？")

    return res


def _render_text(path: str, res: Result) -> str:
    out = [f"ogsm_lint: {path}"]
    order = {ERROR: 0, WARN: 1}
    for f in sorted(res.findings, key=lambda f: (order[f.severity], f.line or 0)):
        loc = f"（第 {f.line} 行）" if f.line else ""
        out.append(f"  {f.severity:<5} {f.rule:<8} {f.target:<6} {f.message}{loc}")
    if not res.findings:
        out.append("  結構檢查無問題。")
    out.append(f"摘要：ERROR {res.count(ERROR)}｜WARN {res.count(WARN)}")
    out.append("")
    out.append("⚠ 語意檢查未涵蓋（結構通過不代表這份 OGSM 沒問題），請依 references/rubric.md 判斷：")
    out.extend(f"  - {item}" for item in NOT_COVERED)
    return "\n".join(out)


def _utf8_streams() -> None:
    # A Windows console code page cannot encode the report; always write UTF-8.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    parser = argparse.ArgumentParser(description="OGSM 一頁表結構檢查")
    parser.add_argument("path", help="依 assets/ogsm-template.md 格式撰寫的 OGSM markdown（UTF-8）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON")
    args = parser.parse_args(argv)

    try:
        # utf-8-sig: Windows editors may prepend a BOM, which would hide the first line.
        text = Path(args.path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        print(f"ogsm_lint: 讀不到檔案（需要 UTF-8）：{exc}", file=sys.stderr)
        return 2

    res = lint(text)
    if args.json:
        payload = {
            "path": args.path,
            "findings": [asdict(f) for f in res.findings],
            "summary": {"error": res.count(ERROR), "warn": res.count(WARN)},
            "not_covered": NOT_COVERED,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_render_text(args.path, res))
    return 1 if res.count(ERROR) else 0


if __name__ == "__main__":
    sys.exit(main())
