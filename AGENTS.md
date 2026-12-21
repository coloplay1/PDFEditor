# FoldPDF 專案接手指引

本專案是 [coloplay1/PDFEditor](https://github.com/coloplay1/PDFEditor) 的 Windows 離線 PDF 編輯器 FoldPDF。以繁體中文（台灣）溝通，說明實際操作、驗證結果與限制。

## 新對話先做什麼

1. 讀 [AI_HANDOFF.md](AI_HANDOFF.md)、[ROADMAP.md](ROADMAP.md)、[README.md](README.md) 及 `releases/` 內對應版本的更新說明（`releases/RELEASE-<版本>.md`）。以使用者最新交代為準。
2. 核對所在分支、未提交變更、GitHub main、[進行中的 PR](https://github.com/coloplay1/PDFEditor/pulls)、[Actions](https://github.com/coloplay1/PDFEditor/actions) 和 [最新正式版](https://github.com/coloplay1/PDFEditor/releases/latest)。版本字串、PR 合併、Windows 建置和正式發布是不同進度。
3. 若版本已發布，從交接檔的下一步繼續。若仍有 PR 或 CI 在執行，先檢查原工作，避免重複開 PR、推標籤或發布。若只有本機副本，先比對遠端檔案，保留未修改的圖示、字型與使用者變更。

## 開發慣例

- 文件處理維持本機離線。測試和公開文件使用合成資料，不提交真實文件、個人路徑、簽名或存取憑證。
- 保留非破壞性編輯、復原與重做、取消儲存與異常中斷復原。改字會遮蓋原文，機密資料移除另用永久塗黑。
- 修正問題時加入能重現問題的測試。更新版本時同步版本檔、說明、路線圖和交接紀錄。發布前確認本次授權範圍。
- 每輪結束更新交接檔，記下本次改動、測試、未完成事項與相關連結。未量測的效益或尚未核定的功能請標成待驗證或建議。
