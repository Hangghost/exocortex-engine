---
name: pdf-to-editable
description: >
  把文字型 PDF 重建成可編輯的 DOCX（保留文字與表格），全程在本機。
  只輸出 DOCX、不做 OCR（掃描件不適用）；需要 Python 套件，其中 PyMuPDF 為 AGPL-3.0 或商用授權；原生 Windows 尚未實測。
  Use when: /exo-docs:pdf-to-editable、使用者給 PDF 要可編輯的檔案，或說「PDF 轉 Word」「PDF 轉 docx」
  「convert this PDF to an editable document」。
argument-hint: "[<PDF 路徑>]"
---

# /exo-docs:pdf-to-editable：PDF → 可編輯的 DOCX

引數：`$ARGUMENTS`

用 `pdf2docx` 把 PDF 重建成 DOCX，Word、LibreOffice 等都能開啟編輯。

- 適用：有文字層的 PDF（例如由文書軟體匯出的）。
- 不適用：掃描件或純影像（要先做 OCR）、需要密碼的 PDF、要求版面一模一樣的場合。
- 不上傳任何檔案。需要線上文件的人自行把 DOCX 放進所用的雲端服務。

## 直譯器（執行前確認）

plugin 選項 `python` 目前的值：`${user_config.python}`

- 這個值是空的，或仍以 `${` 開頭 → 視為未設定，停下並說明怎麼設。
- 否則先跑 `"${user_config.python}" --version`；檔案不存在、跑不起來或低於 3.10 → 停下並說明。
- 不猜路徑、不改用其他直譯器或套件管理器代跑。

怎麼設：值是 Python 3.10+ 執行檔的完整路徑（建議用 `<python> -m venv <目錄>` 建的虛擬環境）。
安裝時加 `claude plugin install exo-docs@exocortex-engine --config python=<完整路徑>`；已安裝則執行
`claude plugin configure exo-docs@exocortex-engine --values-stdin`，從 stdin 給
`{"python": "<完整路徑>"}`（JSON 裡的反斜線要寫兩個），再 `/reload-plugins`。

## 流程

1. 確認 PDF 路徑（沒給就問）。檔案要在本機。
2. 做上面的直譯器確認。
3. 執行（單行；PowerShell 在引號開頭的執行檔路徑前加 `&`）：

   `"${user_config.python}" "${CLAUDE_SKILL_DIR}/scripts/pdf_to_editable.py" "<input.pdf>"`

   預設輸出在 PDF 同目錄的 `<原檔名>_editable.docx`。使用者指定位置時加 `-o "<out.docx>"`。
   目標檔已存在時腳本會拒絕；**使用者同意覆蓋**才加 `--overwrite`（舊檔可能是他改過的版本），否則換檔名。

4. 判讀結果：

| 結果 | 意思與處理 |
|---|---|
| `DOCX_OK`（路徑、位元組、文字字元數、表格數） | 已寫出 |
| 接著出現 `WARN` | DOCX 沒有任何文字，多半是掃描件；告訴使用者需要先 OCR，不要當成轉檔成功 |
| 退出碼 1 | 轉換失敗、什麼都沒寫（任一頁失敗就整份失敗，訊息會指出原因）；原樣回報 |
| 退出碼 2 | 引數問題（找不到檔案、不是 PDF、輸出已存在…） |
| 退出碼 5 | 缺套件；把腳本印出的安裝指令原樣交給使用者後停下，不自行安裝 |

5. 回報：DOCX 路徑與大小、文字字元數與表格數，並提醒保真度限制——多欄排版、合併儲存格的表單、
   特殊字型與浮動物件可能走樣。字數與表格數只說明「抽到了東西」，不代表內容正確；
   請使用者對照原檔抽查名稱、數字、日期與表頭。

## 授權

`pdf2docx`（MIT，上游已停止主動維護）依賴 PyMuPDF（AGPL-3.0 或商用授權）。本 plugin 不散佈這些套件，
由使用者自行安裝；清單見 plugin 的 `README.md`。要放進產品或網路服務前先確認 PyMuPDF 的授權。

## 反合理化

| 常見藉口 | 現實 |
|---|---|
| 「有 `DOCX_OK` 就是成功了」 | 掃描件也會產出檔案；看 `WARN` 與字數，並抽查內容 |
| 「覆蓋舊的 DOCX 比較乾淨」 | 舊檔可能有人改過；先問 |
| 「缺套件我順手裝一下」 | 安裝要由使用者決定，套件授權也要他看過 |
