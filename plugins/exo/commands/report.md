---
description: 給主管的週報：多專案一次出，讀各專案的下一步與本週 work_log、跟上一份週報比對，問完事實後寫敘事，渲染成單檔 HTML 與純文字版並提交
argument-hint: "weekly [--week YYYY-Www] [--project <name>]..."
---

# /exo:report

需要的引擎版本：`0.6.2`

引數：`$ARGUMENTS`

目前只有 `weekly` 一個子命令；第一個詞不是 `weekly` 就列出用法後**停下**。

讀來源、跨週比對、狀態判定、驗證、渲染、寫檔一律由 CLI（`weekly_report`）完成；這份指令只負責**提問與寫字**。
不另開 `claude -p` 或其他子行程產生內容。

## 事實規則（整個流程都適用）

- 只用 `gather` 的 JSON 與使用者的回答，**不另讀檔補背景**（不讀 `PROJECT.md`、work_log、`inbox/`、git log）。
- 條目的 `state` 不是 `done` 的事，**不寫成已完成**。完成只有兩種依據：條目本身的結束標記，或使用者在本次提問中確認某個 `gone` 條目已完成。條目消失、work_log 的措辭、你的判讀都不算。
- 仍在清單上的條目若使用者說已完成：不在週報裡覆寫，請使用者先 `/exo:project update <name>` 打 `[x]`，再重跑本指令。
- 不捏造數字、日期、人名或結果。
- 輸出（敘事、note、預覽）**不放本機路徑**。

## 0. 前置

1. **取得執行器**：讀工作區根目錄（`git rev-parse --show-toplevel`）的 `.exocortex/instance.toml` 的 `[executor]`（同 `/exo:project`）。檔案不存在或沒有 `[executor].python`：**停下**，請使用者建立，不要猜路徑、不要改用 `python`／`uv run`。
   - 以下 `EXO` 代表：在工作區根目錄執行，先設好 `env` 的每個環境變數，再跑 `<python> -m exocortex_engine.weekly_report`。例：`PYTHONUTF8=1 ./.venv/Scripts/python.exe -m exocortex_engine.weekly_report gather --json`。
2. **版本檢查**：跑 `EXO version`，第一行 `version: <x.y.z>` 必須與本檔開頭「需要的引擎版本」**完全相等**。不相等或跑不起來：**停下**，印出兩邊版本與兩組更新指令（套件：把工作區 `pyproject.toml` 的引擎依賴 tag 改成 `v<本檔版本>` 後 `uv sync --active`；plugin：`claude plugin marketplace update exocortex-engine` 再 `claude plugin update exo@exocortex-engine`）。
3. **讀輸出**：一律加 `--json`。`result` 為 `ok|noop|rejected|error|usage-error`；退出碼 0 成功、1 被拒（**零寫入**）、2 用法錯誤。被拒時把 `refused:` 那行原樣轉告使用者，照它指示處理，不要自己繞過。

## 1. 取資料

跑 `EXO gather [--week …] [--project …]... --json`（使用者引數原樣帶入）。

- 被拒且有 `active`（沒給 `--project`、也沒有舊週報可沿用專案清單）：列出 `active`，**問使用者要回報哪些專案**，再帶 `--project` 重跑。不要自己全選。
- 其他被拒（工作樹裡的舊快照未提交、快照讀不出來、未知專案名）：轉告並停下。
- `suggest_week` 非 `null`（今天週一、本週還沒有 work_log）：建議改出 `<suggest_week>`，使用者同意就帶 `--week` 重跑。
- `result: noop`：告訴使用者這一週沒有任何條目與 work_log，停下。
- 有 `state: failed` 的專案：指名並附 `note`，請使用者修好（`/exo:project update <name>`）或同意移出 `--project`；處理完**重跑 `gather`** 才往下（`render` 會拒絕含 failed 專案的週報）。
- `warnings` 原樣轉告（首次無比對基準、散文段落整段當一條、只劃掉一部分的條目視為未完成、讀不到 `### 進展` 等）。

重要鍵：`week`、`start`、`end`、`digest`、`projects[]`（`name`、`state`、`baseline`、`current`、`items[]`、`worklogs[]`）、`existing`、`suggest_week`。
`items[]`：`key`、`title`、`state`（`listed` 清單中／`new` 新增／`ongoing` 進行中／`done` 完成／`gone` 本週移出清單）、`evidence`、`raw`、`hidden_before`。

## 2. 一次問完事實

**一個訊息問完**，每題附你的建議答案，使用者回「好」即採用；沒有內容的題目省略。

1. **消失的條目**：逐條列出 `gone`，問是「完成了」、「改寫成哪一條」（你可以建議配對本週新出現的條目）、還是「移出」。沒回答的一律當移出。
2. **不給主管看的條目**：列出全部條目；`hidden_before` 為真的預設建議再次隱藏。
3. **阻塞與需要主管協助的事**。

`existing` 非 `null`（本週出過一次）：以它的內容當建議答案與敘事草稿；其中的 key 已不在本次 `items` 的，丟掉。

## 3. 寫敘事並預覽

依資料與回答寫出：

- `summary`：本週重點 1–5 條。
- 每個專案的 `progress`（進展）、`risks`（阻塞與風險，沒有就空陣列）、`next`（下週）：每個元素一行。
- `notes`（可選）：個別條目的一句進度，≤ 80 字。

在對話裡呈現**全文預覽**：本週重點、每專案的進展／條目表（狀態＋標題＋note，套用回答後的結果，隱藏的不列）／阻塞與風險／下週，然後只問「**確認寫檔並提交？**」。使用者要改就改完重新預覽。

## 4. 寫檔與提交

1. 確認後把輸入檔寫到**工作區外**的暫存目錄，UTF-8：

   ```json
   {
     "digest": "<gather 的 digest>",
     "done_confirmed": ["<gone key>"],
     "renamed": [["<gone key>", "<new key>"]],
     "hidden": ["<key>"],
     "notes": {"<key>": "一句進度"},
     "summary": ["本週重點"],
     "projects": {"<name>": {"progress": ["…"], "risks": [], "next": ["…"]}}
   }
   ```

   - **沒有 `state` 欄位**，也不能加其他鍵。每個專案都要有一段，三個鍵都要在。
   - `done_confirmed` 只能放使用者確認完成的 `gone` key。
   - `renamed` 只放使用者確認的配對：前者是 `gone`，後者是同專案、上一份週報沒有的條目。
   - 一個 key 在 `done_confirmed`、`renamed`、`hidden` 之中只能出現一次。要隱藏的改寫條目**不要配對**，兩邊都放 `hidden`。
2. 跑 `EXO render --week <week> --project <name>... --input <暫存檔> --json`：`--week` 用 `gather` 回傳的值，`--project` 依 `projects[]` 的順序全部帶上。
   - 「digest 不符」：來源在提問期間變了，重跑 `gather`，把差異告訴使用者後重走第 2、3 步。
   - 其他被拒：依 `errors`／`refused:` 修輸入檔後重跑；「land content <日期>」請使用者先執行 `/exo:content land <日期>`。
3. 提交：同一個執行器與 `env`，模組換成 `exocortex_engine.content`，跑 `commit --only <render 回傳的 files> --json`（即 `/exo:content commit --only …`）。被拒就轉告；檔案已在工作樹，不要自己用 git 寫入。
4. 刪除暫存檔。回報三個檔的相對路徑與提交結果：`.html` 可直接附件寄出（離線開啟、方向鍵翻頁、可列印），`.md` 可貼 email 或 Teams；寄送由使用者自己做。

## Guardrails

- 不發布、不寄送、不排程。
- 不手動編輯 `contexts/weekly_reports/` 的檔；重出同一週就重跑本流程，直接覆蓋。
- `.json` 是下週的比對基準，沒提交下一次 `gather` 會被拒。
