<p align="center">
  <img src="brand/GitHub-Banner.png" alt="FoldPDF — 離線 Windows PDF 編輯與資料夾批次合併工具" width="100%" />
</p>

# FoldPDF

**輕量、專業、高效率的 Windows 11 風格離線 PDF 編輯與資料夾批次合併工具**（商用安全開源授權、支援深淺色模式、零檔案外傳）

---

## 立即下載（Windows 10 / 11）

> **免登入 GitHub、免系統管理員權限、完全離線運作**（安裝版與免安裝版介面完全相同，皆為獨立 Windows 桌面視窗）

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

## 核心特色（v0.2.0）

* **現代化 Windows 11 Fluent Design 桌面體驗**
  * 獨立桌面視窗（Edge WebView2，無瀏覽器網址列與分頁）＋ 原生開啟／另存對話框
  * 完整支援 **淺色／深色／跟隨系統模式** 與 **減少動態效果** 設定
  * 統一品牌識別（`#00B8A5` 薄荷青 × `#00695F` 孔雀綠 × `#0B2239` 深藍）、8px 間距系統與高 DPI 清晰預覽
  * 左側 **頁面縮圖／書籤** 雙切換、中央乾淨閱讀區、右側 **可收合屬性設定面板**、底部頁碼與縮放狀態列
  * 非阻擋式 960ms 摺紙展開啟動畫面，以及開啟、合併、分割、儲存打勾品牌微動畫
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
pytest -v
python -m foldpdf --browser
```

後續功能規劃（批註工具、公司印章庫、手寫簽名、表單填寫、輕度改字、真塗黑與離線繁中 OCR）請見 [ROADMAP.md](ROADMAP.md)。
