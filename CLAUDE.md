# CLAUDE.md — 礦車實驗 路網網站

這個 repo 是「礦車實驗」路網網站的**唯一正本**。會有兩個 Claude 協作，都由使用者冠羽協調，雙方都只透過這個 repo 交換檔案：

| 角色 | 環境 | 主要負責 |
|---|---|---|
| **claude.ai 端** | 使用者在 claude.ai 的對話，跑在 Anthropic 的雲端 Linux 工作區（**不是使用者的電腦**），綁定 Project「麥塊」 | 路網資料、AARC 解析、版面設計、新功能（例如發展動畫） |
| **Muse** | 使用者的個人 AI 助理與總管，扮演手機端產品經理。跑在持久的 Linux VM 上，VM 裡也裝了 Claude Code CLI | 需求整理、產品判斷、部署到 Muse Space、手機驗收協調、視覺素材 |

分工不是硬性規定，誰都可以改任何檔案，但要遵守下面的規則。

**驗收由使用者本人做。** agent 只做自我測試（下方「測試」），不做深度驗收。工作量大、會用掉大量 token 的事，要先說明範圍並取得使用者同意。**HTML 不必每次都匯出給使用者**，他說要才給。

**Muse 的 Space 是部署目標，不是第二份原始碼。** 程式修改先進 repo，再同步進 Space 驗收；在 Space 裡做的修正要帶回 repo commit。完整需求、已定案的設計和資料結構寫在 `交接文件.md`，動手前先讀；開發歷程記在 `DEVLOG.md`。

## 什麼是正本

| 東西 | 性質 |
|---|---|
| 這個 repo 的 `main` | **唯一正本** |
| Muse Space「礦車實驗路網」 | 部署和手機驗收用，從 repo 同步過去 |
| claude.ai artifact 預覽頁 | claude.ai 端給使用者看的預覽，從 repo 產生 |
| 聊天附件、匯出的 HTML | 都不算正本。拿到時先跟 repo diff |

## 開工與收工

1. **開工前先 `git pull`。** 不要拿 repo 以外的副本（聊天附件、舊下載檔）覆蓋 repo 裡的檔案。如果手上有別處來的版本，先跟 repo 版做 diff，並向使用者說明差異。
2. 改完跑測試（見下方）。全部 OK 才 commit。
3. 小步 commit，每個 commit 只做一件事；大改動（例如發展動畫）開 branch。commit 訊息用中文，第一行寫改了什麼，內文寫原因和還沒決定的事項。
4. 收工前 `git push`，並在 `DEVLOG.md` 最上方補一筆，寫問題、處理方式和學到的事。使用者是透過開發日誌管理這個專案的，這一步不要省。
5. 不要 force push，不要改寫已推上去的歷史。遇到衝突時保留雙方的修改再合併；拿不準的話停下來問使用者。

## 各端的環境與限制（2026-12-13 更新）

- **claude.ai 端**（使用者在 claude.ai 開的對話，2026-12-13 確認）：
  - 跑在 Anthropic 的雲端 Linux 工作區，有 shell、Python、Node、Playwright、Chromium，可以跑 `update_network.py` 和 `test_page.py`
  - 使用者已在 claude.ai 連結 GitHub，可以直接 `git pull` / `commit` / `push` 這個 repo（原生 git，經 session 的 git proxy），權限只限這個 repo
  - 看不到 Muse 的 VM 和 Space。透過 Claude 桌面版可以連到使用者的電腦，但目前沒有連接任何資料夾
  - 每個新對話都要重新 clone，工作區大約保留 30 天；記憶存在 claude.ai，Muse 讀不到
  - 另外會發佈一個 claude.ai artifact 預覽頁給使用者看，那只是預覽，**不是原始碼**
- **Muse**（2026-12-13 Muse 本人補正）：
  - 跑在持久的 Linux VM 上，有 shell、檔案系統、瀏覽器、跨對話長期記憶、排程（可主動傳訊息給使用者）和連接器（Gmail、Google Calendar、Instagram、Messenger、Spotify、GitHub 等）。本機 checkout 在 VM 的 workspace 裡，Space「礦車實驗路網」由 Muse 的 builder agent 維護——builder 改的是 Space 裡的副本，不是 repo，所以 Space 的修正必須由 Muse 帶回 repo commit，這是之前兩份實作分岔的來源。
  - VM 的 SSH 出口被代理擋住（22 與 443 埠都被重置），deploy key 加了也連不出去。推送改用 GitHub connector 的 snapshot push，不是原生的 `git push`，每次寫入要使用者核准；snapshot push 產生的遠端 commit hash 和本機 commit 不同，推完要 `git fetch` 再把本機對齊到 `origin/main`。`git fetch`／`git pull`（HTTPS）可以正常對齊遠端。
  - GitHub connector 寫入的前提是使用者已手動安裝 GitHub App 並選 All repositories；未安裝完成時寫入全部回 403。建 repo 無法用 connector 做，要使用者手動建。
  - Muse 自己可以跑 python／node 做驗證（`update_network.py check`、JS 語法檢查、資料區塊比對）。VM 上沒有裝 Playwright，`test_page.py` 在 Muse 端還沒跑過；手機版面靠 builder 的 390px 模擬測試和使用者的真機截圖。
- **Muse VM 上的 Claude Code CLI**：
  - 和 claude.ai 端是同一個模型，但是不同的 session、不同的記憶，彼此看不到對方的對話。已登入使用者的 Claude 帳號，由 Muse 以 brief 呼叫，在 Muse 的 checkout 裡改程式，再由 Muse 驗證和推送。
  - 實測在 acceptEdits 模式下，執行 python／node 驗證指令會被權限擋下，所以驗證由 Muse 補跑；不要宣稱 CLI 已跑過測試，除非回報裡有實際輸出。
- **手機測試涵蓋範圍**：目前只用 390px 模擬過。360px 窄螢幕、路網圖直接點站還沒完整驗證，真機結果以使用者的截圖回報為準。
- **兩端的 session 和記憶都不會互相同步**。交接只靠 repo 裡的 `CLAUDE.md`、`DEVLOG.md`、`交接文件.md` 和 commit 訊息，所以這幾份要寫得能獨立讀懂。

## 檔案

| 檔案 | 說明 |
|---|---|
| `index.html` | 網站本體，**單一檔案**，部署到 MUSE 的就是它 |
| `update_network.py` | 資料工具：`merge`（AARC 匯出文字＋SVG）／`history`（通車順序）／`extract`／`inject`／`check` |
| `test_page.py` | 冒煙測試：中英文 × 桌機 1280px／手機 390px，逐條路線打開，記錄 JS 錯誤並截圖 |
| `aarc_export_sample.txt`、`aarc_map_sample.svg` | 最近一次的 AARC 匯出，有新的匯出時直接覆蓋並 commit |
| `交接文件.md` | 需求、定案設計、資料結構、更新流程 |
| `DEVLOG.md` | 開發日誌，新的寫在上面 |

`test_shots/`、`index.backup.html`、`data.json` 是暫存檔，不要 commit（已列在 `.gitignore`）。

## 架構規則

- 網站維持**單一 HTML 檔**，除非遇到技術問題。不要引入建置工具或框架。唯一的外部資源是 Google Fonts。
- 路網資料放在 `<script id="network-data" type="application/json">`。**改資料一律用 `update_network.py`**，不要手動改這個區塊，也不要把資料改寫成 JS。
- 網頁程式在檔案最後的 `<script>`。改版面或功能時，每一種情況都要顧到：
  - 中文和英文：字串在 `T.zh`／`T.en`。
  - 桌機和手機：寬度小於 640px 時用 `vertical()`，環線用 `loopV()`。
  - 淺色和深色模式。
- **桌機外觀要求和手機分開處理**：只想影響手機的 CSS 一律放在 `@media(max-width:640px)` 裡。

## 資料規則

- **單字代號 `code`**：必須唯一，由使用者決定。新路線可以先填建議值，但要明確告知是暫定的。
- **英文名**：以 AARC SVG 為準。SVG 沒有的就音譯，設 `auto: true`（線名用 `label_en_auto`），網頁會加 *。音譯完列給使用者看。
- **`view`**：只影響路線圖的顯示方向，不改站序。可用的值是 `null`、`"rev"`、`"rot"`、`"start:站名"`。
- **`system`**：`hsr`（黑白虛線高鐵）、`canal`（運河，算另一家公司）、`metro`。
- **`walks`**：站外轉乘配對。站名改了要同步更新。
- **`dist`**：區間距離（格），鍵是 `站A|站B|路線id`。全部區間都有距離時，網頁自動改用時間計算。
- 線名、站名寫法、代號、路線方向都由使用者決定。不要自行定案，也不要「順手」改正 AARC 的原始資料，例如小寫開頭的英文站名。

## 更新路網（AARC 有新匯出時）

```bash
pip install svgpathtools numpy scipy                      # 第一次需要
cp index.html index.backup.html
python update_network.py merge index.html --aarc aarc_export_sample.txt --svg aarc_map_sample.svg --date YYYY-MM-DD
python update_network.py check index.html                 # 依「待補」清單補資料：extract → 編輯 → inject
```

把合併報告完整轉述給使用者，尤其是新增或移除的站、新路線、線名變更、被移除的站外轉乘。merge 也會用新路線重新解析通車順序，對不上的會列在報告裡。

## 通車順序（路網發展動畫）

```bash
python update_network.py history index.html 通車順序.txt          # 加 --dry-run 只檢查不寫入
```

順序表格式（純文字，`#` 開頭是註解）：

```
== 1                                   ← 一期。網頁自動顯示「第 1 期路網」／「Phase 1」
(背景說明 | English translation)      ← 這一期的背景說明，顯示在動畫地圖的空白角落；「|」後面是英文
紅線 獨居山 南薩伊                     ← 一個路段：線名或單字代號、起站、迄站
橘線 全線                              ← 整條線（含支線）同時通車
環狀線 怡屋 中途島 經 獨居山           ← 環線預設走短邊，要走另一邊時用「經 某站」
粉紫線 楚方 子櫻                       ← 支線就照起訖站寫一行；行尾 # 後面是註解
```

正本是 repo 裡的 `通車順序.txt`（使用者提供）。改順序時改這個檔，再重跑 `history`。

- 解析後的站序存在資料的 `history.stages`。`check` 會列出沒有涵蓋的區間和重複通車的區間。
- 動畫在網頁的「路網發展」分頁（`#history`）。它沿 AARC 線形取樣、依進度截斷折線，線寬用 `vector-effect: non-scaling-stroke`，縮放時維持固定像素粗細。
- 改線不處理：路線只會從無到有出現。
- **線條樣式**在 `H_STYLES` 登錄，目前有「平面」（預設）和「半透明」（本期路段加光暈、淺色線加描邊）。要新增樣式，就在 `H_STYLES` 加一項 `{zh, en, draw}`，選單會自動出現。
- **播放方式**：「逐條通車」照順序表的先後一條一條蓋，每條長線 1.1 秒、停 0.5 秒（`H_GROW`、`H_PAUSE`）；「同期同時」整期一起長出來。使用者選過的樣式、播放方式、站名和圖例開關會記在 localStorage。
- **生長方向**（每條路段從哪一端開始長；「已通車」指任何路線已經開通的站，也包含同一期排在前面的路段）：
  1. 一端已通車：從那端往外延伸
  2. 兩端都已通車（接通）：照順序表寫的方向
  3. 兩端都沒通車：從靠近畫面中心的那端往外
  4. 兩端一樣近：由左而右
- **分期標題**：「第 N 期路網」用大字放在地圖上緣中間，沒有開關，因為它是最重要的資訊。
- **圖例**（`#hNow`）：顯示這次動到的路線、區間和生長方向，並標出是「延伸 n 站」「接通」或「新路段」。**說明**（`#hDesc`）是這一期的背景說明。兩者都是小字，由 `hPlace()` 放在地圖的空白角落：它會計算左上、左下、右下各有多少線條取樣點，最空的放圖例、次空的放說明（右上角有縮放鈕，不用）。手機改放地圖下方。「顯示圖例」「顯示說明」各有開關。
- **站點（台北捷運式）**：一般站是嵌在線上的小白點、沒有外框；已通車路線 ≥ 2 條的站是轉乘站，畫成白底深色框，比一般站大一點。畫面和影片共用 `hState()` 算出的狀態。
- **站名規則**（「顯示站名」可以整個關掉）：
  - 本期已開始蓋的路段，起訖站一定標站名（手機只標目前這一段，含停留的 0.5 秒）
  - 地圖放大到中等時，本期新開的站全標
  - 再放大，所有已通車的站全標

## 匯出影片（路網發展分頁的「匯出影片」按鈕）

- 做法移植自使用者的「台灣旅遊護照」專案 `js/video.js`。踩過的坑都寫在程式開頭的註解裡，改之前先讀：
  - WebCodecs 逐格編碼，自製 MP4 封裝
  - 自己轉 BT.709 有限範圍
  - 靜止畫面只編一張並標停留時間
  - 不支援 WebCodecs 才退回 MediaRecorder 即時錄
- 影片畫在不在畫面上的 canvas，地圖不會跟著動。
  - 畫法在 `vDraw()`，站點狀態和畫面共用 `hState()`。
  - 線條樣式要另外實作 `H_STYLES[x].paint`。**新增樣式時 `draw`（SVG）和 `paint`（canvas）兩個都要寫。**
- 影片用目前選的樣式、播放方式、速度、語言和各顯示開關。尺寸有三種：橫式 1920×1080、直式 1080×1920、方形 1080×1080。
- 時間軸：
  - 路線生長時固定 30fps
  - 每段生長後停 0.5 秒，每期結束停 1 秒，片尾停 3 秒
  - 1× 速度約 2 分鐘
- 完成後要再按一次「分享／儲存」：手機的分享選單必須由剛點過的按鈕開。不能分享時改成下載。
- claude.ai 的 artifact 預覽頁擋下載，那裡無法拿到影片。
- 本機驗證方式：用 Playwright 按下按鈕、接住下載，再用 ffprobe 檢查 codec、尺寸、color_range=tv，並用 ffmpeg 抽幾張畫面來看。
  - 測試用的 Chromium 不支援 H.264 quantizer，所以走的是位元率路徑。quantizer 路徑還沒實測。

## 測試

```bash
pip install playwright && python -m playwright install chromium   # 第一次需要
python test_page.py index.html test_shots
```

四種組合都要 OK。另外要實際看截圖，至少看這幾張：

- 有改動的路線
- 有支線的路線（橘線 L05、粉紫線 L18）
- 環線的桌機和手機版（綠線 L01、淺粉紅線 L09、環狀線 L15）
- 路網圖選站面板

**沒有真的跑過測試、看過截圖，就不要說測試通過。**

## 已知陷阱

### 資料與 SVG 解析

- **SVG path 的數字可以連寫**：例如 `12.34.56` 其實是 `12.34` 和 `.56` 兩個數字。處理 path 字串時，要用 `update_network.py` 的 `compact()` 那種逐一切開數字的寫法，不要用簡單的小數正規式。之前就因為這樣，銀線、和白線、橄欖綠線在路網圖上斷掉。
- **AARC SVG 解析的前提**：中文站名字級 26、英文 18；站點是白底、stroke-width 4 的路徑；路線是 stroke-width 14、fill none；河流是 `#c3e5eb`。AARC 改了樣式的話，`parse_svg()` 要跟著改。
- **同色多線**：三條高鐵都是 `#000000`；橘線、粉紫線有同色支線。合併時依序用「同色＋同線名 → 同色唯一 → 站重疊最多」來對應。
### 路網發展動畫

- **AARC 的環線頭尾沒接上**：環狀線差 12 格，淺粉紅線差 37 格。只要頭尾相距 60 格內就當閉合，否則跨接縫的區間會繞一整圈，看起來全線閃一次。
- **同色主線和支線畫在同一條 path**：粉紫線就是這樣。取樣後兩點相距超過 30 格就切開，否則主線末端和支線之間會多出一條斜線。
- **改了 AARC 線形或順序表之後**：每個區間畫出來的長度要和兩端站的直線距離比對一次，差太多就是線形對錯段。目前只有粉線接縫處偏高（43 格），那是正常的。
- **「已通車」的定義**：包含任何路線已開通的站，也包含同一期排在前面的路段。生長方向依這個判斷，改規則前先想清楚會影響哪些路段。
- **站名一閃而過**：路段長完要停 0.5 秒（`H_PAUSE`），端點站名才看得到。端點一律標站名，不能只標新站。
- **選擇器不要用沒限定範圍的 class**：`.mctl` 這類 class 在新分頁也有，`querySelector` 會抓到第一個。一律寫成 `#mapbox .mctl` 這種有範圍的寫法。
- **順序表寫到一半被中斷**：檔案可能只寫了一半。改完一定要跑 `history --dry-run` 或 `check`，確認涵蓋率、重複和段數（目前 10 期、65 段）。

### 匯出影片

- **畫面和影片是兩套畫法**：網頁用 SVG，影片用 canvas（`vDraw`）。只有站點狀態共用 `hState()`。
  - 改圖例、站點、標題、樣式時，兩邊都要改。
  - 樣式要同時有 `draw` 和 `paint`。
  - 改完要抽影片畫面來看，不能只看網頁截圖。
- **網頁的路線標籤**：單字代號有自己的字級，只縮外層不會變小，內層要 `font-size: inherit`。
- **影片的圖例**：「同期同時」一期最多有 10 條線，要換行，而且要算進高度，說明才不會疊在圖例上。
- **測試用的 Chromium 不支援 H.264 quantizer**：本機只測得到位元率路徑，真機可能走 quantizer 路徑，畫質會不同。
- **手機分享要按兩次**：分享選單必須由剛點過的按鈕開，所以產生完要再按一次「分享／儲存」。不要改成產生完自動分享。
- **claude.ai 預覽頁擋下載**：在預覽頁按了沒反應是正常的。要拿影片，請在 Muse Space 或本機開 `index.html`。
- **產生影片很花時間**：1× 速度的橫式影片約 2 分鐘，產生要 70 秒左右。小改動只看網頁截圖就好，有改到影片畫法時才重產，並先告訴使用者。

### 測試與協作

- **`file://` 不保留 localStorage**：`test_page.py` 要用按語言按鈕的方式切換。之前「中文」那兩組其實都在測英文。
- **只想影響手機的 CSS 一律放進 `@media(max-width:640px)`**：Muse 曾把 `.board svg{max-width:100%}` 放在全域，結果桌機的路線圖被縮小。
- **MUSE 平台的細節目前只有 MUSE 端清楚**。安全區、iframe、localStorage 限制這類平台特性，請 MUSE 端記進 `交接文件.md` 第 6 節。

## 待使用者決定（決定後就把該項刪掉，並記進 DEVLOG）

- [ ] **路網發展動畫**：branch `feature/history-animation` 已填入 10 期通車順序，等 Muse 做手機驗收、使用者驗收，通過後合併進 `main`。
  - 已定案：網站第四個分頁；可以分段通車；期名自動顯示「第 N 期路網」；台北捷運式站點；圖例和說明放在空白角落
  - 匯出影片：已做（見下方「匯出影片」），等真機驗收：iPhone Safari、Android Chrome、桌機 Edge
- [ ] 黃線、開南線的快車停靠站（緩急分離）
- [ ] JourneyMap 區間距離（存到 `dist`）
- [ ] 部分路線的正式線名與代號
- [ ] 4 個小寫開頭的英文站名（hero valley、kulun、misumi、dungeon）要不要改成大寫
