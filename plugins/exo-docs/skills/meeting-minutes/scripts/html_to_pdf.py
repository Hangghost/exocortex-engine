#!/usr/bin/env python3
"""會議記錄 HTML → A4 PDF（Playwright 的 headless Chromium）。

用法：
    <python> html_to_pdf.py <minutes.html> [-o <out.pdf>]

print_background 一律開啟、不提供關閉選項：沒有它，callout 底色、chip 色階與流程圖的
強調節點全部變白，而版面看起來正常、不會報錯。轉檔時停用頁面腳本並擋掉所有網路請求。

退出碼：0 已輸出；1 轉檔失敗；2 引數錯誤；5 缺套件或瀏覽器。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parent.parent / "requirements.txt"
EXIT_MISSING_DEPENDENCY = 5
MARGIN = {"top": "14mm", "bottom": "14mm", "left": "14mm", "right": "14mm"}
NETWORK = re.compile(r"^(?:https?|wss?|ftp):", re.I)


def install_hint(*command: str) -> str:
    return f'"{sys.executable}" -m {" ".join(command)}'


def render(sync_playwright, source: Path, out: Path) -> list[str]:
    """Write the PDF and return the network URLs that were blocked."""
    blocked: list[str] = []

    def block(route):
        blocked.append(route.request.url)
        route.abort()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            context = browser.new_context(java_script_enabled=False, color_scheme="light")
            context.route(NETWORK, block)
            page = context.new_page()
            page.goto(source.as_uri(), wait_until="load")
            page.emulate_media(media="print")
            page.pdf(path=str(out), format="A4", print_background=True, margin=MARGIN)
        finally:
            browser.close()
    return blocked


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Windows 以管線接收輸出時預設是 ANSI code page，印不出全部中文與路徑。
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description="會議記錄 HTML → A4 PDF")
    parser.add_argument("html", type=Path, help="會議記錄 HTML 正本")
    parser.add_argument("-o", "--out", type=Path, help="輸出 PDF（預設與正本同目錄同名）")
    args = parser.parse_args(argv)

    source = args.html.expanduser().resolve()
    if not source.is_file():
        parser.error(f"找不到檔案：{source}")
    if source.suffix.lower() not in (".html", ".htm"):
        parser.error(f"輸入必須是 .html：{source}")
    out = (args.out or source.with_suffix(".pdf")).expanduser().resolve()
    if out.suffix.lower() != ".pdf":
        parser.error(f"輸出必須是 .pdf：{out}")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        print(f"缺少依賴套件（{exc.name}）。本工具不會自動安裝，請依序執行下列兩個指令後重跑：\n"
              f'{install_hint("pip", "install", "-r", chr(34) + str(REQUIREMENTS) + chr(34))}\n'
              f'{install_hint("playwright", "install", "chromium")}', file=sys.stderr)
        return EXIT_MISSING_DEPENDENCY

    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        blocked = render(sync_playwright, source, out)
    except Exception as exc:  # Playwright raises its own error types
        if "Executable doesn't exist" in str(exc):
            print("缺少 Chromium。本工具不會自動下載，請執行下列指令（需要網路）後重跑：\n"
                  f'{install_hint("playwright", "install", "chromium")}', file=sys.stderr)
            return EXIT_MISSING_DEPENDENCY
        print(f"轉檔失敗：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"PDF_OK\t{out}\t{out.stat().st_size} bytes")
    if blocked:
        print(f"WARN\t擋下 {len(blocked)} 個網路請求，PDF 內缺少這些外部資源；請改成內嵌在 HTML 裡。")
    print("收版前請實際翻一次 PDF：分頁與底色問題在 PDF 上才看得出來，螢幕預覽不算驗收。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
