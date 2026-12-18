# FoldPDF

**離線 Windows PDF 編輯與資料夾批次合併工具**（商用安全開源授權、獨立桌面視窗、零檔案外傳）

---

## 立即下載（Windows 10 / 11）

> **免登入 GitHub、免系統管理員權限、完全離線運作**（安裝版與免安裝版介面完全相同，皆為獨立 Windows 桌面視窗）

| 版本 | 適用對象 | 直接下載（最新版） |
| :--- | :--- | :--- |
| **安裝版（推薦）** | 一般同仁使用：安裝精靈自動固定路徑、建立桌面捷徑，並**自動啟用檔案總管右鍵選單**（不需管理員權限） | **[下載 FoldPDF-Setup.exe](https://github.com/coloplay1/PDFEditor/releases/latest/download/FoldPDF-Setup.exe)** |
| **免安裝綠色版** | 習慣免安裝或 IT 備用：解壓縮後直接雙擊 `FoldPDF.exe` 即可開啟獨立桌面視窗 | **[下載 FoldPDF-win64-portable.zip](https://github.com/coloplay1/PDFEditor/releases/latest/download/FoldPDF-win64-portable.zip)** |

* **[查看所有歷史版本與更新紀錄（Releases）](https://github.com/coloplay1/PDFEditor/releases)**

### 右鍵選單快速使用
安裝完成後（或免安裝版於「**設定與右鍵整合**」一鍵啟用後）：
* 對單一 `.pdf` 按右鍵 → **使用 FoldPDF 開啟與編輯**
* 在資料夾框選多個檔案（支援 **PDF + 圖片 + Word / Excel / PowerPoint 混合多選**）按右鍵 → **在 FoldPDF 中合併檔案...**
* 一次選取超過 15 個檔案時，按右鍵 → **傳送到 → FoldPDF 合併成 PDF**，或直接對整個資料夾按右鍵 → **在 FoldPDF 中合併資料夾內檔案...**

---

## 核心特色（v0.1.1 — Phase 1）

* **獨立桌面視窗與非破壞性頁面編輯**
  * 使用 Windows 內建 Edge WebView2 顯示獨立桌面視窗（無瀏覽器網址列與分頁）與原生開啟／另存對話框
  * 高速渲染大檔預覽、縮圖側邊欄拖曳重排順序
  * 單頁／多選頁面旋轉（左轉／右轉 90°）、刪除、插入空白頁、插入其他 PDF／圖片／Office 檔案
  * 支援復原／重做（`Ctrl+Z` / `Ctrl+Y`），存檔前絕不破壞原檔
* **資料夾多選批次合併中心**
  * 支援 **PDF + 圖片（PNG/JPG/BMP/TIFF/WebP）+ Office（Word/Excel/PPT）** 混合合併
  * 自然數字檔名排序（`doc2` 自動排在 `doc10` 前面）、修改時間排序、拖曳微調順序、自動以檔名建立 PDF 書籤
  * **單一實例聚合機制**：多選檔案按右鍵合併時自動集中到同一個排序視窗，絕不跳出一堆視窗
  * **防閃退隔離**：Office 轉檔於獨立子行程執行並具逾時保護，單一異常檔案不會拖垮主程式
* **檔案工具箱**
  * 拆分／抽取指定頁碼範圍（如 `1-3, 5, 8-10`）與依固定頁數批次拆分（ZIP）
  * 繁體中文文字浮水印（支援平鋪、透明度、角度、顏色）與圖片浮水印
  * 頁碼與頁首頁尾（支援 `{n}` 與 `{total}` 範本）
  * 三段 PDF 壓縮瘦身（無損最佳化／辦公均衡／掃描檔高度壓縮）
  * AES-256 密碼保護（可設列印／複製／修改權限）與密碼解除
  * PDF 匯出為高畫質 PNG / JPG 圖片（ZIP）

## 商用授權與資安合規

* 本專案採用 [MIT License](LICENSE)。
* 所有第三方底層元件皆採寬鬆商用授權（MIT / Apache-2.0 / BSD / MPL-2.0 / SIL OFL 1.1），**不包含 GPL 或 AGPL 元件**，詳見 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)。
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

後續規劃（Phase 2 批註／印章庫／簽名／表單／輕度改字，Phase 3 敏感資料真塗黑與離線繁中 OCR）請見 [ROADMAP.md](ROADMAP.md)。
