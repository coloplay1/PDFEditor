# FoldPDF

**離線 Windows PDF 編輯與資料夾批次合併工具**（商用安全開源授權、免安裝綠色版、零檔案外傳）

---

## 立即下載（Windows 10 / 11 免安裝綠色版）

> **免登入 GitHub、免系統管理員權限、解壓即可直接執行**

* **[點此直接下載最新版 FoldPDF（Windows 64 位元免安裝 ZIP）](https://github.com/coloplay1/PDFEditor/releases/latest/download/FoldPDF-win64-portable.zip)**
* **[查看所有歷史版本與更新紀錄（Releases）](https://github.com/coloplay1/PDFEditor/releases)**

### 快速上手（3 步驟）
1. 下載上方 `FoldPDF-win64-portable.zip` 並解壓縮到固定資料夾（例如 `D:\Tools\FoldPDF\`）。
2. 直接雙擊資料夾內的 **`FoldPDF.exe`** 即可使用（採用資料夾免安裝結構，避免單檔封裝被防毒誤攔或閃退）。
3. 開啟後切換到「**設定與右鍵整合**」分頁，一鍵啟用：
   * **右鍵「傳送到 → FoldPDF 合併成 PDF」**（推薦：資料夾多選多個檔案一次合併）
   * **檔案總管右鍵選單**（寫入目前使用者設定，無須管理員權限）

---

## 核心特色（v0.1.0 — Phase 1）

* **頁面檢視與非破壞性編輯**
  * 高速渲染大檔預覽、縮圖側邊欄拖曳重排順序
  * 單頁／多選頁面旋轉（左轉／右轉 90°）、刪除、插入空白頁、插入其他 PDF／圖片／Office 檔案
  * 支援復原／重做（`Ctrl+Z` / `Ctrl+Y`），存檔前絕不破壞原檔
* **資料夾多選批次合併中心**
  * 支援 **PDF + 圖片（PNG/JPG/BMP/TIFF/WebP）+ Office（Word/Excel/PPT）** 混合合併
  * 自然數字檔名排序（`doc2` 自動排在 `doc10` 前面）、修改時間排序、拖曳微調順序、自動以檔名建立 PDF 書籤
  * **Windows 檔案總管整合（免管理員權限）**：搭配單一實例聚合機制，多選檔案合併不會彈出一堆視窗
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
