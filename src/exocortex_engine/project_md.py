"""``projects/<name>/PROJECT.md``: frontmatter plus ``## `` sections located by title.

Parsing is deliberately narrow (no YAML library): frontmatter is ``key: value``
lines between ``---`` fences; sections are split at lines starting with ``## ``
outside fenced code blocks. Unknown keys and unknown sections are kept verbatim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .index_md import STATUSES

PLACEHOLDER = "<!-- 待填入 -->"

SEC_GOAL = "目標 / 動機"
SEC_CURRENT = "現況"
SEC_NEXT = "下一步"
SEC_DECISIONS = "關鍵決策（已定案，不再討論）"
SEC_MATERIALS = "材料地圖"
SEC_SOURCES = "資料來源"
SEC_ENV = "環境"

#: Order used by the template for a new project.
SECTIONS = (SEC_GOAL, SEC_CURRENT, SEC_NEXT, SEC_DECISIONS, SEC_MATERIALS, SEC_SOURCES, SEC_ENV)
#: Sections an update must keep. The rest are optional so that older files stay valid.
REQUIRED_SECTIONS = (SEC_GOAL, SEC_CURRENT, SEC_NEXT)
L0_MAX = 120

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def project_path(name: str) -> str:
    return f"projects/{name}/PROJECT.md"


@dataclass
class Frontmatter:
    raw: list[str]  # lines between the fences, endings kept
    start: int  # line index of the first line after the opening fence
    end: int  # line index of the closing fence

    def get(self, key: str) -> Optional[str]:
        for line in self.raw:
            k, sep, v = line.partition(":")
            if sep and k.strip() == key and not line[:1].isspace():
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                    v = v[1:-1]
                return v
        return None


def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def frontmatter(text: str) -> Optional[Frontmatter]:
    lines = _lines(text)
    if not lines or lines[0].rstrip("\r\n").lstrip("﻿") != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r\n") == "---":
            return Frontmatter(lines[1:i], 1, i)
    return None


def set_frontmatter(text: str, key: str, value: str) -> str:
    """Set ``key`` in the frontmatter, keeping every other line as it is."""
    fm = frontmatter(text)
    if fm is None:
        raise ValueError("no frontmatter")
    lines = _lines(text)
    nl = "\r\n" if lines[0].endswith("\r\n") else "\n"
    for i in range(fm.start, fm.end):
        k, sep, _ = lines[i].partition(":")
        if sep and k.strip() == key and not lines[i][:1].isspace():
            ending = lines[i][len(lines[i].rstrip("\r\n")):] or nl
            lines[i] = f"{key}: {value}{ending}"
            return "".join(lines)
    lines.insert(fm.end, f"{key}: {value}{nl}")
    return "".join(lines)


def sections(text: str) -> list[tuple[str, str]]:
    """``[(title, body)]`` for every ``## `` section; body excludes the heading line."""
    lines = _lines(text)
    fm = frontmatter(text)
    start = fm.end + 1 if fm else 0
    out: list[tuple[str, list[str]]] = []
    in_fence = False
    for line in lines[start:]:
        if _FENCE.match(line):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            out.append((line[3:].strip(), []))
        elif out:
            out[-1][1].append(line)
    return [(t, "".join(b)) for t, b in out]


def section(text: str, title: str) -> Optional[str]:
    for t, body in sections(text):
        if t == title:
            return body
    return None


def is_empty(body: Optional[str]) -> bool:
    if body is None:
        return True
    return body.replace(PLACEHOLDER, "").strip() == ""


# ---- ## 下一步 ----------------------------------------------------------------------
#
# One parser for every reader of the section (``/exo:next``, ``board``, ``/exo:report
# weekly``), so that they agree on what an entry is and when it is finished.

_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.*)$")
_BOX = re.compile(r"^\[([ xX])\]\s*")
_BLOCK_FENCE = re.compile(r"^(```|~~~)")
_COMMENT = re.compile(r"<!--.*?-->", re.S)
#: Struck from end to end; a ✅, a parenthesised note or a full stop may follow.
_ALL_STRUCK = re.compile(r"^~~((?:(?!~~).)+)~~(?:\s*(?:✅️?|\([^()]*\)|（[^（）]*）|[。.]))*$")
TITLE_MAX = 120


def unwrap_bold(text: str) -> str:
    """``text`` without emphasis markers wrapped around it."""
    return re.sub(r"^(?:\*\*|__)+|(?:\*\*|__)+$", "", text).strip()


def struck_text(text: str) -> Optional[str]:
    """What an entry struck from end to end says, without the strike and what follows."""
    m = _ALL_STRUCK.match(unwrap_bold(text))
    return m.group(1) if m else None


def _closed(text: str, box: Optional[str]) -> Optional[str]:
    """How an entry is marked as finished, or None while it is open.

    ``checkbox`` (``[x]``), ``checkmark`` (starts with ✅), ``strikethrough`` (struck
    from end to end) and ``partial-strikethrough`` (starts with ``~~`` but goes on:
    not listed as open, and not evidence that it was done either)."""
    if box and box in "xX":
        return "checkbox"
    bare = unwrap_bold(text)
    if bare.startswith("✅"):
        return "checkmark"
    if bare.startswith("~~"):
        return "strikethrough" if _ALL_STRUCK.match(bare) else "partial-strikethrough"
    return None


def _read_line(line: str) -> tuple[str, Optional[str]]:
    """``(text, closed)`` of one line without its list marker, checkbox and comments."""
    m = _ITEM.match(line)
    text = m.group(1) if m else line
    box = _BOX.match(text) if m else None
    text = _COMMENT.sub("", text[box.end():] if box else text).strip()
    return text, _closed(text, box.group(1) if box else None)


def _is_label(line: str) -> bool:
    """A line that only introduces what follows: it ends with a colon, or it is
    nothing but emphasis (``**Phase 2**``). Such lines act as headings."""
    if line.endswith((":", "：")):
        return True
    return re.fullmatch(r"(\*\*|__)[^*_]+(\*\*|__)", line) is not None


def _actionable_lines(lines: list[str]) -> list[tuple[str, Optional[str]]]:
    """``(text, closed)`` of the lines that say something to do: no blank lines,
    headings, blockquotes, comments, tables, rules, fenced code or label lines."""
    out = []
    fence = False
    for raw in _COMMENT.sub("", "\n".join(lines)).splitlines():
        line = raw.strip()
        if _FENCE.match(line):
            fence = not fence
            continue
        if fence or not line or line.startswith(("#", ">", "|", "<!--")) or re.fullmatch(r"[-*_]{3,}", line):
            continue
        text, closed = _read_line(line)
        if text and not _is_label(text):
            out.append((text, closed))
    return out


def next_entries(body: Optional[str]) -> list[dict]:
    """Every entry of a ``## 下一步`` body, finished ones included:
    ``[{title, text, heading, raw, closed, prose}]``.

    An entry is a line at column 0 starting with ``-``, ``*``, ``+``, ``N.`` or ``N)``; the
    indented lines after it are its body (``raw`` keeps them). Placeholders (nothing but
    an HTML comment) and anything inside a column-0 ``<details>`` block, fenced code or a
    multi-line comment are not entries. A section with text but no such line (prose) is
    one entry as a whole, titled by its first open actionable line. ``text`` is the full
    first line, ``title`` the same cut to 120 characters, ``heading`` the ``###`` title
    above the entry, ``closed`` as :func:`_closed` returns it."""
    out: list[dict] = []
    visible: list[str] = []  # lines outside entries and skipped blocks, for the prose case
    cur: Optional[dict] = None
    heading: Optional[str] = None
    fence = comment = False
    details = 0

    def close() -> None:
        nonlocal cur
        if cur is not None:
            lines = cur.pop("lines")
            while lines and not lines[-1].strip():
                lines.pop()
            if cur["text"]:
                out.append({**cur, "raw": "\n".join(lines)})
        cur = None

    for line in (body or "").splitlines():
        if fence:
            fence = not _BLOCK_FENCE.match(line)
            continue
        if comment:
            comment = "-->" not in line
            continue
        if details:
            details += len(re.findall(r"<details\b", line, re.I)) - len(re.findall(r"</details>", line, re.I))
            continue
        if cur is not None and (line[:1] in (" ", "\t") or not line.strip()):
            cur["lines"].append(line)
            continue
        close()
        if _BLOCK_FENCE.match(line):
            fence = True
        elif line.startswith("<!--") and "-->" not in line:
            comment = True
        elif re.match(r"<details\b", line, re.I):
            details = max(0, len(re.findall(r"<details\b", line, re.I)) - len(re.findall(r"</details>", line, re.I)))
        elif line.startswith("### "):
            heading = line[4:].strip()
        elif _ITEM.match(line):
            text, closed = _read_line(line)
            cur = {"title": text[:TITLE_MAX], "text": text, "heading": heading, "closed": closed,
                   "prose": False, "lines": [line]}
        else:
            visible.append(line)
    close()
    if out:
        return out
    lines = _actionable_lines(visible)
    if not lines:
        return []
    text, closed = next((x for x in lines if x[1] is None), lines[0])
    raw = (body or "").replace(PLACEHOLDER, "").strip()
    return [{"title": text[:TITLE_MAX], "text": text, "heading": None, "raw": raw, "closed": closed, "prose": True}]


def first_actionable(body: Optional[str], limit: int = 80) -> Optional[str]:
    """The first open entry of a ``## 下一步`` body (:func:`next_entries`), as one line.
    When that entry's first line only introduces its sub-items (it ends with a colon),
    the first open one of them is shown instead."""
    for entry in next_entries(body):
        if entry["closed"]:
            continue
        line = entry["text"]
        if line.endswith((":", "：")):
            subs = _actionable_lines(entry["raw"].splitlines()[1:])
            line = next((text for text, closed in subs if not closed), line)
        return line if len(line) <= limit else line[: limit - 1] + "…"
    return None


def validate(text: str) -> list[str]:
    """Problems that make ``text`` unacceptable as a PROJECT.md; empty when valid."""
    errors: list[str] = []
    fm = frontmatter(text)
    if fm is None:
        return ["missing frontmatter (--- fenced block at the top)"]
    lu = fm.get("last_updated")
    if not lu or not _DATE.match(lu):
        errors.append("frontmatter last_updated must be YYYY-MM-DD")
    st = fm.get("status")
    if st not in STATUSES:
        errors.append(f"frontmatter status must be one of {', '.join(STATUSES)}")
    l0 = fm.get("l0")
    if not l0:
        errors.append("frontmatter l0 is required")
    elif len(l0) > L0_MAX:
        errors.append(f"frontmatter l0 is {len(l0)} characters (max {L0_MAX})")
    titles = [t for t, _ in sections(text)]
    for req in REQUIRED_SECTIONS:
        if req not in titles:
            errors.append(f"missing section '## {req}'")
    dupes = sorted({t for t in titles if titles.count(t) > 1})
    if dupes:
        errors.append("duplicate sections: " + ", ".join(f"'## {t}'" for t in dupes))
    return errors


def check_update(old: str, new: str) -> list[str]:
    """Problems with replacing PROJECT.md ``old`` by ``new``: :func:`validate`, and no
    ``## `` section may disappear. Every write of a PROJECT.md goes through this."""
    errors = validate(new)
    dropped = dropped_sections(old, new)
    if dropped:
        errors.append("new PROJECT.md drops sections: " + ", ".join(f"'## {t}'" for t in dropped))
    return errors


def dropped_sections(old: str, new: str) -> list[str]:
    """Section titles present in ``old`` but gone from ``new``."""
    new_titles = {t for t, _ in sections(new)}
    return [t for t, _ in sections(old) if t not in new_titles]


def one_line(text: str, limit: int = L0_MAX) -> str:
    line = " ".join(text.strip().splitlines()[0].split()) if text.strip() else ""
    return line if len(line) <= limit else line[: limit - 1] + "…"


def render_new(title: str, goal: str, today: str, current: str = "", next_: str = "") -> str:
    def body(v: str) -> str:
        v = v.strip()
        return v if v else PLACEHOLDER

    l0 = one_line(f"{title}：{one_line(goal)}")
    parts = [
        "---",
        f"last_updated: {today}",
        "status: active",
        f"l0: {l0}",
        "---",
        "",
        f"# {title.strip()}",
        "",
    ]
    content = {SEC_GOAL: goal, SEC_CURRENT: current, SEC_NEXT: next_}
    for sec in SECTIONS:
        parts += [f"## {sec}", "", body(content.get(sec, "")), ""]
    return "\n".join(parts)
