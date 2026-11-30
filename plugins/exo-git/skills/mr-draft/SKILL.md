---
name: mr-draft
description: >
  為一或多條分支寫可直接貼上的 merge request／pull request 標題與描述：用 git 量出 commit、
  diffstat、是否已推與建立連結。只輸出文字，不 push、不呼叫任何平台 API。Draft MR/PR titles and
  descriptions. Use when: MR 草稿、MR 描述、MR 文案、PR description、merge request draft，單條或多條
  分支，開新的或更新已開的。要的是對分支做 code review 時不適用。
argument-hint: "[<分支> …] [--base <目標分支>] [--title-style en-plain|conventional] [--lang <描述語言>]"
---

# mr-draft

引數：`$ARGUMENTS`

寫「開 MR/PR 時要貼上的文字」。**只輸出文字**：

- 不建立、不更新 MR/PR，不用 `gh`、`glab` 或任何平台 API。
- 不 `git push`。沒推的分支只提醒使用者。
- 不印出 remote 的原始網址（可能內嵌 token）：不要跑 `git remote -v`、`git remote get-url`，
  網址一律用腳本輸出的 `repo_web_url` 與 `create_url`。

## 0. 直譯器

直譯器：`${user_config.python}`

上面這個值是空的，或仍以 `${` 開頭 → 視為未設定。未設定或檔案不存在：**停下**，告訴使用者填入
Python 3.10 以上執行檔的完整路徑（例如 `python -m venv` 建的環境），用下面其中一種方式設定後
`/reload-plugins`。不要猜路徑、不要改用 PATH 上的 `python`，也不要跳過腳本自己估數字。

- `claude plugin configure exo-git@exocortex-engine`（列出選項與未設定項）
- `claude plugin install exo-git@exocortex-engine --config python=<python 完整路徑>`

## 1. 分支與目標

- 沒指定分支：用目前分支。指定多條：每條各產一組完整文案，不合併。
- 目標分支預設是 remote HEAD 指向的分支。MR/PR 要併到別的分支（例如某條 release 分支或堆疊的下層）
  時帶 `--base`；從使用者的話或分支脈絡看得出可能不是預設分支又無法確定時，問。一次執行只有一個
  目標，各分支目標不同就分次跑。
- 已經開了 MR/PR、只要更新描述：同樣流程，在說明區提醒使用者自己貼回去。

## 2. 量 facts

在目標 repo 裡執行。

1. `git fetch <remote>`（只更新追蹤 ref）。失敗時照樣往下做，但在說明區註明數字以上次 fetch 為準。
2. 跑腳本。PowerShell 呼叫帶引號的執行檔路徑時前面要加 `&`。

   ```text
   "${user_config.python}" "${CLAUDE_SKILL_DIR}/scripts/mr_facts.py" [<分支> …] [--base <分支>] [--remote <名稱>] [--platform github|gitlab] [--web-url <repo 網頁網址>]
   ```

退出碼 2：把 `error:` 那行轉告使用者，缺什麼引數就問，不要改用手算的數字。

**數字只用這次輸出的**。對話裡先前提過的檔案數、行數、commit 數一律不沿用。

| 欄位 | 要做的事 |
|---|---|
| `commits` 為空 | 沒有東西可併，告知後停下該分支（多半是目標分支選錯或已合併） |
| `pushed` 為 false | 說明區警告：分支還沒推，建立連結目前打不開 |
| `unpushed_commits` > 0 | 警告：文案含有遠端還沒有的 commit |
| `remote_only_commits` > 0 | 警告：遠端有本機沒有的 commit，文案沒涵蓋；建議先同步再重跑 |
| `pushed` 為 true 但上面兩個是 null | 警告：遠端分支有本機沒有的內容，先 fetch 再重跑 |
| `remote_source` 為 `last-fetch` | 註明推送狀態與目標分支以上次 fetch 為準 |
| `base_source` 為 `local-only` | 警告：remote 上沒有這個目標分支 |
| `create_url` 為 null | 不給連結，附 `platform_reason`。自架主機判不出平台時問使用者是 GitHub 還是 GitLab，帶 `--platform` 重跑；網址推不出來時請使用者提供 `--web-url`。不要猜 |

建立連結假設來源與目標分支在同一個 repo；使用者是從 fork 發 PR 時，提醒他自己選來源 repo。

## 3. MR/PR template

`templates` 列出預設分支上的 template（`template_ref` 是讀取來源）。只看符合目前平台的：

- 沒有：自由組織描述。
- 一份：`git show <template_ref>:<路徑>` 讀它，照它的標題與欄位填；沒資料可填的欄位寫明未提供，
  不要編。
- 多份：列出來問使用者用哪份。

## 4. 標題

`--title-style`，沒給就是 `en-plain`；其他值說明無效後用 `en-plain`。

- `en-plain`：一句口語英文，祈使句，不加 `feat:` 這類前綴。例：`Let readers filter recipes by cooking time`
- `conventional`：`<type>(<scope>): <subject>`，subject 的語言跟隨 repo 既有 commit；分支名或 commit
  帶議題編號時可放進 scope。

## 5. 描述

寫之前讀實際內容：`commits` 的主旨與內文，需要時 `git diff <base_sha>...<head_sha>`（大的差異先看
`--stat` 再挑檔案讀）。

- 語言：`--lang` 指定的語言；沒指定就用使用者這次對話的語言。
- 讀者要能知道**為什麼改、改了什麼、怎麼驗證**。段落與長度依改動大小決定，不必套固定三段。
- 「怎麼驗證」只能把確實跑過且這個 session 看得到結果的寫成已驗證；其餘寫成建議步驟並標明尚未執行。
  找不到改動理由時問使用者，不要編。
- 合法的 markdown；指令、程式碼、檔名、commit hash 用 inline code 或 code fence。

## 6. 輸出格式

每條分支依序：

1. 小標 `## MR — <分支>`（GitHub 用 `## PR — <分支>`），接該分支的警告。這些在分隔線外，不是貼上內容。
2. 空行、`--------`（至少 8 個 `-`）、空行。
3. `**Title**`，標題放在 3 個 backtick 的 fence 裡。
4. `**Description**`，整段描述放在外層 fence 裡，外層 backtick 數量要比描述內最長的 fence **多一個**
   （至少 3 個；描述內有 3 個的 fence，外層就用 4 個）。
5. 有 `create_url` 時 `**建立**：<create_url>`。
6. 空行、`--------`、空行。

fence 提供原始 markdown 與複製按鈕，分隔線讓人分得出哪段要貼，兩者都要。分隔線前後一定留空行：緊貼
在文字下方的 `--------` 會把那行文字變成標題。多條分支時每條各自一對分隔線。

範例（縮排四格只是為了在本文件裡顯示；實際輸出不縮排）：

    ## PR — feature/recipe-filter
    注意：分支還沒推上 remote，建立連結目前打不開。

    --------

    **Title**

    ```
    Let readers filter recipes by cooking time
    ```

    **Description**

    ````markdown
    ## 為什麼

    食譜變多後，使用者找不到短時間能完成的菜。

    ## 建議驗證步驟（尚未執行）

    ```sh
    npm test
    ```
    ````

    **建立**：https://github.com/example-org/recipe-box/compare/main...feature/recipe-filter?expand=1

    --------

## 7. 保底檔

每條分支的標題與描述同時用 Write 工具寫進它的 `draft_file`（repo 外的暫存目錄）；使用者指定了輸出
位置就寫到指定處。寫完回報全部路徑，並說明上面的文案沒顯示完整時可以開檔取回。不刪這些檔，也不寫進
repo。

## 常見藉口

| 想法 | 實際 |
|---|---|
| 「剛剛才講過改了幾個檔」 | 用腳本這次的輸出。 |
| 「分支沒推，順手推一下」 | 推分支是使用者的事，提醒就好。 |
| 「主機名看起來像 GitLab」 | 腳本判不出來就問使用者。 |
| 「幾條分支寫成一段介紹」 | 每條各一組完整文案。 |
| 「測試應該有過」 | 沒看到結果就標尚未執行。 |
| 「文案印出來了，檔案可以省」 | 保底檔照寫。 |
