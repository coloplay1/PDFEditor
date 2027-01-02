# FoldPDF 回歸測試清單

配合 [BASELINE.md](BASELINE.md) 使用。先看本次改動碰到哪個共用流程，再選案例。新增工具時補充對應測試及 [scripts/check.py](scripts/check.py) 的 RELATED 表。工具改動若涉及座標，在 tests/test_rotation_matrix.py 的 TOOLS 加入適用案例。

## 怎麼選測試

| 時機 | 指令或做法 | 覆蓋範圍 |
|---|---|---|
| 正在重現單一問題 | python -m pytest -q 路徑 -k 測試名稱 | 先在修正前確認失敗，修正後以相同輸入重跑 |
| L1 快速檢查 | python scripts/check.py quick | 不開瀏覽器的測試。無法取代互動驗收 |
| L2 提交前 | python scripts/check.py related | 依工作目錄相對 HEAD 的變更挑選。已經提交的整個分支改用下方指令 |
| L3 合併與發布前 | python scripts/check.py full | 完整自動測試。核對同一提交的 CI 與跳過原因 |
| L4 發布前 | 使用 Windows 安裝版驗收 | 檔案總管、另存視窗、Word 實際分頁、印表機和系統列印視窗 |

在完整儲存庫根目錄執行。若修改已提交，確認 origin/main 是要比較的起點。

```sh
python scripts/check.py related --since origin/main
```

若 related 顯示沒有需要測試的變更，先核對比較起點和對應表。只在改動涉及的功能執行下方手動操作。多個隔離測試環境併行時各用獨立暫存目錄。

## 歷史問題與驗收動作

| 編號 | 何時要測 | 操作與通過條件 | 主要自動測試 |
|---|---|---|---|
| ROT-01～04 | 方向、讀取、標註、表單、組頁 | 同一內容分別用 0°、90°、180°、270°，涵蓋檔內旋轉與畫面再轉。填欄位、改字與劃螢光筆，儲存重開後位置和文字不偏移，復原能回到正確方向 | test_rotation_matrix.py、test_rotation_flows.py |
| SAVE-01 | 儲存、非同步工具、切分頁 | 人為延後旋轉回應，分別立即 Ctrl+S、套浮水印、復原、切分頁。操作只作用於原文件，旋轉失敗時不能寫出錯誤檔案 | test_rotation_flows.py |
| VIEW-01 | 灰階、壓縮、分割、對照 | 窄窗與寬窗各測左右兩側，切到原稿再切回。另一側圖像與歷史不變，提示列不遮住頁碼或工具，對照中儲存仍為處理後結果 | test_tool_boxes.py |
| TAB-01 | 關閉、另存、未儲存提醒 | 長檔名下按取消、儲存並關閉、放棄變更。確認關閉對象，取消另存仍保留編輯。空白未修改及儲存後未變更的分頁依偏好處理 | test_drawn_pages.py、Windows 另存視窗 |
| WORD-01 | OCR、轉 Word、版面 | 四方向掃描頁直接轉可編輯 Word，並與先 OCR 的路徑對照。檢查數字、正文順序、字重、懸掛縮排及指定單頁樣本的實際頁數。原生文字 PDF 另作對照 | test_scan_to_word.py、test_word_export.py、test_rotation_matrix.py |
| WORD-02 | OCR 公文字重 | 見下方混合字級案例。清單長度或正文裡的小字註記不得將主旨及說明改成粗體 | test_letter_body_mixed.py、test_scan_to_word.py |
| CROP-01 | 裁切邊距的自動偵測 | 開啟底色接近白色的圖片（含最右或最下有一條細線、角落有孤立淡點的圖），保留 0 mm 時框線應貼齊圖案，不停在圖片邊緣。四邊都有的框線、灰底圖片、較粗的色帶、深色頁面上的淺色圖、淡色圖案、深色小點與連成線的淡點都算內容，不得切掉 | test_crop.py |
| BATCH-01 | 批次預覽的頁碼、捲軸與翻頁 | 按下一頁後立刻輸入其他頁碼，前一頁的預覽在輸入途中載入完成。輸入的數字不變，按 Enter 後到達該頁，上下頁按鈕仍顯示正確頁碼 | test_editor_browser.py（page_number_being_typed、batch_preview） |
| PERF-01 | 縮圖、閱讀器、組織頁面 | 60、600、1,500 頁未編輯合成檔各測兩次。核對 UID 覆蓋及同步時間，確認沒有退回逐頁搜尋。貼圖及復原後只更新必要縮圖 | test_drawn_pages.py，另用縮圖量測工具 |
| PRINT-01 | 渲染、版面、列印 | 混合直橫頁，核對預覽、指定頁與實印方向。切換印表機確認雙面選項合乎裝置能力，取消系統視窗不得送出工作 | test_printing.py、Windows 實機 |

## WORD-02 的重現與驗收（已修正）

用相同 16 pt 一般字重的主旨與說明，正文下方可加入 10 pt 註記。正本清單亦為 10 pt。從掃描 PDF 直接匯出可編輯 Word，開啟檢查主旨、說明及標題。

| 合成輸入 | 修正前（76be98d）的主旨與說明 | 期望與修正後 |
|---|---|---|
| short-note.pdf，2 行清單與小字註記 | 14 pt 一般 | 一般 |
| long-plain.pdf，12 行清單，無註記 | 14 pt 一般 | 一般 |
| long-note.pdf，12 行清單與小字註記 | 14 pt 粗體，失敗 | 一般 |

原因是選出正文範圍後，比較字級時仍使用整頁的文字量。四種組合的測試已納入專案與 GitHub CI。

```sh
python -m pytest -q tests/test_letter_body_mixed.py
python -m pytest -q tests/test_scan_to_word.py tests/test_word_export.py
```

此案例重點是正文在四種組合中字重一致，標題仍應突出。不要把字級固定為 14 pt。修正後另用 Word 開啟合成檔，檢查一頁的原稿有無跨頁、是否遺漏末行。

## 每輪如何記錄

在 AI_HANDOFF.md 記錄提交 SHA、平台及版本、案例編號、輸入、預期與實際結果、失敗或跳過的原因、修正提交及複測證據。測到新問題時保留能穩定重現的最小合成案例。除非產品行為有意改變，維持原驗收條件，不靠延長等待或改成跳過讓測試通過。
