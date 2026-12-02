---
description: 專案脈絡管理：new 建立、load 載入、update 更新進度、board 總覽、land 落地到 main
argument-hint: "new <name> | load <name> | update <name> | board | land content [<date>] | land project <name> \"<milestone>\""
---

# /exo:project

需要的引擎版本：`0.6.1`

引數：`$ARGUMENTS`

確定性的步驟（讀 git ref、驗證、寫入、push）一律交給 CLI；這份指令只負責問答與改寫 PROJECT.md。
**不要自己用 git 指令寫 `project/*`、`content/*`、`main`，也不要 checkout 這些分支**：CLI 以 ref-anchored commit 寫入，工作樹不切分支。

## 0. 前置（每個子命令都先做）

1. **取得執行器**：讀工作區根目錄（`git rev-parse --show-toplevel`）的 `.exocortex/instance.toml`：

   ```toml
   [executor]
   python = "./.venv/Scripts/python.exe"   # Windows；macOS／Linux 為 "./.venv/bin/python"
   env = { PYTHONUTF8 = "1" }
   ```

   - 檔案不存在，或沒有 `[executor].python`：**停下**，告訴使用者要建立這個檔（貼上上方範例），不要猜路徑、不要改用 `python`／`uv run`。
   - 以下 `EXO` 代表：在工作區根目錄執行，先設好 `env` 的每個環境變數，再跑 `<python> -m exocortex_engine.project`。例：`PYTHONUTF8=1 ./.venv/Scripts/python.exe -m exocortex_engine.project board`。
2. **版本檢查**：跑 `EXO version`。第一行應為 `version: <x.y.z>`。
   - 與本檔開頭「需要的引擎版本」**完全相等**才繼續（v0.x 期間不接受任何差異）。
   - 不相等，或指令跑不起來（找不到模組、執行器不存在、非 0 結束）：**停下，不要繼續任何子命令**，照實印出兩邊版本（CLI 那邊跑不起來就寫「無法執行」並附錯誤首行），再印出兩組更新指令，由使用者決定更新哪一邊：
     - 套件：把工作區 `pyproject.toml` 的 `exocortex-engine @ git+https://github.com/Hangghost/exocortex-engine@v<版本>` 改成本檔需要的版本，再跑 `uv sync --active`
     - plugin：`claude plugin marketplace update exocortex-engine`，再 `claude plugin update exo@exocortex-engine`（更新後重開 session）
3. **讀輸出**：CLI 第一行是 `result: ok|noop|rejected|error|usage-error`。退出碼 0 成功、1 被拒（前提不符，**零寫入**）、2 用法錯誤。被拒時把 `refused:`／`conflict:` 那行原樣轉告使用者並停下，不要自己繞過。`push <ref>: failed: …` 代表本機已寫入、push 失敗，照實回報，不要重試寫入。
4. **main 的工作樹有未提交改動**（會前進 main 的 `new`、`land` 都適用）：未提交的改動（含 staged 與 untracked）不擋寫入，CLI 會以 fast-forward 讓工作樹跟上，改動原樣保留。只有這些路徑與這次寫入改到的路徑重疊、且**內容不同**時才會被拒，訊息會逐一列出重疊路徑；內容已與要寫入的版本相同的檔（例如 `/exo:content commit` 過、之後沒再改）不算重疊，輸出列在 `already committed, left as they are`，位元組不變。被拒時請使用者先 `/exo:content commit` 那幾個路徑（或 commit／stash）後重跑，不要替使用者 stash 或還原。

依 `$ARGUMENTS` 的第一個詞選下面一段；沒給或不認得時，列出可用子命令後停下。

## new `<name>`

1. `<name>` 必須是 kebab-case；不是就請使用者改。
2. 問使用者（一次問完）：標題、目標／動機（一兩句）、現況（可略）、下一步（可略）。使用者已在引數或對話中給了的就不再問。
3. 跑 `EXO new <name> --title "<標題>" --goal "<目標>" [--current "<現況>"] [--next "<下一步>"]`。多行內容用引號包好；含引號等特殊字元時改用 heredoc 或先寫暫存檔再以 `$(cat 檔)` 帶入。
4. 回報 CLI 輸出：建立的分支、併入 main 的 commit、push 結果。

## load `<name>`

1. 跑 `EXO load <name>`。
2. 依輸出摘要目標、現況、下一步，列出最近的 work_log 路徑；有 `hint:` 行時一併轉告（工作樹裡的 PROJECT.md 落後分支，以分支為準）。
3. 需要更多脈絡時，用 `git show <ref>:<path>` 讀輸出列出的檔案（**讀 ref，不讀工作樹副本**）。
4. 列出本專案待辦（唯讀）：跑 `TODO list --project <name> --json`。`TODO` 與 `EXO` 用同一個執行器與 `env`，模組換成 `exocortex_engine.todo`。
   - `count` 為 0（含還沒有 `inbox/todos.md`）：只說一句「本專案無待辦」。
   - 有條目：逐條列出 `ticket`、`status`、`title`、`due`；有 `needs-triage` 時提示可在 `update` 或用 `/exo:todo triage <name>` 分診。`warnings` 原樣轉告。
   - `result` 不是 `ok`／`noop`，或指令跑不起來：轉告 `messages` 裡的 `refused:`／`conflict:`／`error:` 那行（沒有就附錯誤首行），**不中止本子命令**（§0 第 3 步的「停下」不適用於 `TODO`）。

## update `<name>`

1. 跑 `EXO update <name> gather`。它會列出：上次改 PROJECT.md 之後的 commit、main 上這個專案的 work_log、當日 work_log 是否已存在，以及目前的 PROJECT.md 全文。
2. 參考 gather 結果與本次對話，替下列三題各擬一個建議答案，然後以**一次** `AskUserQuestion`（三題放在同一次呼叫）詢問；**不要**先用文字列出建議、再請使用者回「好」：
   1. 進展補充：這次做了什麼、結果如何？
   2. 經驗與觀察：有什麼值得記下的教訓或發現？
   3. 下一步：接下來第一個動作是什麼？

   - 三題的 `header` 依序為「進展」「經驗」「下一步」，`question` 為題目本身。
   - 每題固定兩個選項：「照建議」（`description` 放一句摘要，建議答案全文放 `preview`）與「略過」（進展：只依 gather 的 commit 撰寫；經驗：留白；下一步：沿用現有的 `## 下一步`）。
   - 使用者要改寫時選工具自動附上的「Other」直接輸入，該題以輸入內容為準。
   - 只有 `AskUserQuestion` 不可用時（例如 headless 執行）才退回文字：一則訊息列出三題與建議答案，使用者回「好」即採用。
3. 依答案改寫 PROJECT.md 全文：
   - 保留 frontmatter 的其他欄位；`status` 不變；`l0` 重寫為一行最新摘要（≤120 字）；`last_updated` 由 CLI 設為今天。
   - 依標題文字改 `## 現況`、`## 下一步`（第一條寫成可以立刻動手的項目），需要時改其他段落。
   - `## 下一步` 裡做完的條目打 `[x]`、不要刪（`/exo:next` 與 `board` 略過打勾條目，`/exo:report weekly` 靠這個標記回報完成）。
   - **不得刪除任何 `## ` 段落**（CLI 會拒絕）；不認得的段落原樣保留；`<!-- 待填入 -->` 是空段落的佔位符。
4. 寫 work_log 區段（只寫三個 `###` 子段，不寫 `## ` 標題、不寫 frontmatter）：

   ```markdown
   ### 進展

   - …

   ### 經驗與觀察

   - …

   ### 下一步

   - …
   ```

5. 把兩份內容寫成工作區外的暫存檔（例如系統暫存目錄），以 UTF-8 存檔，再跑：
   `EXO update <name> apply --project-md <PROJECT.md 暫存檔> --worklog-section <區段暫存檔> --worklog-l0 "<今天這個專案的一行總結>"`
6. 被拒時（例如缺段落、frontmatter 不合格），依錯誤訊息修正暫存檔後重跑 `apply`；兩項寫入是整批的，被拒代表都沒寫。
7. 回報寫入的分支與 commit、push 結果，並刪除暫存檔。
8. 消化本專案待辦（`apply` 成功後才做）：照 `## load` 第 4 步跑 `TODO list`，無待辦與失敗的處理相同；`TODO` 失敗不影響已寫入的進度。有條目時：
   - 拿本次的進展補充與對話，和各條目（含 `raw` 裡的子項）做語意比對，挑出疑似已完成者並附依據。
   - `needs-triage` 的條目比照 `/exo:todo triage <name>`：先做唯讀查證（讀相關檔案、`git log`），每條附結論與建議。
   - **一次問完**：疑似完成者請使用者勾選；`needs-triage` 的選「登記為 `ready`／`discuss-first`／`needs-analysis`＋查證備註」、「放棄＋理由」或「暫緩」。同一條只列一次；兩類都沒有就不問。
     - 以**一次** `AskUserQuestion` 呈現：疑似完成者用 multi-select 題，每題最多 4 個條目（選項 `label` 為 `ticket`，`description` 為依據），超過 4 條就分成多題；每條 `needs-triage` 各一題，選項為「`ready`」「`discuss-first`」「`needs-analysis`」「放棄」，`description` 附查證結論；「暫緩」或改寫備註、理由由使用者選「Other」輸入。查證備註與放棄理由預設取你的查證結論。
     - 題數超過 4（工具單次上限）或 `AskUserQuestion` 不可用時，退回文字：一則訊息列出全部條目，使用者逐條回覆。
   - 依答案逐條寫回：**只有使用者勾選完成的**才跑 `TODO done <ticket> --note "<依據>"`，**不得自動 `done`**；分診結果跑 `TODO set <ticket> --status <s> --note "<查證備註>"` 或 `TODO done <ticket> --dropped --note "<理由>"`（備註與理由單行、不得為空）。沒勾選完成、也沒給分診結果的條目不動。
   - `ticket` 為 `null` 的條目只列出、不寫。

## board

1. 跑 `EXO board`。
2. 以表格呈現：專案、狀態、最後更新（距今天數）、下一步第一條（CLI 已略過打勾 `[x]`、`✅` 與刪除線的條目）。距今超過 14 天的 `active` 專案標出來。不要自行補 CLI 沒給的下一步。

## land content `[<date>]`

1. 跑 `EXO land content [<date>]`（省略日期即今天）。它把 `content/<date>` squash 成一個 `content: <date> daily snapshot` commit 落到 main，並刪除該分支（本機與 remote）。
2. 被拒的常見原因：同一檔案在兩邊都被改過；或見下方「main 的工作樹有未提交改動」。

## land project `<name>` `"<milestone>"`

1. 沒給 milestone 時問使用者一句話的里程碑描述。
2. 跑 `EXO land project <name> "<milestone>"`。它以 `--no-ff` 語意把 `project/<name>` 的 `projects/<name>/**` 與 INDEX 中該專案那一列落到 main，分支保留。
3. 有 `warning: outside the project's scope` 時轉告使用者：那些路徑不屬於專案分支的範圍，沒有落地。
