---
name: git-merge-cleanup
description: >
  合併後清理分支，或把功能分支 rebase 到目標分支並解衝突。先用 git 量出每條分支是否已進目標分支
  （含 squash／rebase merge），沒合併的不刪；每個破壞性操作各自確認一次；刪遠端分支前檢查是否還有
  以它為目標的 MR/PR（堆疊保護）。Delete merged branches, or rebase and resolve conflicts. Use when:
  清理分支、刪除分支、合併後清理、PR/MR merged、branch cleanup、post-merge、rebase、解衝突。
argument-hint: "[cleanup|rebase] [<分支> …] [--target <目標分支>] [--remote <remote 名稱>]"
---

# git-merge-cleanup

引數：`$ARGUMENTS`

兩種模式：**清理**（分支合併後刪掉本機與遠端分支）、**rebase**（把功能分支接到目標分支最新處）。
從引數或使用者的話判斷；判斷不出來就問。合併、建立或關閉 MR/PR 不在範圍內。

## 破壞性操作

刪本機分支（`-d` 與 `-D`）、刪遠端分支、移除 worktree、force push、`git rebase --abort`、
`git rebase --skip`，以及任何會丟掉 commit 或改動的指令：

- 每一個各問一次。問的時候寫出確切指令、涉及的分支與 sha、做了會失去什麼。
- 使用者對一項的同意不延用到下一項，「清一下」這類要求本身不算同意。
- 沒有明確同意就不做。

指令一次跑一條。範例裡的 `<…>` 換成實際值；不要靠 shell 變數或指令代換串接（Windows 上的 shell
不一定支援）。

## 0. 直譯器

直譯器：`${user_config.python}`

上面這個值是空的，或仍以 `${` 開頭 → 視為未設定。未設定或檔案不存在：**停下**，告訴使用者填入
Python 3.10 以上執行檔的完整路徑（例如 `python -m venv` 建的環境），用下面其中一種方式設定後
`/reload-plugins`。不要猜路徑、不要改用 PATH 上的 `python`。

- `claude plugin configure exo-git@exocortex-engine`（列出選項與未設定項）
- `claude plugin install exo-git@exocortex-engine --config python=<python 完整路徑>`

## 1. 量分支狀態（兩種模式都先做）

在目標 repo 裡執行。remote 預設 `origin`；有多個 remote 又沒有 `origin` 時問使用者。

1. `git fetch <remote> --prune`。失敗就停下回報（沒有最新資料不能判定合併狀態）。
2. 量狀態。沒指定分支時會列出目標分支以外的所有本機分支。PowerShell 呼叫帶引號的執行檔路徑時
   前面要加 `&`。

   ```text
   "${user_config.python}" "${CLAUDE_SKILL_DIR}/scripts/branch_state.py" [<分支> …] [--target <分支>] [--remote <名稱>]
   ```

退出碼 2 代表 `error:` 那行的問題要先解決：把它轉告使用者；缺目標分支就請使用者給 `--target`，
不要自己猜 `main` 或 `develop`。目標分支預設是 remote HEAD 指向的分支。

輸出是 JSON。每條分支的 `local` 與 `remote` **分開判定**（兩邊的 sha 可能不同）：

| `state` | 意思 | 清理時怎麼處理 |
|---|---|---|
| `ancestor` | 所有 commit 都在目標分支裡（剛開、還沒有 commit 的分支也是） | 可提議刪除 |
| `same-content` | commit 不在目標分支，但合併進去不會改變任何內容（squash／rebase merge 後的樣子，改了又改回去也一樣） | 列出 `commits` 給使用者看，說明本機要用 `-D`，確認後才刪 |
| `not-merged` | 合併進去會改變內容或衝突 | **不刪**；平台證據見下方 |
| `unknown` | 判不出來（物件不在本機、Git 低於 2.38、沒有共同歷史） | 當成未合併 |

`source` 是 `last-fetch` 代表問不到 remote，資料可能過期：不刪遠端分支。

## 清理模式

### 2. 判定

把每條分支的本機狀態、遠端狀態、`commit_count`、`worktree` 列給使用者，再套下列規則：

- `protected` 非空（目標分支或預設分支）：不刪。
- `local` 與 `remote` 都是 null：找不到這條分支，回報即可。
- `main`、`master`、`develop`、`release/…` 這類通常長期保留的分支：先問使用者是否真的要清。
- `not-merged`／`unknown`：說明還有哪些 commit 沒進目標分支，拒絕刪除。唯一例外是平台證據（選配）：
  `gh` 或 `glab` 已安裝且登入時，查這條分支已合併的 PR/MR：

  ```text
  gh pr list --head <分支> --state merged --json number,headRefOid,baseRefName
  glab mr list --merged --source-branch <分支> -F json
  ```

  要同時符合：目標分支（`baseRefName`／`target_branch`）就是本次的目標，且合併時的 head
  （`headRefOid`／`sha`）與要刪的那一端 sha **完全相同**。符合才比照 `same-content` 處理並引用
  PR/MR 編號。sha 不同代表合併後又有新 commit，不刪。
- 使用者堅持要刪未合併的分支：這不是清理。列出會失去的 commit，另外明確確認，並附上復原指令。

### 3. 堆疊保護（刪遠端分支前必做）

以這條分支為**目標**的開啟中 MR/PR 存在時，刪掉它會讓那些 MR/PR 失去比較基準。

```text
gh pr list --base <分支> --state open --json number,title
glab mr list --target-branch <分支> -F json
```

- 查到任何一筆：**不刪遠端分支**，回報編號，留到堆疊最後一層合併後再清。
- 指令不存在、未登入、找不到 repo 或其他失敗：結果是「查不到」，不是「沒有」。請使用者到平台網頁
  確認沒有任何開啟中的 MR/PR 以它為目標並明確回覆；沒有回覆就保留遠端分支。
- 查詢成功且清單為空：才進入刪除確認。

平台依使用者說明或哪個工具能查到這個 repo 判斷。不要用 `git remote -v`、`git remote get-url` 判斷：
remote 網址可能內嵌 token。

### 4. 執行

1. 要刪的分支正是目前分支時，先切走：`uncommitted_changes` 為 true 就停下請使用者處理；否則確認後
   `git switch <目標分支>`，再 `git merge --ff-only <remote>/<目標分支>`。目標分支被別的 worktree
   占用或無法 fast-forward 時回報，不要強推過去。不需要切走時，不動工作樹。
2. 分支在某個 worktree 裡（`worktree` 非空，且不是剛剛切離的目前工作樹）：回報路徑。要移除須另外
   確認，用 `git worktree remove <路徑>`，不加 `--force`；git 拒絕代表裡面有未提交的內容。
3. 刪本機分支前跑 `git rev-parse <分支>`，與判定時的 sha 不同就重新量分支狀態。
   - `ancestor`：確認後 `git branch -d <分支>`。git 仍拒絕（例如目前 HEAD 不含這些 commit）時說明原因，
     改用 `-D` 要重新確認。
   - `same-content` 或有平台證據：確認後 `git branch -D <分支>`。
   - `git branch -d` 成功**不代表**已進目標分支（只要已推到自己的 upstream，git 就肯刪），所以一定以
     「2. 判定」的結果為準。
4. 刪遠端分支（`remote` 為 null 代表已經不在，略過）：通過堆疊保護並確認後，用判定時的遠端 sha 當
   條件刪除，期間有人推了新 commit 就會被拒絕：

   ```text
   git push --force-with-lease=refs/heads/<分支>:<遠端 sha> <remote> :refs/heads/<分支>
   ```

   被拒就重新量分支狀態，不要改用不帶條件的刪除。

### 5. 回報

刪了哪些（附 sha；本機可用 `git branch <分支> <sha>` 復原）、保留哪些與原因、目前所在分支。

## Rebase 模式

1. 對象是指定的分支或目前分支。`uncommitted_changes` 為 true、分支是 `protected`、分支在別的 worktree
   裡：停下說明。
2. `remote_only_commits` 大於 0（遠端有本機沒有的 commit）或遠端 `state` 為 `unknown`：停下問使用者怎麼
   併回來，否則之後的 force push 會蓋掉它們。
3. 照「堆疊保護」查一次；有 MR/PR 以這條分支為目標時，告知改寫歷史會讓上層需要一起 rebase。
4. 記下 rebase 前的本機 sha 與遠端 sha，然後 `git rebase <remote>/<目標分支> <分支>`。
5. 衝突時逐輪處理：
   - 讀每個衝突檔，弄懂兩邊各想改什麼。rebase 中 **ours 是目標分支那邊、theirs 是正在重放的自己的
     commit**，和 merge 時相反。
   - 用 Edit 解掉衝突標記，`git add <檔案>`，再 `git -c core.editor=true rebase --continue`。
   - 兩邊意圖衝突、刪除對修改、二進位檔：把兩邊內容擺給使用者決定，不要挑一邊蓋掉。
   - 解不下去：提議 `git rebase --abort`，確認後執行。
6. 完成後用 `git range-diff <remote>/<目標分支> <rebase 前本機 sha> <分支>` 檢查每個 commit 的變化，
   回報結果並建議跑測試。
7. 推送要另外確認。遠端已有這條分支時：

   ```text
   git push --force-with-lease=refs/heads/<分支>:<rebase 前遠端 sha> <remote> <分支>
   ```

   不用 `git push --force`。遠端沒有這條分支時是一般推送 `git push -u <remote> <分支>`，同樣先問。

## 常見藉口

| 想法 | 實際 |
|---|---|
| 「使用者說合併了，直接刪」 | 合併後可能又有新 commit，或合併到別的分支。先量。 |
| 「`git branch -d` 會擋沒合併的」 | 已推到自己 upstream 的分支它照刪。 |
| 「查 MR 的指令失敗，應該就是沒有」 | 失敗是查不到。查不到就保留遠端分支。 |
| 「使用者剛剛同意刪本機了，遠端一起刪」 | 每個破壞性操作各自確認。 |
| 「lease 被拒了，改用普通刪除」 | 被拒代表遠端變了，重量一次。 |
