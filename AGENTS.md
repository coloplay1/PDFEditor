# FoldPDF 專案接手指引

本專案是 [coloplay1/PDFEditor](https://github.com/coloplay1/PDFEditor) 的 Windows 離線 PDF 編輯器 FoldPDF。以繁體中文（台灣）溝通，說明實際操作、驗證結果與限制。

## 新對話先做什麼

1. 讀 [AI_HANDOFF.md](AI_HANDOFF.md)、[ROADMAP.md](ROADMAP.md)、[README.md](README.md) 及 `releases/` 內對應版本的更新說明（`releases/RELEASE-<版本>.md`）。以使用者最新交代為準。
2. 核對所在分支、未提交變更、GitHub main、[進行中的 PR](https://github.com/coloplay1/PDFEditor/pulls)、[Actions](https://github.com/coloplay1/PDFEditor/actions) 和 [最新正式版](https://github.com/coloplay1/PDFEditor/releases/latest)。版本字串、PR 合併、Windows 建置和正式發布是不同進度。
3. 若版本已發布，從交接檔的下一步繼續。若仍有 PR 或 CI 在執行，先檢查原工作，避免重複開 PR、推標籤或發布。若只有本機副本，先比對遠端檔案，保留未修改的圖示、字型與使用者變更。

## 修改程式前先確認

0. 先讀 [ARCHITECTURE.md](ARCHITECTURE.md)（共用介面）、[BASELINE.md](BASELINE.md)（不可改變的行為）與 [REGRESSION.md](REGRESSION.md)（歷史問題與該測什麼）。
1. 目前的正式版本與穩定基準，以及本次修改涉及哪些模組（見 ARCHITECTURE.md 第 5 節）。
2. 有沒有現成的共用函式可用。相同的座標轉換、歷史或存檔邏輯不再另寫一份。
3. 是否碰到 ARCHITECTURE.md 第 2 節或交接檔列出的已修正問題。
4. 先跑 `python scripts/check.py related`（受影響的測試），合併與發布前才跑 `full`。`quick` 不開瀏覽器。
5. 只做需求內的最小變更。大型功能拆成可以獨立測試與還原的小型提交。

確認是 BUG 時，先寫出會失敗的測試再修正，並在 REGRESSION.md 補上案例。不為了讓測試通過而放寬標準或增加等待時間。未經使用者確認，不得降低既有驗收標準，也不得更改 BASELINE.md 登記的正式基準。

## 新增工具時使用的共用介面

- **座標**：一律用「看到的頁面」的 0～1 比例座標，不含縮放。要畫到頁面上的內容走 `_merge_overlay_onto_pdf()`，不自行處理 `/Rotate` 或 CropBox。需要換算旋轉時用 `page_turn.py` 的函式。編輯器內用 `pageFor()` 與 `shownBox()`。
- **套用**：畫面用 `apiPost("/api/tools/…")`，它會先寫入未存的編輯並處理頁面編號。伺服器用 `session.replace_with_pdf()`，物件才會跟著頁面，也才能復原。
- **辨識文字**：需要由左到右的文字時用 `upright_text_blocks()`，不要自己再呼叫 OCR，並把圖片與編輯位置一起轉正。不要自行由外框推算字級或排序。
- **旋轉**：自己收集頁面或物件時，先 `await turnsSettled()`，回傳 `false` 就停止。走 `apiPost("/api/tools/…")` 的工具已經包含。不要用固定延遲。
- **預覽**：只改變畫面。不得呼叫復原、重做或寫入文件來做預覽，可參考 `before_view.js`。
- **結果訊息**：用 `showResult()`，待另存的檔案用 `addWaitingFile()`，換文件與關閉時會自動收起。
- **工具自己的復原按鈕**：只有目前的歷史步驟是自己的操作時才可按。
- **測試**：在 `tests/test_rotation_matrix.py` 的 `TOOLS` 加一行，再加上工具自己的功能測試。

## 開發慣例

- 文件處理維持本機離線。測試和公開文件使用合成資料，不提交真實文件、個人路徑、簽名或存取憑證。
- 保留非破壞性編輯、復原與重做、取消儲存與異常中斷復原。改字會遮蓋原文，機密資料移除另用永久塗黑。
- 修正問題時加入能重現問題的測試。更新版本時同步版本檔、說明、路線圖和交接紀錄。發布前確認本次授權範圍。
- 每輪結束更新交接檔，記下本次改動、測試、未完成事項與相關連結。未量測的效益或尚未核定的功能請標成待驗證或建議。
