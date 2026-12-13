# 礦車實驗 路網網站

Minecraft 存檔「礦車實驗」的鐵路路網網站：26 條線、258 站，像捷運官網的路線圖加轉乘案內。路網由作者在 AARC 繪製（AARC 是繪圖工具，作者是路網圖的作者，不是該平台的作者）。

功能：轉乘查詢（打字預測或在可縮放路網圖上點站）、單線路線圖（環線為山手線式環狀圖，手機改兩欄直式）、車站索引，中英文介面。

## 架構

純靜態前端，網站本體是單一 `index.html`（CSS、JS、路網資料都在裡面，唯一外部資源是 Google Fonts 思源黑體，離線時 fallback 系統字型）。任何靜態空間都能放，也可直接開檔案。

| 檔案 | 用途 |
|---|---|
| `index.html` | 網站本體（單一檔案） |
| `update_network.py` | 用 AARC 匯出檔更新路網、檢查資料完整性 |
| `test_page.py` | 冒煙測試：中英文 × 桌機手機，記錄 JS 錯誤並存截圖 |
| `minescript/` | 在遊戲裡搭礦車量站距的腳本與使用說明（見 `minescript/使用說明.md`） |
| `aarc_export_sample.txt` / `aarc_map_sample.svg` | 目前版本的 AARC 匯出範例兼備份 |
| `交接文件.md` | 完整需求、已定案設計與更新流程 |
| `CLAUDE.md` | 兩端 AI（claude.ai 端、Muse）的協作與操作規則 |
| `DEVLOG.md` | 開發日誌（新的在上） |

## 協作同步

這個 repo 是唯一真相。Muse（手機端產品經理／Space 部署）與 Claude（程式修改）在不同機器上工作，規則：

1. 編輯前先 `git pull`，改完小步 commit 並 push；大改動開 branch。
2. Muse 的 Space 是部署目標，不是另一份原始碼；程式修改先進 repo，再同步進 Space 驗收。Space 裡的修正要帶回 repo commit。
3. 路網資料只用 `update_network.py` 改，不要手改 `network-data` 區塊。
4. 改完跑 `python3 update_network.py check index.html`。

更新路網的詳細流程見 `交接文件.md` 第 5 節。
