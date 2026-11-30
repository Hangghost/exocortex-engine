"""``python -m exocortex_engine.weekly_report``: deterministic half of ``/exo:report weekly``.

Sub-commands: ``version``, ``gather``, ``render``. Output, ``--json`` and exit codes are
those of :mod:`exocortex_engine.project`.

``gather`` reads, through git refs only, ``## 下一步`` of each chosen project, the week's
work_logs and the earlier weekly snapshots, and compares the list with the last report.
``render`` recomputes that comparison, checks the narrative file against it and writes
``contexts/weekly_reports/<week>.{html,md,json}`` into the working tree; committing them is
``/exo:content commit``. Item states come from here only: the input file has no way to
set one, and nothing counts as done unless the entry is marked so or the user confirmed a
vanished entry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional, Sequence

from . import content, next_items, project_md, weekly_deck, worklog
from .gitref import Refused, short_ref
from .project import (
    Ctx,
    Out,
    UsageError,
    _Parser,
    check_name,
    content_refs,
    project_ref,
    read_input,
    recent_worklogs,
    require_tip,
    run,
    utf8_streams,
)

REPORT_DIR = "contexts/weekly_reports"
FORMAT = 1
STATES = tuple(weekly_deck.STATE_LABELS)
#: A baseline entry in one of these states was still open when it was last reported.
OPEN_STATES = ("listed", "new", "ongoing")
#: Marks of :func:`exocortex_engine.project_md.next_entries` that count as evidence of done.
DONE_MARKS = ("checkbox", "checkmark", "strikethrough")
NOTE_MAX = 80
SUMMARY_MAX = 5
INPUT_KEYS = ("digest", "done_confirmed", "renamed", "hidden", "notes", "summary", "projects")
SECTION_KEYS = ("progress", "risks", "next")
ITEM_KEYS = ("key", "title", "state", "evidence", "raw", "hidden_before")
RECORD_KEYS = ("key", "title", "state", "evidence", "hidden")

_WEEK = re.compile(r"^(\d{4})-W(\d{2})$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SNAPSHOT = re.compile(rf"^{REPORT_DIR}/(\d{{4}}-W\d{{2}})\.json$")


# ---- weeks ------------------------------------------------------------------


def week_of(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year:04d}-W{week:02d}"


def week_bounds(week: str) -> tuple[date, date]:
    """Monday and Sunday of an ISO week ``YYYY-Www``."""
    m = _WEEK.match(week)
    try:
        if not m:
            raise ValueError
        monday = date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
    except ValueError:
        raise UsageError(f"not an ISO week (YYYY-Www): {week!r}") from None
    return monday, monday + timedelta(days=6)


def output_paths(week: str) -> list[str]:
    """The files of one week; the snapshot comes last."""
    return [f"{REPORT_DIR}/{week}.{ext}" for ext in ("html", "md", "json")]


# ---- identity and comparison (pure) -----------------------------------------------


def title_of(entry: dict) -> str:
    """The normalized title: no strike (nor what follows an entry struck as a whole),
    no ✅, no bold markers, single spaces."""
    text = project_md.struck_text(entry["text"]) or entry["text"]
    return " ".join(re.sub(r"✅️?|~~|\*\*", "", text).split())


def item_key(project: str, title: str) -> str:
    return hashlib.sha256(f"{project}\n{title}".encode("utf-8")).hexdigest()[:10]


def compare(project: str, entries: Sequence[dict], baseline: Optional[Sequence[dict]]) -> tuple[list, list, list]:
    """Compare this week's entries (``next_steps(..., include_closed=True)``) with the
    items of the baseline snapshot (None: there is no baseline).

    Returns ``(items, silent, warnings)``: the items to report, the finished ones that
    are only recorded in the snapshot, and notes for the user."""
    base = None if baseline is None else {i["key"]: i for i in baseline}
    items: list[dict] = []
    silent: list[dict] = []
    warnings: list[str] = []
    taken: set = set()
    for entry in entries:
        title = title_of(entry)
        if not title:
            continue
        key = next_items._unique(item_key(project, title), taken)
        prev = base.get(key) if base is not None else None
        done = entry["closed"] in DONE_MARKS
        if entry["closed"] == "partial-strikethrough":
            warnings.append(f"{project}: only part of an entry is struck through, so it is reported as open: {title}")
        hidden = bool(prev and prev["hidden"])
        if done and (base is None or (prev and prev["state"] == "done")):
            silent.append({"key": key, "title": title, "state": "done", "evidence": entry["closed"], "hidden": hidden})
            continue
        if done:
            state = "done"
        elif base is None:
            state = "listed"
        else:
            state = "ongoing" if prev and prev["state"] in OPEN_STATES else "new"
        items.append({"key": key, "title": title, "state": state, "evidence": entry["closed"] if done else None,
                      "raw": entry["raw"], "hidden_before": hidden, "in_baseline": prev is not None})
    for key, prev in (base or {}).items():
        if key not in taken and prev["state"] in OPEN_STATES:
            items.append({"key": key, "title": prev["title"], "state": "gone", "evidence": None, "raw": None,
                          "hidden_before": prev["hidden"], "in_baseline": True})
    return items, silent, warnings


# ---- snapshots ----------------------------------------------------------------------


def parse_snapshot(data: bytes, week: str, where: str) -> dict:
    """A snapshot of ``week``; anything this engine cannot read is refused, never skipped."""
    try:
        snap = json.loads(data.decode("utf-8-sig"))
        if type(snap["format"]) is not int or snap["format"] != FORMAT:
            raise ValueError(f"format is {snap['format']!r}, not {FORMAT}")
        if snap["week"] != week or not isinstance(snap["input"], dict):
            raise ValueError("week or input does not fit")
        for p in snap["projects"]:
            if not isinstance(p["name"], str):
                raise ValueError("a project has no name")
            for i in p["items"]:
                if not (isinstance(i["key"], str) and isinstance(i["title"], str) and i["state"] in STATES
                        and isinstance(i["hidden"], bool)):
                    raise ValueError("an item is malformed")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Refused(f"{where}: not a weekly snapshot this engine can read ({type(exc).__name__}: {exc}); "
                      "fix or remove the file") from None
    return snap


def snapshot_versions(ctx: Ctx) -> dict[str, tuple[str, str]]:
    """``{path: (branch, blob)}`` of every weekly snapshot: main's, overlaid with what
    local content branches changed since they left it (the latest date wins)."""
    main = require_tip(ctx, ctx.main, "branch")
    found = {p: (short_ref(ctx.main), sha) for p, (_, sha) in ctx.git.entries(main, [REPORT_DIR + "/"]).items()}
    for ref in content_refs(ctx):
        base = ctx.git.merge_base(main, ref)
        changed = ctx.git.changed_paths(base, ref, [REPORT_DIR + "/"]) if base else []
        if changed:  # entries() of an empty path list would be the whole tree
            found.update({p: (short_ref(ref), sha) for p, (_, sha) in ctx.git.entries(ref, changed).items()})
    return {p: v for p, v in found.items() if _SNAPSHOT.match(p)}


def load_snapshots(ctx: Ctx, versions: dict[str, tuple[str, str]]) -> dict[str, dict]:
    blobs = ctx.git.cat_blobs([sha for _, sha in versions.values()])
    out = {}
    for path, (branch, sha) in sorted(versions.items()):
        week = _SNAPSHOT.match(path).group(1)
        out[week] = parse_snapshot(blobs[sha], week, f"{path} on {branch}")
    return out


def baseline_for(snapshots: dict[str, dict], project: str, week: str) -> tuple[Optional[str], Optional[list]]:
    """The latest snapshot before ``week`` that holds ``project``: ``(week, items)``."""
    for earlier in sorted((w for w in snapshots if w < week), reverse=True):
        for p in snapshots[earlier]["projects"]:
            if p["name"] == project:
                return earlier, p["items"]
    return None, None


# ---- guards ---------------------------------------------------------------------------


def worktree_guard(ctx: Ctx, week: str, versions: dict[str, tuple[str, str]]) -> None:
    """An earlier snapshot that differs in the checkout (or was never committed) would
    silently be replaced as the baseline by the older one on the branches."""
    top = ctx.git.repo
    head = ctx.git.entries("HEAD", [REPORT_DIR + "/"]) if ctx.git.rev("HEAD") else {}
    on_disk = {f"{REPORT_DIR}/{p.name}" for p in (top / REPORT_DIR).glob("*.json")}
    stale = []
    for path in sorted(on_disk | set(head)):
        m = _SNAPSHOT.match(path)
        if not m or m.group(1) >= week:
            continue
        file = top / path
        mine = ctx.git.hash_files(top, [path])[0] if file.is_file() else None
        committed = versions.get(path, ("", None))[1]
        unchanged = path in head and mine == head[path][1]
        if committed is None or (mine != committed and not unchanged):
            stale.append(path)
    if stale:
        raise Refused(f"{', '.join(stale)}: your checkout differs from what the branches hold; run "
                      f"`/exo:content commit --only {' '.join(stale)}` first (or restore the files)")


def cross_day_guard(ctx: Ctx, week: str) -> None:
    """An earlier content/<d> that changed the week's files and has not landed would conflict."""
    main = require_tip(ctx, ctx.main, "branch")
    for ref in content_refs(ctx):
        day = short_ref(ref).split("/", 1)[1]
        tip = ctx.git.rev(ref)
        if not _DAY.match(day) or day >= ctx.today or not tip:
            continue
        base = ctx.git.merge_base(main, tip)
        for path in output_paths(week):
            mine = ctx.git.read_bytes(tip, path)
            if mine == ctx.git.read_bytes(main, path) or mine == (ctx.git.read_bytes(base, path) if base else None):
                continue
            raise Refused(f"{short_ref(ref)} changed {path} and has not landed; run `land content {day}` "
                          "(/exo:content land) first, otherwise landing it later would conflict")


# ---- gather ----------------------------------------------------------------------------


def _project_source(ctx: Ctx, name: str, before: Optional[str]) -> tuple[Optional[str], str, Optional[bytes]]:
    """``(branch, commit, bytes)`` of PROJECT.md on project/<name>, else main; with
    ``before``, as of the last commit of that branch up to that moment."""
    for ref in (project_ref(name), ctx.main):
        tip = ctx.git.rev(ref)
        if tip and before:
            tip = ctx.git.run("rev-list", "-1", "--first-parent", f"--before={before}", tip).strip()
        data = ctx.git.read_bytes(tip, project_md.project_path(name)) if tip else None
        if data is not None:
            return short_ref(ref), tip, data
    return None, "", None


def _week_worklogs(ctx: Ctx, name: str, start: str, end: str, warnings: list) -> list[dict]:
    out = []
    for entry in recent_worklogs(ctx, name, limit=sys.maxsize):
        ref, _, path = entry.partition(":")
        parsed = worklog.parse_name(path)
        if not parsed or not start <= parsed[0] <= end:
            continue
        text = (ctx.git.read_bytes(ref, path) or b"").decode("utf-8-sig", "replace")
        progress = "\n".join(body for _, body in worklog.subsections(text, worklog.SUBSECTIONS[0]))
        if not progress:
            warnings.append(f"{name}: no '### {worklog.SUBSECTIONS[0]}' read from {path} ({ref})")
        out.append({"date": parsed[0], "ref": ref, "path": path, "progress": progress})
    return sorted(out, key=lambda w: (w["date"], w["path"]))


def _project(ctx: Ctx, name: str, week: str, snapshots: dict, warnings: list) -> dict:
    monday, sunday = week_bounds(week)
    past = week < week_of(date.fromisoformat(ctx.today))
    branch, commit, data = _project_source(ctx, name, f"{sunday.isoformat()}T23:59:59" if past else None)
    base_week, base_items = baseline_for(snapshots, name, week)
    p: dict[str, Any] = {
        "name": name, "state": "ok", "ref": branch, "baseline": base_week, "current": "", "items": [],
        "worklogs": _week_worklogs(ctx, name, monday.isoformat(), sunday.isoformat(), warnings), "silent": [],
    }
    failure = body = text = None
    if data is None:
        failure = f"no {project_md.project_path(name)}" + (f" as of the end of {week}" if past else "")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            failure = f"{project_md.project_path(name)} on {branch} is not valid UTF-8"
    if text is not None:
        body = project_md.section(text, project_md.SEC_NEXT)
        if body is None:
            failure = f"{project_md.project_path(name)} on {branch} has no '## {project_md.SEC_NEXT}'"
    if failure:
        p.update(state="failed", note=failure)
        warnings.append(f"{name}: {failure}; not compared")
        return p
    if past:
        warnings.append(f"{name}: PROJECT.md read as of {week} ({branch} at {commit[:10]})")
    current = project_md.section(text, project_md.SEC_CURRENT)
    p["current"] = "" if project_md.is_empty(current) else current.replace(project_md.PLACEHOLDER, "").strip()
    entries = next_items.next_steps(body, include_closed=True)
    if entries and entries[0]["prose"]:
        warnings.append(f"{name}: '## {project_md.SEC_NEXT}' is prose, so the whole section is one item")
    p["items"], p["silent"], notes = compare(name, entries, base_items)
    warnings.extend(notes)
    if base_week is None:
        warnings.append(f"{name}: first report, nothing to compare with")
    return p


def digest_of(week: str, projects: Sequence[dict]) -> str:
    """A fingerprint of everything the narrative is written from."""
    seen = [week, [[p["name"], p["state"], p["baseline"], p["current"],
                    [[i[k] for k in ITEM_KEYS] for i in p["items"]], p["silent"],
                    [[w["date"], w["path"], w["progress"]] for w in p["worklogs"]]] for p in projects]]
    return hashlib.sha256(json.dumps(seen, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _project_names(ctx: Ctx, out: Out, requested: Sequence[str], week: str, snapshots: dict) -> list[str]:
    for name in requested:
        check_name(name)
    rows, branches = next_items.known_projects(ctx)
    known = {r["name"] for r in rows} | branches
    names = list(dict.fromkeys(requested))
    if not names:
        # Never enumerated: which projects a manager reads about is the user's first choice.
        weeks = [w for w in snapshots if w <= week] or list(snapshots)
        if not weeks:
            active = [r["name"] for r in rows if r.get("status") == "active"]
            out.data["active"] = active
            raise Refused("no earlier report to take the project list from; name them with --project "
                          f"(active: {', '.join(active) or 'none'})")
        names = [p["name"] for p in snapshots[max(weeks)]["projects"]]
    unknown = [n for n in names if n not in known]
    if unknown:
        raise Refused(f"unknown project(s): {', '.join(unknown)} (no INDEX row and no project/ branch)")
    return names


def collect(ctx: Ctx, out: Out, week: Optional[str], requested: Sequence[str]) -> dict:
    """Everything ``gather`` reports and ``render`` checks against. Reads only."""
    this_week = week_of(date.fromisoformat(ctx.today))
    chosen = week or this_week
    monday, sunday = week_bounds(chosen)
    if chosen > this_week:
        raise UsageError(f"{chosen} is in the future (this week is {this_week})")
    versions = snapshot_versions(ctx)
    snapshots = load_snapshots(ctx, versions)
    worktree_guard(ctx, chosen, versions)
    warnings: list[str] = []
    names = _project_names(ctx, out, requested, chosen, snapshots)
    projects = [_project(ctx, n, chosen, snapshots, warnings) for n in names]
    suggest = None
    if week is None and date.fromisoformat(ctx.today).weekday() == 0 and not any(p["worklogs"] for p in projects):
        suggest = week_of(monday - timedelta(days=7))
    return {
        "week": chosen, "start": monday.isoformat(), "end": sunday.isoformat(),
        "digest": digest_of(chosen, projects), "warnings": warnings, "projects": projects,
        "existing": snapshots[chosen]["input"] if chosen in snapshots else None, "suggest_week": suggest,
    }


def cmd_gather(ctx: Ctx, out: Out, a: argparse.Namespace) -> None:
    ctx = content.toplevel(ctx)
    data = collect(ctx, out, a.week, a.project or [])
    projects = []
    for p in data["projects"]:
        shown = {k: v for k, v in p.items() if k != "silent"}
        shown["items"] = [{k: i[k] for k in ITEM_KEYS} for i in p["items"]]
        projects.append(shown)
    out.data.update({**data, "projects": projects})
    if not any(p["items"] or p["worklogs"] or p["state"] == "failed" for p in projects):
        out.result = "noop"
    out.say(f"# weekly report {data['week']} ({data['start']} – {data['end']}), digest {data['digest']}")
    for p in projects:
        base = f"baseline {p['baseline']}" if p["baseline"] else "no baseline"
        out.say(f"\n## {p['name']} [{p['state']}] {base}, {len(p['worklogs'])} work_log(s)")
        for i in p["items"]:
            out.say(f"- {i['key']} [{i['state']}] {i['title']}" + (" (hidden last time)" if i["hidden_before"] else ""))
    for w in data["warnings"]:
        out.say(f"warning: {w}")
    if data["suggest_week"]:
        out.say(f"no work_log yet this week: consider --week {data['suggest_week']}")


# ---- the input file --------------------------------------------------------------------


def parse_input(text: str) -> dict:
    def unique(pairs: list) -> dict:
        keys = [k for k, _ in pairs]
        doubled = sorted({k for k in keys if keys.count(k) > 1})
        if doubled:
            raise ValueError("key(s) given twice: " + ", ".join(doubled))
        return dict(pairs)

    try:
        data = json.loads(text, object_pairs_hook=unique)
    except ValueError as exc:
        raise Refused(f"the input file is not usable JSON: {exc}") from None
    if not isinstance(data, dict):
        raise Refused("the input file must hold one JSON object")
    return data


def _is_line(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value.strip().splitlines()) == 1


def _is_lines(value: Any) -> bool:
    return isinstance(value, list) and all(_is_line(v) for v in value)


def check_input(data: dict, projects: Sequence[dict]) -> list[str]:
    """Everything wrong with the input file against the computed ``projects``."""
    errors: list[str] = []
    items = {i["key"]: (p["name"], i) for p in projects for i in p["items"]}
    unknown = sorted(set(data) - set(INPUT_KEYS))
    if unknown:
        errors.append("unknown key(s): " + ", ".join(unknown))
    used: set = set()

    def typed(name: str, ok: bool, default: Any, shape: str) -> Any:
        if name not in data:
            return default
        if not ok:
            errors.append(f"{name} must be {shape}")
            return default
        return data[name]

    def use(key: str, where: str) -> Optional[tuple[str, dict]]:
        if key not in items:
            errors.append(f"{where}: unknown item key {key!r}")
            return None
        if key in used:
            errors.append(f"{where}: item {key} already has a disposition (one of done_confirmed, renamed, hidden)")
        used.add(key)
        return items[key]

    def strings(value: Any) -> bool:
        return isinstance(value, list) and all(isinstance(v, str) for v in value)

    for key in typed("done_confirmed", strings(data.get("done_confirmed")), [], "a list of item keys"):
        found = use(key, "done_confirmed")
        if found and found[1]["state"] != "gone":
            errors.append(f"done_confirmed: {key} is {found[1]['state']}, only a gone item can be confirmed done")
    renamed = data.get("renamed")
    pairs_ok = isinstance(renamed, list) and all(strings(p) and len(p) == 2 for p in renamed)
    gone_keys = set()
    for old, new in typed("renamed", pairs_ok, [], 'a list of ["gone-key", "new-key"] pairs'):
        a, b = use(old, "renamed"), use(new, "renamed")
        gone_keys.add(old)
        if a and b and (a[1]["state"] != "gone" or b[1]["in_baseline"] or a[0] != b[0]):
            errors.append(f"renamed: [{old}, {new}] must pair a gone item with an item of the same project "
                          "that the baseline does not have")
    for key in typed("hidden", strings(data.get("hidden")), [], "a list of item keys"):
        use(key, "hidden")
    for key, note in typed("notes", isinstance(data.get("notes"), dict), {}, "an object of key: sentence").items():
        if key not in items or key in gone_keys:
            errors.append(f"notes: unknown item key {key!r}")
        elif not _is_line(note):
            errors.append(f"notes: {key} must be one non-empty line")
        elif len(note.strip()) > NOTE_MAX:
            errors.append(f"notes: {key} is {len(note.strip())} characters (max {NOTE_MAX})")
    summary = data.get("summary")
    if not (_is_lines(summary) and 1 <= len(summary) <= SUMMARY_MAX):
        errors.append(f"summary must be a list of 1 to {SUMMARY_MAX} one-line strings")
    sections = data.get("projects")
    if not isinstance(sections, dict):
        errors.append("projects must be an object with one entry per project")
        return errors
    names = [p["name"] for p in projects]
    for name in names:
        if name not in sections:
            errors.append(f"projects: no section for {name}")
    for name, section in sections.items():
        if name not in names:
            errors.append(f"projects: unknown project {name!r}")
        elif not (isinstance(section, dict) and set(section) == set(SECTION_KEYS)
                  and all(_is_lines(section[k]) for k in SECTION_KEYS)):
            errors.append(f"projects.{name} must have exactly {', '.join(SECTION_KEYS)}, each a list of one-line strings")
    return errors


def dispose(items: Sequence[dict], data: dict) -> list[dict]:
    """``items`` after the user's answers (``data`` has passed :func:`check_input`)."""
    renamed = {new: old for old, new in data.get("renamed", [])}
    out = []
    for item in items:
        if item["key"] in renamed.values():
            continue
        item = dict(item, hidden=item["key"] in data.get("hidden", []))
        if item["key"] in renamed:
            item["renamed_from"] = renamed[item["key"]]
            if item["state"] == "new":
                item["state"] = "ongoing"
        if item["key"] in data.get("done_confirmed", []):
            item.update(state="done", evidence="confirmed")
        out.append(item)
    return out


# ---- render ------------------------------------------------------------------------------


def build_outputs(computed: dict, data: dict, today: str) -> dict[str, str]:
    """``{path: text}`` of the three files of the week."""
    week = computed["week"]
    snapshot: dict[str, Any] = {"format": FORMAT, "week": week, "generated": today, "projects": [],
                                "input": {k: data[k] for k in INPUT_KEYS[1:] if k in data}}
    report: dict[str, Any] = {k: computed[k] for k in ("week", "start", "end")}
    report.update(generated=today, summary=data["summary"], projects=[])
    notes = data.get("notes", {})
    for p in computed["projects"]:
        items = dispose(p["items"], data)
        records = [{**{k: i[k] for k in RECORD_KEYS},
                    **({"renamed_from": i["renamed_from"]} if "renamed_from" in i else {})} for i in items]
        snapshot["projects"].append({"name": p["name"], "baseline": p["baseline"], "items": records + p["silent"]})
        report["projects"].append({
            "name": p["name"], "baseline": p["baseline"], **data["projects"][p["name"]],
            "items": [{"title": i["title"], "state": i["state"], "note": notes.get(i["key"])}
                      for i in items if not i["hidden"]],
        })
    html_path, md_path, json_path = output_paths(week)
    return {
        html_path: weekly_deck.render_html(report),
        md_path: weekly_deck.render_md(report),
        json_path: json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
    }


def write_outputs(top: Path, files: dict[str, str]) -> list[str]:
    """Write the files into the working tree (UTF-8, LF); returns the ones that changed."""
    for rel in ("contexts", REPORT_DIR):
        p = top / rel
        if p.is_symlink() or (p.exists() and not p.is_dir()):
            raise Refused(f"{rel} in your checkout is not a directory")
    for rel in files:
        p = top / rel
        if p.is_symlink() or (p.exists() and not p.is_file()):
            raise Refused(f"{rel} in your checkout is not a regular file")
    blobs = {rel: text.encode("utf-8", "replace") for rel, text in files.items()}
    changed = [rel for rel, data in blobs.items() if not ((top / rel).is_file() and (top / rel).read_bytes() == data)]
    staged: list[tuple[Path, Path]] = []
    try:
        (top / REPORT_DIR).mkdir(parents=True, exist_ok=True)
        for rel in changed:
            target = top / rel
            tmp = target.with_name(f".{target.name}.tmp")
            staged.append((tmp, target))
            tmp.write_bytes(blobs[rel])
        for tmp, target in staged:
            os.replace(tmp, target)
    except OSError as exc:
        raise Refused(f"could not write the report ({exc}); run render again") from None
    finally:
        for tmp, _ in staged:
            if tmp.exists():
                tmp.unlink()
    return changed


def cmd_render(ctx: Ctx, out: Out, a: argparse.Namespace) -> None:
    ctx = content.toplevel(ctx)
    computed = collect(ctx, out, a.week, a.project or [])
    failed = [f"{p['name']} ({p['note']})" for p in computed["projects"] if p["state"] == "failed"]
    if failed:
        raise Refused("cannot report on: " + "; ".join(failed) + "; fix it or leave it out of --project")
    cross_day_guard(ctx, computed["week"])
    try:
        text = read_input(a.input)
    except UnicodeDecodeError:
        raise Refused(f"{a.input} is not valid UTF-8") from None
    data = parse_input(text)
    if data.get("digest") != computed["digest"]:
        raise Refused("the input's digest does not match: the sources changed since gather, or --week/--project "
                      "differ from that run; run gather again")
    errors = check_input(data, computed["projects"])
    if errors:
        out.data["errors"] = errors
        raise Refused("; ".join(errors))
    files = build_outputs(computed, data, ctx.today)
    changed = write_outputs(ctx.git.repo, files)
    out.data.update(week=computed["week"], files=list(files), changed=changed)
    if not changed:
        out.result = "noop"
    for rel in files:
        out.say(f"{'wrote' if rel in changed else 'unchanged'} {rel}")
    out.say(f"commit them with /exo:content commit --only {' '.join(files)}")


# ---- entry point -------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".", help="workspace repository (default: current directory)")
    common.add_argument("--main", default="main", help="the main branch (default: main)")
    common.add_argument("--remote", default="origin", help="remote (default: origin)")
    common.add_argument("--no-push", action="store_true", help="accepted for uniformity; nothing is pushed")
    common.add_argument("--json", action="store_true", help="print one JSON object")
    common.add_argument("--today", help="override today's date (YYYY-MM-DD)")
    common.add_argument("--now", help="override the current time (HH:MM)")
    which = argparse.ArgumentParser(add_help=False)
    which.add_argument("--week", metavar="YYYY-Www", help="ISO week (default: today's)")
    which.add_argument("--project", action="append", metavar="NAME",
                       help="project to report on (repeatable; default: the last report's list)")

    p = _Parser(prog="exocortex_engine.weekly_report", description="Weekly report (/exo:report weekly).")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    sub.add_parser("version", parents=[common], help="engine and contract version")
    sub.add_parser("gather", parents=[common, which], help="sources and comparison (read only)")
    s = sub.add_parser("render", parents=[common, which], help="write the week's html, md and snapshot")
    s.add_argument("--input", required=True, metavar="FILE", help="JSON file with the answers and the narrative")
    return p


HANDLERS = {"gather": cmd_gather, "render": cmd_render}


def main(argv: Optional[Sequence[str]] = None) -> int:
    utf8_streams()
    args = build_parser().parse_args(argv)
    return run(args, args.cmd, HANDLERS)


if __name__ == "__main__":
    sys.exit(main())
