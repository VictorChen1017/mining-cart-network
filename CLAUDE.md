# 給 Claude 的操作規則：礦車實驗 路網網站

先讀 `交接文件.md`，裡面有完整需求、資料結構和已定案的設計。以下是動手時必須遵守的規則。

## 架構
- 網站只有 `index.html` 一個檔案，維持單一檔案。除非遇到技術問題，否則不要拆成多檔，也不要引入建置工具或框架。
- 路網資料在 `<script id="network-data" type="application/json">` 區塊。**改資料一律用 `update_network.py`**（merge / extract / inject），不要手動改那個區塊，也不要把資料改寫成 JS。
- 網頁程式在檔案最後的 `<script>`。改版面或功能時要同時顧到：中文和英文（字串都在 `T.zh` / `T.en`），以及桌機版和手機版（寬度 640px 以下用 `vertical()`）。

## 更新路網
1. 先備份：`cp index.html index.backup.html`
2. `python update_network.py merge index.html --aarc <匯出文字> --svg <匯出SVG> --date <今天>`
3. 把合併報告完整轉述給使用者，尤其是新增或移除的站、新路線、線名變更、被移除的站外轉乘。
4. `python update_network.py check index.html`，依「待補」清單補資料（extract → 編輯 JSON → inject）。
5. `python test_page.py index.html test_shots`，看截圖確認新路線、支線、環線的路線圖沒有重疊或破圖。

## 資料規則
- **單字代號 `code`** 必須唯一，由使用者決定。新路線的代號先問使用者，不要自己定案。可以先填建議值，並明確告知是暫定的。
- **英文站名**以 AARC SVG 為準。SVG 沒有英文名的站，音譯並設 `auto: true`（網頁會加 *），完成後列給使用者看。英文線名同理，用 `label_en_auto`。
- **`view`** 只影響路線圖的顯示方向，不改站序。值只能是 `null`、`"rev"`、`"rot"`、`"start:站名"`。使用者要求依實際位置調整方向時，改這個欄位。
- **`system`**：`hsr` 是黑白虛線的高鐵，`canal` 是運河（算另一家公司），其餘都是 `metro`。
- **`walks`**：站外轉乘配對。站名改了要同步更新。
- **`dist`**：區間距離（格），鍵是 `站A|站B|路線id`。全部區間都有距離時，網頁自動改用時間計算。

## 回報
- 改完要說清楚：改了什麼、測試結果、哪些是暫定的、哪些需要使用者決定。
- 不要宣稱測試通過，除非真的跑過 `test_page.py` 而且全部 OK。
