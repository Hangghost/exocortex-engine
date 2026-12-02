#!/usr/bin/env python3
"""簡體 PDF → 繁體，靠置換內嵌子集字型的字形輪廓，不動任何內容流座標。

為什麼不用「蓋掉重畫」：redact + insert_text 會改變 glyph 定位與字型，排版必然位移，
而樂譜／表格／對齊敏感的文件禁不起位移。本工具改動的唯一位置是 FontFile2 裡那幾個
glyph 的輪廓，以及 ToUnicode 的對應字元——PDF 內容流一個 byte 都不碰，
因此「原本那個字畫在哪、佔多寬」逐位保持不變。

用法：
    # 先看轉換表（零寫入，一定要先跑這步人工過目）
    <python> pdf_simp_to_trad.py in.pdf --dry-run

    # 實際轉換（--override 修上下文相關的字；--font-cache 是母本字型的下載與快取目錄）
    <python> pdf_simp_to_trad.py in.pdf -o out.pdf --font-cache <dir> --override 脏=臟

    # 附驗收產物（逐頁 diff 疊圖）
    <python> pdf_simp_to_trad.py in.pdf -o out.pdf --font-cache <dir> --report-dir <dir>

退出碼：0 通過；2 引數錯誤或不支援的 PDF；3 找不到夠像的母本字型；4 驗收有警告；
5 缺依賴套件。母本字型或漢字樣本完全沒有時以 1 結束。
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import re
import sys
import unicodedata
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parent.parent / "requirements.txt"
EXIT_MISSING_DEPENDENCY = 5

if __name__ == "__main__":
    # Windows 以管線接收輸出時預設是 ANSI code page，印不出簡體字與符號。
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")

try:
    import numpy as np
    import pymupdf
    from fontTools.misc.transform import Scale
    from fontTools.pens.basePen import BasePen
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont
    from opencc import OpenCC
    from PIL import Image
except ImportError as exc:
    if __name__ != "__main__":
        raise
    print(f"缺少依賴套件（{exc.name}）。本工具不會自動安裝，請執行下列指令後重跑：\n"
          f'"{sys.executable}" -m pip install -r "{REQUIREMENTS}"', file=sys.stderr)
    sys.exit(EXIT_MISSING_DEPENDENCY)

# 母本字型的下載與快取目錄，由 --font-cache 指定；不寫死在任何固定位置。
CACHE: Path | None = None

# Google Fonts 的 Noto CJK 可變字型（TrueType 輪廓，與 Source Han 同設計）。
# 用 TrueType 而非 Adobe 的 OTF，是因為 PDF 內嵌的 CIDFontType2 就是 glyf 輪廓，
# 直接對拷不必做 cubic→quadratic 轉換。
DONOR_URLS = {
    "NotoSerifSC": "https://github.com/google/fonts/raw/main/ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf",
    "NotoSansSC": "https://github.com/google/fonts/raw/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf",
}

# macOS 內建、可當 donor 的靜態字型（其他平台沒有這些路徑，自動略過）。
# SimHei / 微軟正黑之類的原字型不是 donor 候選時，靠這些補位；
# 實際選誰由 pick_donor() 用 IoU 量出來，不靠這裡的順序拍板。
SYSTEM_DONORS = {
    "ArialUnicode": "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "STHeitiMedium": "/System/Library/Fonts/STHeiti Medium.ttc",
    "HiraginoSansGB": "/System/Library/Fonts/Hiragino Sans GB.ttc",
}

# 字型家族 → donor 候選。serif/sans 的判定只用來排候選順序，最終仍逐一評分。
SERIF_HINTS = ("serif", "song", "sung", "ming", "宋", "明", "kai", "楷")
SANS_HINTS = ("sans", "hei", "gothic", "黑", "yahei", "pingfang", "arial", "helvetica")

# CJK Radicals Supplement（U+2E80–U+2EFF）**沒有** NFKC 相容分解——只有 Kangxi
# Radicals（U+2F00–U+2FDF）有。部分 PDF 產生器會把某些漢字的 ToUnicode
# 寫成部首碼位，漏掉這張表就會靜默略過這些字（它們畫出來是正常漢字，只有抽文字時才看得出來）。
# 用碼位而非字面字元書寫：這些部首與其對應漢字在多數編輯器裡長得一模一樣，手打必錯。
RADICAL_SUPPLEMENT = {
    "⻅": "见",  # ⻅ → 见
    "⻉": "贝",  # ⻉ → 贝
    "⻋": "车",  # ⻋ → 车
    "⻓": "长",  # ⻓ → 长
    "⻔": "门",  # ⻔ → 门
    "⻙": "韦",  # ⻙ → 韦
    "⻚": "页",  # ⻚ → 页
    "⻛": "风",  # ⻛ → 风
    "⻜": "飞",  # ⻜ → 飞
    "⻢": "马",  # ⻢ → 马
    "⻥": "鱼",  # ⻥ → 鱼
    "⻦": "鸟",  # ⻦ → 鸟
    "⻧": "卤",  # ⻧ → 卤
    "⻨": "麦",  # ⻨ → 麦
    "⻪": "黾",  # ⻪ → 黾
    "⻬": "齐",  # ⻬ → 齐
    "⻮": "齿",  # ⻮ → 齿
    "⻰": "龙",  # ⻰ → 龙
    "⻳": "龟",  # ⻳ → 龟
}


# ─────────────────────────── ToUnicode CMap ───────────────────────────

def parse_tounicode(raw: str) -> dict[int, str]:
    """解析 ToUnicode CMap，涵蓋 bfchar、bfrange 的區間型與**陣列型**兩種。

    陣列型 `<lo> <hi> [<u1> <u2> ...]` 是實務上最常見卻最常被漏掉的一種——
    只寫區間型的 parser 會安靜地回傳空 map，看起來像「這個字型沒有中文」。
    """
    m: dict[int, str] = {}

    def decode(h: str) -> str:
        return "".join(chr(int(h[i:i + 4], 16)) for i in range(0, len(h), 4))

    for seg in re.findall(r"beginbfchar(.*?)endbfchar", raw, re.S):
        for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", seg):
            m[int(a, 16)] = decode(b)
    for seg in re.findall(r"beginbfrange(.*?)endbfrange", raw, re.S):
        for a, _b, arr in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", seg, re.S):
            lo = int(a, 16)
            for i, h in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", arr)):
                m[lo + i] = decode(h)
        rest = re.sub(r"<[0-9A-Fa-f]+>\s*<[0-9A-Fa-f]+>\s*\[.*?\]", "", seg, flags=re.S)
        for a, b, c in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", rest):
            lo, hi, st = int(a, 16), int(b, 16), int(c, 16)
            for i in range(hi - lo + 1):
                m[lo + i] = chr(st + i)
    return m


def rewrite_tounicode(raw: str, changes: dict[int, tuple[str, str]]) -> str:
    """套用改動後**整份重建** CMap，全部寫成 bfchar。

    刻意不做正則就地取代：ToUnicode 裡 `<0001> <00E9> [<0031> <002E> …]` 這種
    bfrange 陣列，它的 header 與陣列元素跟 bfchar 的 `<cid> <uni>` 長得一模一樣，
    任何「找 <hex> <hex> 配對改掉」的寫法都會誤傷陣列內容與 range header。
    這種毀損只出現在文字層——**畫面完全正常**，所以像素驗收看不到它。
    重建整份是唯一不必逐一列舉例外的做法。
    """
    mapping = parse_tounicode(raw)
    for cid, (_old, new) in changes.items():
        mapping[cid] = new
    codespace = re.search(r"begincodespacerange(.*?)endcodespacerange", raw, re.S)
    ranges = codespace.group(1).strip() if codespace else "<0000> <FFFF>"

    items = []
    for cid, s in sorted(mapping.items()):
        uni = "".join("%04X" % ord(c) for c in s)
        items.append(f"<{cid:04X}> <{uni}>")

    body = []
    for i in range(0, len(items), 100):  # PDF 規範：單一 bfchar 區塊上限 100 筆
        chunk = items[i:i + 100]
        body.append(f"{len(chunk)} beginbfchar")
        body.extend(chunk)
        body.append("endbfchar")

    return "\n".join([
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        ranges,
        "endcodespacerange",
        *body,
        "endcmap",
        "CMapName currentdict /CMap defineresource pop",
        "end",
        "end",
        "",
    ])


# ─────────────────────────── 簡→繁 對應 ───────────────────────────

def real_char(ch: str) -> str:
    """還原被寫成部首碼位的漢字。

    NFKC 只套用在部首區（U+2E80–U+2FDF），**絕不整篇套**——對全形標點做 NFKC
    會把「（），」變成半形 "(),"，那是排版破壞而不是簡繁轉換。
    """
    if ch in RADICAL_SUPPLEMENT:
        return RADICAL_SUPPLEMENT[ch]
    if 0x2E80 <= ord(ch) <= 0x2FDF:
        n = unicodedata.normalize("NFKC", ch)
        if len(n) == 1:
            return n
    return ch


def build_conversion(chars: set[str], overrides: dict[str, str], cc: OpenCC) -> dict[str, str]:
    """回傳 {原碼位: 繁體字}，只含真的需要換的。

    這裡是**逐字**轉換（PDF 的字是逐 glyph 存的，沒有詞語脈絡可用），
    所以一字多繁的字（脏→臟/髒、干→乾/幹/干、面→面/麵…）必然要靠 --override 人工裁決。
    dry-run 會把這些字標成 ⚠ 提醒。
    """
    out: dict[str, str] = {}
    for ch in chars:
        real = real_char(ch)
        if real in overrides:
            trad = overrides[real]
        else:
            t = cc.convert(real)
            trad = t if len(t) == 1 else real
        if trad != real:
            out[ch] = trad
    return out


# opencc 逐字轉換會踩雷的字（簡體一對多繁體）。只用來在 dry-run 打旗標，不自動改。
AMBIGUOUS = set("脏干发后里只面板谷系历表征云台准复丑范松斗几卜里当")


# ─────────────────────────── 字形光柵化 ───────────────────────────

class _FillPen(BasePen):
    """把 glyph 攤平成多邊形，供 nonzero winding 掃描填色。"""

    def __init__(self, glyphSet=None):
        BasePen.__init__(self, glyphSet)
        self.cur: list[tuple[float, float]] = []
        self.paths: list[list[tuple[float, float]]] = []

    def _moveTo(self, p):
        self.cur = [p]

    def _lineTo(self, p):
        self.cur.append(p)

    def _qCurveToOne(self, a, b):
        x0, y0 = self.cur[-1]
        for i in range(1, 9):
            t = i / 8
            mt = 1 - t
            self.cur.append((mt * mt * x0 + 2 * mt * t * a[0] + t * t * b[0],
                             mt * mt * y0 + 2 * mt * t * a[1] + t * t * b[1]))

    def _curveToOne(self, a, b, c):
        x0, y0 = self.cur[-1]
        for i in range(1, 13):
            t = i / 12
            mt = 1 - t
            self.cur.append((mt ** 3 * x0 + 3 * mt * mt * t * a[0] + 3 * mt * t * t * b[0] + t ** 3 * c[0],
                             mt ** 3 * y0 + 3 * mt * mt * t * a[1] + 3 * mt * t * t * b[1] + t ** 3 * c[1]))

    def _closePath(self):
        if len(self.cur) > 2:
            self.paths.append(self.cur)
        self.cur = []

    def _endPath(self):
        self._closePath()


def rasterize(glyph_set, name: str, upem: int, size: int = 128) -> np.ndarray | None:
    """把 glyph 畫成 size×size 的 bool 點陣（nonzero winding，正確處理內孔）。"""
    pen = _FillPen(glyph_set)
    scale = size / upem * 0.85
    try:
        glyph_set[name].draw(TransformPen(pen, Scale(scale, scale)))
    except Exception:
        return None
    pen._closePath()
    wind = np.zeros((size, size), np.int32)
    for path in pen.paths:
        pts = [(x, size * 0.85 - y) for x, y in path]
        for i in range(len(pts)):
            (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
            if y1 == y2:
                continue
            step = 1 if y2 > y1 else -1
            lo, hi = (y1, y2) if step > 0 else (y2, y1)
            for yy in range(max(0, int(np.ceil(lo - 0.5))), min(size, int(np.ceil(hi - 0.5)))):
                yc = yy + 0.5
                if not (lo <= yc < hi):
                    continue
                xi = int(np.ceil(x1 + (x2 - x1) * (yc - y1) / (y2 - y1) - 0.5))
                if xi < size:
                    wind[yy, max(0, xi):] += step
    return wind != 0


def iou(a: np.ndarray | None, b: np.ndarray | None) -> float:
    if a is None or b is None:
        return 0.0
    union = (a | b).sum()
    return float((a & b).sum() / union) if union else 0.0


# ─────────────────────────── donor 解析 ───────────────────────────

def fetch_donor(name: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{name}.ttf"
    if not path.exists():
        print(f"  下載 donor 字型 {name} …", file=sys.stderr)
        # 先寫暫存檔再改名：中斷的下載不能被下次當成完整的快取。
        part = path.with_name(path.name + ".part")
        urllib.request.urlretrieve(DONOR_URLS[name], part)
        os.replace(part, path)
    return path


@dataclass
class Donor:
    label: str
    font: TTFont
    score: float = 0.0

    @property
    def upem(self) -> int:
        return self.font["head"].unitsPerEm

    @property
    def cmap(self) -> dict[int, str]:
        return self.font.getBestCmap()


def _subset(path: str | Path, chars: set[str], font_number: int = 0) -> TTFont:
    """把字型縮到只剩需要的字。

    Noto CJK 可變字型有 31k 個 glyph，直接 instantiateVariableFont 每個 weight 要數十秒；
    先 subset 到幾十個字，整輪 donor 掃描才會是秒級。
    """
    from fontTools import subset

    logging.getLogger("fontTools").setLevel(logging.ERROR)  # subsetter 對 CJK 表噴一堆 INFO
    opts = subset.Options(layout_features=[], glyph_names=False, hinting=False,
                          desubroutinize=True, notdef_outline=True)
    opts.drop_tables += ["GSUB", "GPOS", "GDEF", "kern", "morx"]
    font = TTFont(str(path), fontNumber=font_number) if str(path).endswith(".ttc") else TTFont(str(path))
    sub = subset.Subsetter(options=opts)
    sub.populate(unicodes=[ord(c) for c in chars])
    sub.subset(font)
    return font


def donor_candidates(base_font: str, needed: set[str]) -> list[tuple[str, TTFont]]:
    low = base_font.lower()
    serif = any(h in low for h in SERIF_HINTS)
    sans = any(h in low for h in SANS_HINTS)
    order = ["NotoSerifSC", "NotoSansSC"] if serif and not sans else ["NotoSansSC", "NotoSerifSC"]

    out: list[tuple[str, TTFont]] = []
    for name in order:
        try:
            small = _subset(fetch_donor(name), needed)
        except Exception as exc:  # noqa: BLE001 — donor 取不到就換下一個候選
            print(f"  ⚠ donor {name} 不可用：{exc}", file=sys.stderr)
            continue
        for wght in range(300, 901, 100):
            out.append((f"{name}@{wght}",
                        instantiateVariableFont(small, {"wght": wght},
                                                updateFontNames=False, inplace=False)))
    for label, path in SYSTEM_DONORS.items():
        if not Path(path).exists():
            continue
        try:
            out.append((label, _subset(path, needed)))
        except Exception:
            pass
    return out


def pick_donor(base_font: str, emb: TTFont, order: list[str], cmap: dict[int, str],
               convert: dict[str, str], probes: int = 12) -> Donor:
    """量出哪個 donor 跟內嵌子集同設計。

    比對基準是**每個字的原字形**（簡體那個），不是轉換後的字——母本字型同時含簡繁，
    所以每個 CJK glyph 都能當基準，包含即將被換掉的那些。若只拿「不需轉換的字」當基準，
    漢字全部都需要轉換的小型子集就會落到零基準而無法驗證。

    這步是本工具的驗收地基：沒有這個量測，donor 選錯只會表現為
    「換過的字看起來怪怪的」，而那在 12pt 的內文裡幾乎看不出來。
    """
    upem = emb["head"].unitsPerEm
    egs = emb.getGlyphSet()
    # 不需轉換的字優先當基準（它們在成品裡原樣保留，是最直接的接縫比較對象）
    ranked = sorted(((s not in convert, cid, s) for cid, s in cmap.items()), reverse=True)
    fixtures: list[tuple[str, np.ndarray]] = []
    for _pref, cid, s in ranked:
        if len(fixtures) >= probes:
            break
        if len(s) != 1 or cid >= len(order):
            continue
        real = real_char(s)
        if not (0x4E00 <= ord(real) <= 0x9FFF):
            continue
        grid = rasterize(egs, order[cid], upem)
        if grid is not None and grid.sum() > 0:
            fixtures.append((real, grid))
    if not fixtures:
        raise SystemExit(f"[{base_font}] 子集裡沒有漢字，無法驗證 donor")

    needed = {ch for ch, _ in fixtures} | set(convert.values())
    best: Donor | None = None
    for label, font in donor_candidates(base_font, needed):
        dgs, dcm, dupem = font.getGlyphSet(), font.getBestCmap(), font["head"].unitsPerEm
        scores = [iou(grid, rasterize(dgs, dcm[ord(ch)], dupem))
                  for ch, grid in fixtures if ord(ch) in dcm]
        if not scores:
            continue
        mean = float(np.mean(scores))
        if best is None or mean > best.score:
            best = Donor(label, font, mean)
    if best is None:
        raise SystemExit(f"[{base_font}] 沒有任何可用 donor（首次執行需要網路下載 Noto 字型）")
    return best


# ─────────────────────────── 主流程 ───────────────────────────

@dataclass
class FontJob:
    base: str
    fontfile_xref: int
    tounicode_xref: int
    cmap: dict[int, str] = field(default_factory=dict)
    convert: dict[str, str] = field(default_factory=dict)


def collect_fonts(doc: pymupdf.Document) -> list[FontJob]:
    jobs: list[FontJob] = []
    for xref in range(1, doc.xref_length()):
        try:
            obj = doc.xref_object(xref, compressed=False)
        except Exception:
            continue
        if "/Subtype /Type0" not in obj or "/ToUnicode" not in obj:
            continue
        base = re.search(r"/BaseFont\s*/([^\s/<>\[\]()]+)", obj)
        desc = re.search(r"/DescendantFonts\s*\[\s*(\d+) 0 R", obj)
        tu = re.search(r"/ToUnicode\s*(\d+) 0 R", obj)
        if not (base and desc and tu):
            continue
        cid_obj = doc.xref_object(int(desc.group(1)), compressed=False)
        fd = re.search(r"/FontDescriptor\s*(\d+) 0 R", cid_obj)
        if not fd:
            continue
        ff = re.search(r"/FontFile2\s*(\d+) 0 R", doc.xref_object(int(fd.group(1)), compressed=False))
        if not ff:
            continue  # FontFile / FontFile3（Type1 / CFF）不在本工具範圍
        # 名稱裡的空格在 PDF 內寫成 #20；先還原再去掉子集前綴，顯示與字型風格判斷才看得到全名。
        name = re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), base.group(1))
        jobs.append(FontJob(name.split("+")[-1], int(ff.group(1)), int(tu.group(1))))
    return jobs


def swap_glyphs(doc: pymupdf.Document, job: FontJob, donor: Donor) -> dict[int, tuple[str, str]]:
    emb = TTFont(io.BytesIO(doc.xref_stream(job.fontfile_xref)))
    upem, order = emb["head"].unitsPerEm, emb.getGlyphOrder()
    glyf, hmtx = emb["glyf"], emb["hmtx"]
    dgs, dcm = donor.font.getGlyphSet(), donor.cmap
    scale = upem / donor.upem
    changes: dict[int, tuple[str, str]] = {}

    for cid, s in sorted(job.cmap.items()):
        if len(s) != 1 or cid >= len(order) or s not in job.convert:
            continue
        target = job.convert[s]
        if ord(target) not in dcm:
            print(f"  ⚠ donor 缺字 {target}，跳過 {s}", file=sys.stderr)
            continue
        rec = DecomposingRecordingPen(dgs)  # 展開複合字形，避免引用到子集裡沒有的 glyph
        dgs[dcm[ord(target)]].draw(rec)
        pen = TTGlyphPen(None)
        rec.replay(TransformPen(pen, Scale(scale, scale)))
        name = order[cid]
        advance, _lsb = hmtx[name]  # 保留原 advance：版面寬度由它決定，換字不得改
        glyph = pen.glyph()
        glyf[name] = glyph
        glyph.recalcBounds(glyf)
        hmtx[name] = (advance, glyph.xMin if glyph.numberOfContours else 0)
        changes[cid] = (s, target)

    if not changes:
        return changes
    buf = io.BytesIO()
    emb.save(buf)
    data = buf.getvalue()
    doc.update_stream(job.fontfile_xref, data, new=True, compress=True)
    doc.xref_set_key(job.fontfile_xref, "Length1", str(len(data)))
    raw = doc.xref_stream(job.tounicode_xref).decode("latin-1")
    doc.update_stream(job.tounicode_xref, rewrite_tounicode(raw, changes).encode("latin-1"),
                      new=True, compress=False)
    return changes


def verify(src: Path, dst: Path, jobs: list[FontJob], donors: dict[int, Donor],
           report_dir: Path | None) -> bool:
    """三道驗收：換過的字形對母本 IoU、文字層逐字對照、逐頁像素 diff 確認沒有連帶位移。"""
    a, b = pymupdf.open(src), pymupdf.open(dst)
    ok = True

    print("\n驗收 A — 換過的字形 vs 母本字形")
    worst = []
    for job in jobs:
        if job.fontfile_xref not in donors:
            continue
        donor = donors[job.fontfile_xref]
        emb = TTFont(io.BytesIO(b.xref_stream(job.fontfile_xref)))
        upem, order, egs = emb["head"].unitsPerEm, emb.getGlyphOrder(), emb.getGlyphSet()
        dgs, dcm = donor.font.getGlyphSet(), donor.cmap
        for cid, s in sorted(job.cmap.items()):
            if s not in job.convert or cid >= len(order):
                continue
            t = job.convert[s]
            if ord(t) not in dcm:
                continue
            score = iou(rasterize(egs, order[cid], upem, 256),
                        rasterize(dgs, dcm[ord(t)], donor.upem, 256))
            worst.append((score, s, t))
    worst.sort()
    if worst:
        print(f"  {len(worst)} 字，IoU 最低 {worst[0][0]:.3f}（{worst[0][1]}→{worst[0][2]}），"
              f"平均 {np.mean([w[0] for w in worst]):.3f}")
        for score, s, t in worst[:3]:
            if score < 0.95:
                print(f"  ⚠ {s}→{t} IoU {score:.3f} 偏低，請目視確認")
                ok = False

    print("\n驗收 B — 文字層逐字對照")
    # 把原檔抽出的文字套上轉換表，逐字比對新檔。ToUnicode 若被寫壞，只有這裡抓得到：
    # 驗收 A 看字形、驗收 C 看畫面，兩者在「字形正確但文字層錯字」時都是綠燈。
    table = {s: t for job in jobs for s, t in job.convert.items()}
    text_bad = 0
    for i in range(min(a.page_count, b.page_count)):
        expect = "".join(table.get(c, c) for c in a[i].get_text())
        got = b[i].get_text()
        if expect == got:
            continue
        pairs = sorted({(x, y) for x, y in zip(expect, got) if x != y})
        print(f"  ✗ page {i}: {len(pairs)} 種字對不上 → {pairs[:5]}")
        text_bad += 1
        ok = False
    if not text_bad:
        print(f"  {a.page_count} 頁全數相符")

    print("\n驗收 C — 逐頁像素 diff（變動應只落在換過的字上）")
    if a.page_count != b.page_count:
        print("  ✗ 頁數不同")
        return False
    for i in range(a.page_count):
        if a[i].rect != b[i].rect:
            print(f"  ✗ page {i} 尺寸改變")
            ok = False
            continue
        ia = np.frombuffer(a[i].get_pixmap(dpi=150, colorspace="gray").samples, np.uint8)
        ib = np.frombuffer(b[i].get_pixmap(dpi=150, colorspace="gray").samples, np.uint8)
        pa, pb = ia < 128, ib < 128
        print(f"  page {i}: 只在原檔 {int((pa & ~pb).sum())} px / 只在新檔 {int((pb & ~pa).sum())} px")
        if report_dir:
            pm = a[i].get_pixmap(dpi=150, colorspace="gray")
            shape = (pm.height, pm.width)
            out = np.full(shape + (3,), 255, np.uint8)
            A, B = pa.reshape(shape), pb.reshape(shape)
            out[A & B] = (180, 180, 180)
            out[A & ~B] = (230, 0, 0)
            out[B & ~A] = (0, 110, 230)
            report_dir.mkdir(parents=True, exist_ok=True)
            Image.fromarray(out).save(report_dir / f"diff_p{i}.png")
    if report_dir:
        print(f"  疊圖已寫入 {report_dir}（灰＝未變、紅＝原檔獨有、藍＝新檔獨有）")
    return ok


def default_output(pdf: Path, cc: OpenCC) -> Path:
    """原檔旁的新檔名：檔名一併轉繁；檔名沒有可轉的字時加後綴，避免指回原檔。"""
    stem = cc.convert(pdf.stem)
    return pdf.with_name((stem if stem != pdf.stem else f"{stem}_繁體") + ".pdf")


def main() -> int:
    global CACHE
    ap = argparse.ArgumentParser(description="PDF 簡體 → 繁體（內嵌字型字形置換，零版面位移）")
    ap.add_argument("pdf", type=Path)
    ap.add_argument("-o", "--output", type=Path)
    ap.add_argument("--dry-run", action="store_true", help="只印轉換表，不寫任何檔案")
    ap.add_argument("--override", action="append", default=[], metavar="简=繁",
                    help="覆寫單字轉換，可重複；用於一字多繁的上下文裁決")
    ap.add_argument("--override-file", type=Path, help="JSON 檔 {\"脏\": \"臟\"}")
    ap.add_argument("--also-swap", action="append", default=[], metavar="[字型:]字串",
                    help="不需轉換、但仍以 donor 重繪的字，可重複。用於原字型不在本機時，"
                         "讓同一個詞裡的鄰字跟著換成同一套字型，避免半個詞換字型的接縫。"
                         "加字型前綴限定範圍（如 SimHei:唱），否則套用到所有字型")
    ap.add_argument("--config", default="s2twp", help="OpenCC 設定（預設 s2twp，台灣用詞）")
    ap.add_argument("--report-dir", type=Path, help="輸出逐頁 diff 疊圖")
    ap.add_argument("--font-cache", metavar="DIR",
                    help="母本字型的下載與快取目錄；實際轉換時必填，--dry-run 不需要")
    ap.add_argument("--min-donor-iou", type=float, default=0.90,
                    help="donor 與內嵌子集的最低相似度，低於此值中止（預設 0.90）")
    ap.add_argument("--accept-substitute", action="append", default=[], metavar="字型名",
                    help="接受該字型的替代 donor（相似度低於門檻時）。可重複；"
                         "不帶值的 --accept-substitute ALL 代表全部接受")
    args = ap.parse_args()
    if not args.pdf.is_file():
        ap.error(f"找不到檔案：{args.pdf}")
    # 以 $ 開頭代表呼叫端沒有把佔位換成實際目錄。
    if not args.dry_run and (not args.font_cache or args.font_cache.startswith("$")):
        ap.error("實際轉換需要 --font-cache <目錄>")

    overrides: dict[str, str] = {}
    if args.override_file:
        overrides.update(json.loads(args.override_file.read_text(encoding="utf-8-sig")))
    for item in args.override:
        k, _, v = item.partition("=")
        if not v:
            ap.error(f"--override 格式應為 简=繁，收到 {item!r}")
        overrides[k] = v

    doc = pymupdf.open(args.pdf)
    cc = OpenCC(args.config)
    jobs = collect_fonts(doc)
    if not jobs:
        print("找不到含 ToUnicode 的內嵌 TrueType CID 字型——本工具不支援此 PDF", file=sys.stderr)
        return 2

    total = 0
    for job in jobs:
        job.cmap = parse_tounicode(doc.xref_stream(job.tounicode_xref).decode("latin-1"))
        job.convert = build_conversion({s for s in job.cmap.values() if len(s) == 1}, overrides, cc)
        extra = "".join(spec.split(":", 1)[1] if ":" in spec else spec
                        for spec in args.also_swap
                        if ":" not in spec or spec.split(":", 1)[0] == job.base)
        for s in job.cmap.values():
            # 同字置換：只換字型不換字，讓鄰字與被轉換的字出自同一套 donor
            if len(s) == 1 and extra and real_char(s) in extra and s not in job.convert:
                job.convert[s] = real_char(s)
        total += len(job.convert)

    print(f"{args.pdf.name}：{doc.page_count} 頁，{len(jobs)} 個內嵌 CID 字型\n")
    for job in jobs:
        if not job.convert:
            continue
        print(f"[{job.base}] {len(job.convert)} 字待轉")
        flagged = []
        line = []
        for s, t in sorted(job.convert.items()):
            mark = "⚠" if real_char(s) in AMBIGUOUS else ""
            line.append(f"{s}→{t}{mark}")
            if mark:
                flagged.append((real_char(s), t))
        print("  " + " ".join(line))
        for s, t in flagged:
            print(f"  ⚠ {s} 一簡對多繁，逐字轉換給的是 {t}；若上下文不符請用 --override {s}=<正確字>")
    if total == 0:
        print("沒有需要轉換的字。")
        return 0

    if args.dry_run:
        print("\n--dry-run：未寫入任何檔案。確認上表後移除 --dry-run 重跑。")
        return 0

    out = args.output or default_output(args.pdf, cc)
    if out.exists() and os.path.samefile(out, args.pdf):
        ap.error("輸出路徑就是原檔；本工具不覆蓋原檔，請用 -o 指定另一個檔名")
    CACHE = Path(args.font_cache).expanduser()
    print(f"\n解析 donor 字型（用不需轉換的字當比對基準）")
    # 母本以字型檔 xref 為鍵：不同字型可以同名（或去掉子集前綴後同名），名稱只用於顯示與 --accept-substitute 比對
    donors: dict[int, Donor] = {}
    blocked: list[str] = []
    for job in jobs:
        if not job.convert:
            continue
        emb = TTFont(io.BytesIO(doc.xref_stream(job.fontfile_xref)))
        donor = pick_donor(job.base, emb, emb.getGlyphOrder(), job.cmap, job.convert)
        donors[job.fontfile_xref] = donor
        accepted = job.base in args.accept_substitute or "ALL" in args.accept_substitute
        low = donor.score < args.min_donor_iou
        flag = "  ✗ 低於門檻" if low and not accepted else ("  ⚠ 已授權接受替代字型" if low else "")
        print(f"  [{job.base}] → {donor.label}（相似度 {donor.score:.3f}）{flag}")
        if low and not accepted and job.base not in blocked:
            blocked.append(job.base)

    if blocked:
        print(f"\n中止：{'、'.join(blocked)} 找不到夠像的 donor——候選裡沒有原字型，"
              f"最接近的候選與內嵌子集的設計差異超過門檻 {args.min_donor_iou}。")
        print(f"  選項 A：目視接受替代字型，加 --accept-substitute {blocked[0]} 重跑")
        print("  選項 B：若該字型的鄰字也該一起換成同一套，另加 --also-swap "
              f"{blocked[0]}:<鄰字> 避免半個詞換字型")
        return 3

    print("\n置換字形")
    for job in jobs:
        if job.fontfile_xref not in donors:
            continue
        changed = swap_glyphs(doc, job, donors[job.fontfile_xref])
        print(f"  [{job.base}] {len(changed)} 個字形已置換")
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out, garbage=0, deflate=True, clean=False)
    print(f"\n已寫入 {out}")

    passed = verify(args.pdf, out, jobs, donors, args.report_dir)
    print("\n" + ("驗收通過。" if passed else "⚠ 驗收有警告，請目視確認上列項目。"))
    return 0 if passed else 4


if __name__ == "__main__":
    sys.exit(main())
