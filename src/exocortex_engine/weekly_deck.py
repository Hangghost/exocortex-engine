"""The weekly report as one self-contained HTML deck and as plain text (pure functions).

Both renderers take the same dict, built by :mod:`exocortex_engine.weekly_report` with the
hidden items already left out::

    {"week", "start", "end", "generated", "summary": [str],
     "projects": [{"name", "baseline": week | None, "progress": [str], "risks": [str],
                   "next": [str], "items": [{"title", "state", "note": str | None}]}]}

Nothing here reads the clock, the disk or the network: the same input gives the same bytes.
The HTML refers to no other resource, so it opens from ``file://``; without scripts every
page is shown one after the other.
"""

from __future__ import annotations

import html
import re
from typing import Any, Mapping, Sequence

TITLE = "工作週報"
#: Label per item state, in the order the item table lists them.
STATE_LABELS = {"done": "完成", "ongoing": "進行中", "new": "新增", "listed": "清單中", "gone": "本週移出清單"}
NONE_TEXT = "（無）"
NO_ITEMS = "（本週清單沒有條目）"
FIRST_REPORT = "首次，無比對基準"

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")

_CSS = """
*{box-sizing:border-box}
html{font-family:-apple-system,"Segoe UI","Microsoft JhengHei","PingFang TC","Noto Sans TC",sans-serif;
  color:#1d2430;background:#eef0f3;line-height:1.6}
body{margin:0;padding:24px}
.page{max-width:960px;margin:0 auto 24px;padding:40px 48px;background:#fff;border-radius:8px;
  box-shadow:0 1px 4px rgba(0,0,0,.12);overflow-wrap:anywhere}
h1{font-size:2.2rem;margin:0 0 8px}
h2{font-size:1.6rem;margin:0 0 4px;border-bottom:3px solid #2f6fab;padding-bottom:6px}
h3{font-size:1.1rem;margin:22px 0 6px;color:#2f6fab}
.meta{color:#5b6573;margin:4px 0}
ul{margin:0;padding-left:1.4em}
table{width:100%;border-collapse:collapse}
td{border-bottom:1px solid #dde1e7;padding:7px 8px;vertical-align:top}
td.state{width:8.5em;white-space:nowrap}
.tag{display:inline-block;padding:0 8px;border-radius:10px;font-size:.85rem;background:#e6e9ee}
.tag.done{background:#d7f0dc;color:#14602a}
.tag.ongoing{background:#dcebfa;color:#164c80}
.tag.new{background:#fdeecb;color:#7a5300}
.tag.gone{background:#eee;color:#666}
.note{color:#5b6573;font-size:.92rem}
nav{display:none}
.paged body{padding-bottom:64px}
.paged .page{display:none;min-height:calc(100vh - 112px)}
.paged .page.current{display:block}
.paged nav{display:flex;gap:12px;justify-content:center;align-items:center;position:fixed;left:0;right:0;bottom:12px}
nav button{font:inherit;padding:2px 14px;cursor:pointer}
@media print{
  html{background:#fff}
  body,.paged body{padding:0}
  .page,.paged .page{display:block;min-height:0;box-shadow:none;margin:0;padding:0;break-after:page}
  .page:last-of-type{break-after:auto}
  nav,.paged nav{display:none}
  .tag{border:1px solid #999}
}
"""

_JS = """
(function(){
var pages=document.querySelectorAll('.page'),at=0,count=document.getElementById('count');
document.documentElement.className='paged';
function show(n){at=Math.max(0,Math.min(pages.length-1,n));
for(var i=0;i<pages.length;i++)pages[i].classList.toggle('current',i===at);
count.textContent=(at+1)+' / '+pages.length;window.scrollTo(0,0);}
document.getElementById('prev').onclick=function(){show(at-1)};
document.getElementById('next').onclick=function(){show(at+1)};
document.addEventListener('keydown',function(e){
if(e.altKey||e.ctrlKey||e.metaKey)return;
var k=e.key,n=null;
if(k==='ArrowRight'||k==='PageDown'||(k===' '&&!e.shiftKey))n=at+1;
else if(k==='ArrowLeft'||k==='PageUp'||(k===' '&&e.shiftKey))n=at-1;
else if(k==='Home')n=0;else if(k==='End')n=pages.length-1;
if(n===null||(k===' '&&e.target.tagName==='BUTTON'))return;
e.preventDefault();show(n);});
show(0);
})();
"""


def _clean(text: str) -> str:
    return _CONTROL.sub(" ", text).strip()


def _h(text: str) -> str:
    return html.escape(_clean(text), quote=True)


def _md(text: str) -> str:
    """One line of plain text; only what could turn into markup or a loaded image is escaped."""
    return _clean(text).replace("<", "\\<").replace("![", "!\\[")


def sorted_items(items: Sequence[Mapping[str, Any]]) -> list:
    order = list(STATE_LABELS)
    return sorted(items, key=lambda it: order.index(it["state"]))


def _baseline(project: Mapping[str, Any]) -> str:
    return f"比對基準：{project['baseline']}" if project["baseline"] else FIRST_REPORT


# ---- HTML -------------------------------------------------------------------


def _ul(lines: Sequence[str]) -> str:
    if not lines:
        return f'<p class="meta">{NONE_TEXT}</p>'
    return "<ul>" + "".join(f"<li>{_h(x)}</li>" for x in lines) + "</ul>"


def _table(items: Sequence[Mapping[str, Any]]) -> str:
    if not items:
        return f'<p class="meta">{NO_ITEMS}</p>'
    rows = []
    for it in sorted_items(items):
        note = f'<div class="note">{_h(it["note"])}</div>' if it.get("note") else ""
        rows.append(f'<tr><td class="state"><span class="tag {it["state"]}">{STATE_LABELS[it["state"]]}</span></td>'
                    f"<td>{_h(it['title'])}{note}</td></tr>")
    return "<table>" + "".join(rows) + "</table>"


def _page(body: Sequence[str]) -> str:
    return '<section class="page">\n' + "\n".join(body) + "\n</section>"


def render_html(report: Mapping[str, Any]) -> str:
    title = f"{TITLE} {report['week']}"
    span = f"{report['start']} – {report['end']}"
    pages = [
        _page([f"<h1>{_h(title)}</h1>", f'<p class="meta">{_h(span)}</p>',
               f'<p class="meta">產出日：{_h(report["generated"])}</p>',
               "<h3>專案</h3>", _ul([p["name"] for p in report["projects"]])]),
        _page(["<h2>本週重點</h2>", _ul(report["summary"])]),
    ]
    for p in report["projects"]:
        pages.append(_page([
            f"<h2>{_h(p['name'])}</h2>", f'<p class="meta">{_h(_baseline(p))}</p>',
            "<h3>進展</h3>", _ul(p["progress"]),
            "<h3>項目</h3>", _table(p["items"]),
            "<h3>阻塞與風險</h3>", _ul(p["risks"]),
            "<h3>下週</h3>", _ul(p["next"]),
        ]))
    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="zh-Hant">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_h(title)}</title>",
        f"<style>{_CSS}</style>",
        "</head>",
        "<body>",
        *pages,
        '<nav><button type="button" id="prev">‹ 上一頁</button><span id="count"></span>'
        '<button type="button" id="next">下一頁 ›</button></nav>',
        f"<script>{_JS}</script>",
        "</body>",
        "</html>",
        "",
    ])


# ---- plain text ---------------------------------------------------------------


def _list(lines: Sequence[str]) -> list[str]:
    return [f"- {_md(x)}" for x in lines] or [f"- {NONE_TEXT}"]


def render_md(report: Mapping[str, Any]) -> str:
    out = [f"# {TITLE} {report['week']}（{report['start']} – {report['end']}）", "",
           f"產出日：{report['generated']}", "", "## 本週重點", "", *_list(report["summary"])]
    for p in report["projects"]:
        items = [f"- [{STATE_LABELS[it['state']]}] {_md(it['title'])}"
                 + (f" — {_md(it['note'])}" if it.get("note") else "") for it in sorted_items(p["items"])]
        out += ["", f"## {_md(p['name'])}", "", _baseline(p),
                "", "### 進展", "", *_list(p["progress"]),
                "", "### 項目", "", *(items or [f"- {NO_ITEMS}"]),
                "", "### 阻塞與風險", "", *_list(p["risks"]),
                "", "### 下週", "", *_list(p["next"])]
    return "\n".join(out) + "\n"
