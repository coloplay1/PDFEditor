# FoldPDF

**離線 Windows PDF 編輯與資料夾批次合併工具**（商用安全開源授權、免安裝綠色版、零檔案外傳）

FoldPDF 專為企業與日常辦公情境打造，提供直覺的繁體中文操作介面，讓同仁無須付費商用授權即可完成日常 PDF 頁面整理、資料夾多選批次合併（含 Word / Excel / PowerPoint 與圖片）、浮水印、頁碼、壓縮、AES-256 加密解密與格式轉換。

## 核心特色（v0.1.0 — Phase 1）

* **頁面檢視與非破壞性編輯**
  * 高速渲染大檔預覽、縮圖側邊欄拖曳重排順序
  * 單頁／多選頁面旋轉（左轉／右轉 90°）、刪除、插入空白頁、插入其他 PDF／圖片／Office 檔案
  * 支援復原／重做（`Ctrl+Z` / `Ctrl+Y`），存檔前絕不破壞原檔
* **資料夾多選批次合併中心**
  * 支援 **PDF + 圖片（PNG/JPG/BMP/TIFF/WebP）+ Office（Word/Excel/PPT）** 混合合併
  * 自然數字檔名排序（`doc2` 自動排在 `doc10` 前面）、修改時間排序、拖曳微調順序、自動以檔名建立 PDF 書籤
  * **Windows 檔案總管整合（免管理員權限）**：內建一鍵註冊「右鍵 → 傳送到 → FoldPDF 合併成 PDF」與右鍵選單，搭配單一實例聚合機制，多選檔案不會彈出一堆視窗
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

## 下載 Windows 免安裝綠色版

請前往本儲存庫的 **Actions → Build Windows Portable**（或 **Releases**）下載 `FoldPDF-v0.1.0-win64-portable.zip`：
1. 解壓縮整個資料夾（例如 `D:\Tools\FoldPDF\`）。
2. 直接雙擊 `FoldPDF.exe` 即可使用（採用 `--onedir` 資料夾結構，避免單檔封裝每次解壓被防毒攔截或閃退）。
3. 開啟後可到「**設定與右鍵整合**」一鍵啟用 Windows 檔案總管多選合併。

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
