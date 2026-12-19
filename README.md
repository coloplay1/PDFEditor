<p align="center">
  <img src="brand/GitHub-Banner.png" alt="FoldPDF — 離線 Windows PDF 編輯與資料夾批次合併工具" width="100%" />
</p>

# FoldPDF

**輕量、專業、高效率的 Windows 11 風格離線 PDF 編輯與資料夾批次合併工具**（商用安全開源授權、支援深淺色模式、零檔案外傳）

---

## 立即下載（Windows 10 / 11）

> **免登入 GitHub、免系統管理員權限、文件可完全離線處理**（安裝版與免安裝版介面完全相同，皆為獨立 Windows 桌面視窗）

| 版本 | 適用對象 | 直接下載（最新版） |
| :--- | :--- | :--- |
| **安裝版（推薦）** | 一般同仁使用：安裝精靈自動固定路徑、建立桌面捷徑，並**自動啟用檔案總管右鍵選單**（不需管理員權限） | **[下載 FoldPDF-Setup.exe](https://github.com/coloplay1/PDFEditor/releases/latest/download/FoldPDF-Setup.exe)** |
| **免安裝綠色版** | 習慣免安裝或 IT 備用：解壓縮後直接雙擊 `FoldPDF.exe` 即可開啟獨立桌面視窗 | **[下載 FoldPDF-win64-portable.zip](https://github.com/coloplay1/PDFEditor/releases/latest/download/FoldPDF-win64-portable.zip)** |

* **[查看所有歷史版本與更新紀錄（Releases）](https://github.com/coloplay1/PDFEditor/releases)**

### 右鍵選單快速使用
安裝完成後（或免安裝版於「**設定與整合**」一鍵啟用後）：
* 對單一 `.pdf` 按右鍵 → **使用 FoldPDF 開啟與編輯**
* 在資料夾框選多個檔案（支援 **PDF + 圖片 + Word / Excel / PowerPoint 混合多選**）按右鍵 → **在 FoldPDF 中合併檔案...**
* 一次選取超過 15 個檔案時，按右鍵 → **傳送到 → FoldPDF 合併成 PDF**，或直接對整個資料夾按右鍵 → **在 FoldPDF 中合併資料夾內檔案...**

---

## 核心特色（v0.9.3）

* **[v0.9.3 手動更新與操作改善](RELEASE-0.9.3.md)**　按 F1 → 檢查更新 → 下載更新 → 重新啟動並更新。桌面版拖入文件可保留最近紀錄，匯出 Word 可直接複選頁碼，修正關閉分頁的排版。
* 舊版請先下載本版一次。程式不會在啟動時檢查更新。手動更新使用 GitHub 官方專案的正式發布檔，檢查下載大小與 SHA-256。企業環境可在啟動前設定環境變數 `FOLDPDF_DISABLE_UPDATES=1` 停用線上更新。

* **[v0.9.2 Word 表格與段落改善](RELEASE-0.9.2.md)**　支援矩形合併儲存格、灰底表頭與雙欄文字，改善中英文段落換行及編號清單，匯出後可查看辨識統計。

* **[v0.9.1 PDF 轉 Word](RELEASE-0.9.1.md)**　「檔案 → 匯出為 → Word 文件」可離線轉成 DOCX，無須安裝 Office。可將繁中段落和規則格線表格轉成可編輯內容，掃描頁可使用 OCR。若需保留簽名或複雜版面，可選擇整頁圖片模式。

* **[v0.9.0 更新說明與快捷鍵](RELEASE-0.9.0.md)**　左上角「檔案」可新增、開啟、另存、儲存全部、匯出與查看文件資訊。右上角齒輪再按一次會回到原工具。
* **列印預覽**　在「組織頁面」選好頁面後按 `Ctrl+P`，可逐頁預覽、自訂範圍、篩選奇偶頁並決定是否包含未儲存的批註和簽名。

* **[v0.8.0 更新說明及本機資料注意事項](RELEASE-0.8.0.md)**　組織頁面可指定插頁位置、連續旋轉多頁。支援復原草稿、離開前檢查各分頁、釘選最近文件、自訂工具列與簽名管理。

* **[v0.7.2 更新說明](RELEASE-0.7.2.md)**　右側預設顯示工具圖示。按 ⇔ 展開名稱與搜尋，按側邊箭頭收合工具列。
* **[v0.7.1 更新說明](RELEASE-0.7.1.md)**　重新開啟會保留色彩主題。點右上角「說明」或按 F1，查看聯絡方式、環境與授權資訊及快捷鍵。
* **[v0.7.0 更新說明](RELEASE-0.7.0.md)**　雙擊原地改字，選取段落後可即時變更格式。左側切換工具，右上角查看歷史紀錄，Ctrl+S 直接儲存。
* **輕度改字**採遮罩覆寫。原始文字仍可被搜尋或複製，處理機密內容請使用永久塗黑。


* **經典高效率桌面介面 × FoldPDF 品牌識別**
  * 超薄雙排頂部設計（分頁列 ＋ 開檔／存檔／**列印**／直跳頁碼／縮放／適合頁寬與整頁）
  * **左側縮圖／書籤欄預設收合**、**右側經典可搜尋垂直工具快速列（可收合）**，將最大畫面留給文件閱讀
  * **預覽優先工作流**：合併、浮水印、頁碼、壓縮、抽取頁面後皆直接載入即時預覽（支援 `Ctrl+Z` 復原），確認滿意後再列印或儲存，不強制彈出下載
  * **組織頁面全景網格模式**：多頁大縮圖拖曳重排、批次旋轉、刪除、插頁與抽取預覽
  * 完整支援 **淺色／深色／跟隨系統模式**、**減少動態效果** 與 960ms 非阻擋摺紙展開啟動畫面
* **非破壞性頁面管理**
  * 縮圖拖曳重排順序、單頁／多選旋轉、刪除、插入空白頁、插入其他 PDF／圖片／Office 檔案
  * 支援復原／重做（`Ctrl+Z` / `Ctrl+Y`），存檔前絕不破壞原檔
* **資料夾多選批次合併中心**
  * 支援 **PDF + 圖片（PNG/JPG/BMP/TIFF/WebP）+ Office（Word/Excel/PPT）** 混合合併
  * 自然數字檔名排序（`doc2` 自動排在 `doc10` 前面）、修改時間排序、拖曳微調順序、自動以檔名建立 PDF 書籤
  * 單一實例聚合機制＋獨立子行程 Office 轉檔隔離保護，穩定不閃退
* **檔案工具箱**
  * 拆分／抽取指定頁碼範圍（如 `1-3, 5, 8-10`）與依固定頁數批次拆分（ZIP）
  * 繁體中文文字浮水印（支援平鋪、透明度、角度、顏色）與圖片浮水印
  * 頁碼與頁首頁尾（支援 `{n}` 與 `{total}` 範本）
  * 三段 PDF 壓縮瘦身（無損最佳化／辦公均衡／掃描檔高度壓縮）
  * AES-256 密碼保護（可設列印／複製／修改權限）與密碼解除
  * PDF 匯出為高畫質 PNG / JPG 圖片（ZIP）

## 品牌素材與商用授權合規

* 完整向量標誌、多解析度 Windows ICO（16–256px）、啟動畫面與 Banner 位於 [`brand/`](brand/) 目錄，色彩規範集中管理於 [`brand/tokens.json`](brand/tokens.json)。
* 本專案採用 [MIT License](LICENSE)，所有第三方底層元件皆採寬鬆商用授權（MIT / Apache-2.0 / BSD / MPL-2.0 / SIL OFL 1.1），**不包含 GPL 或 AGPL 元件**，詳見 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)。
* **完全本機離線運作**：本機 API 僅綁定 `127.0.0.1` 並以一次性隨機 Token 驗證，檔案絕不上傳雲端。

## 本機開發與測試

```bash
python -m venv .venv
# Linux / macOS: source .venv/bin/activate
# Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python scripts/download_fonts.py --strict
pytest -v
python -m foldpdf --browser
```

後續功能規劃（批註工具、公司印章庫、手寫簽名、表單填寫、輕度改字、真塗黑與離線繁中 OCR）請見 [ROADMAP.md](ROADMAP.md)。
