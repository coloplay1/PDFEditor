# FoldPDF 開發交接

更新日期為 2027-01-03（台灣）。最新版為 **[v1.1.21](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.21)**（使用者 2027-01-02 23:06 核准，台灣時間 2027-01-03 00:03 發布，[PR #65](https://github.com/coloplay1/PDFEditor/pull/65)，合併 7588318，[Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/53319952249)）。三份下載檔案已回下載核對 SHA-256。**Store 套件 1.1.21.0** 已由 [build-store](https://github.com/coloplay1/PDFEditor/actions/runs/53321852092) 建置並通過安裝測試，由使用者自行送審，結果尚待回報（1.1.20.0 與 1.1.18.0 的上架狀態也尚待回報）。實際發布狀態請用下列連結核對，避免只憑文件日期推斷。

**`after-1.1.21` 分支（未發布、未合併）**：批次處理輸入頁碼時，若前一頁的預覽剛好載入完成，輸入到一半的數字會被改回目前頁碼。v1.1.20 就有這個問題，發布 v1.1.21 前的 GitHub Test 53316037844 第一次執行時偶然發現，因已核准的內容不再改動程式，所以留到這個分支修正（`batch_preview.js` 的 `typing`）。重現測試為 `test_a_page_number_being_typed_stays_when_a_preview_arrives`，修正前失敗、修正後通過。版本號尚未更新。

**下一步**：使用者上班後以實體印表機測試 v1.1.20 的雙面、換印表機與系統列印視窗，有問題先修。v1.1.21 也由使用者 2027-01-02 23:06 核准發布。之後依規劃進行 v1.1.22（物件旋轉與手冊教學），再之後是「掃描檔處理」。新增功能目前依使用者指示暫停。v1.1.20 由使用者 2027-01-01 22:18 核准上架。

**列印介面需求**（使用者 2026-12-31 20:49）：很多使用者習慣按右上角的 X 關閉列印。希望列印介面縮小、不要蓋滿視窗，列印項目由左側移到右側。目前的畫面是 WebView2 內建的列印預覽（`printing.py` 呼叫 `window.print()`），版面無法由程式調整，也沒有自己的 X。方向是改用 FoldPDF 自己的列印視窗：左側預覽、右側印表機、份數、範圍、色彩、雙面與紙張，右上角有 X，並保留「使用系統列印視窗」。現有的「進階列印選項」已是左預覽、右選項，可作為基礎。待評估：列舉 Windows 印表機與直接送印的方式（WebView2 `Print` 只印最上層文件，或以 PDFium 輸出到印表機）。

[原始碼](https://github.com/coloplay1/PDFEditor/tree/main) · [線上使用手冊](https://coloplay1.github.io/PDFEditor/) · [PR](https://github.com/coloplay1/PDFEditor/pulls?q=is%3Apr+v1.1.16) · [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/workflows/build-windows.yml) · [v1.1.15 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.15) · [最新版本](https://github.com/coloplay1/PDFEditor/releases/latest)

## 目前在做什麼

Colo 規劃一套讓一般辦公人員與 IT 人員在 Windows 10／11 使用的輕量 PDF 編輯器。重點是操作直覺、離線處理、繁體中文、檔案總管整合，以及避免長期使用後記憶體與磁碟佔用持續增加。更新由使用者在「說明」手動啟動。請保留安裝版與免安裝版兩種發行形式。

- v0.9.3 加入手動更新並改善拖入檔案紀錄、關閉分頁與 Word 選頁。v0.9.4 加入行內改字、新分頁按鈕和核准章自訂日期。
- [v0.9.5](releases/RELEASE-0.9.5.md) 已用於繁中 OCR 和單行重新辨識。「帳」「聯」可能誤辨或漏字，先區分原 PDF 隱藏文字層、OCR 結果和替代字型。舊計畫中的效能項目改由 v0.9.6 開始。
- v0.9.6 合併使用者回報的文字框裁字修正、第一階段資源管理及交接文件。這次修正處理編輯框與排版，沿用 v0.9.5 的辨識模型。
- [v0.9.6](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.6) 已經由 [PR #12](https://github.com/coloplay1/PDFEditor/pull/12) 合併，兩個 Windows 下載檔均通過[回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50562745582)。
- v0.9.7 加入「＋」左側分隔線與「不儲存並更新」，同時改善長文件預覽、閒置輪詢、過期下載、合併副本及日誌。由 v0.9.6 升級時仍是舊版視窗。要測試新選項請用模擬的後續更新，避免在真實文件上放棄變更。
- [v0.9.8](releases/RELEASE-0.9.8.md) 加入全文搜尋、拖選複製、改字比對原稿、分頁操作和閱讀頁碼。使用者另回報 v0.9.7 從首頁「最近開啟」進入 PDF 後右側工具列消失，本版一併修正。
- [v0.9.9](releases/RELEASE-0.9.9.md) 將搜尋取代、跨文件拖曳複製、分頁快捷鍵及右鍵選單與前兩次修正一起發行。基準為 [PR #14](https://github.com/coloplay1/PDFEditor/pull/14) 的 v0.9.8。

- [v0.9.9](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.9) 已由 [PR #15](https://github.com/coloplay1/PDFEditor/pull/15) 合併，兩個 Windows 檔案通過[回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50592791351)。
- [v0.9.10](releases/RELEASE-0.9.10.md) 依使用者確認，將改字縮放、格式刷、圖片擷取、閱讀位置和常用章合併發布。後續仍須量測 Windows 效能與空間使用。
- [v0.9.11](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.11) 已完成發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50619321619)。
- [v0.9.12](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.12) 已由 [PR #18](https://github.com/coloplay1/PDFEditor/pull/18) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50627797500)。
- [v0.9.13](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.13) 已由 [PR #19](https://github.com/coloplay1/PDFEditor/pull/19) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50632107420)，使用者實機測試正常。
- [v0.9.14](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.14) 已由 [PR #20](https://github.com/coloplay1/PDFEditor/pull/20) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50636273236)。
- [v0.9.15](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.15) 已由 [PR #21](https://github.com/coloplay1/PDFEditor/pull/21) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50689291933)。
- [v0.9.16](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.16) 已由 [PR #22](https://github.com/coloplay1/PDFEditor/pull/22) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50704145317)。
- [v0.9.17](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.17) 已由 [PR #23](https://github.com/coloplay1/PDFEditor/pull/23) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50706527204)。
- [v0.9.18](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.18) 已由 [PR #24](https://github.com/coloplay1/PDFEditor/pull/24) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50712599662)。
- [v0.9.19](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.19) 已由 [PR #25](https://github.com/coloplay1/PDFEditor/pull/25) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50719726092)。
- [v0.9.20](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.20) 已由 [PR #26](https://github.com/coloplay1/PDFEditor/pull/26) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50727195771)。
- [v0.9.21](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.21) 已由 [PR #27](https://github.com/coloplay1/PDFEditor/pull/27) 合併發布，Windows 建置及回下載驗證通過。
- [v0.9.22](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.22) 已由 [PR #28](https://github.com/coloplay1/PDFEditor/pull/28) 合併發布，Windows 建置及回下載驗證通過。
- [v0.9.23](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.23) 已由 [PR #29](https://github.com/coloplay1/PDFEditor/pull/29) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50762723276)。
- [v0.9.24](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.24) 已由 [PR #30](https://github.com/coloplay1/PDFEditor/pull/30) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50781795524)。
- [v0.9.25](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.25) 已由 [PR #31](https://github.com/coloplay1/PDFEditor/pull/31) 合併發布，兩個 Windows 檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50793928626)。
- [v1.0.0](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.0) 已由 [PR #32](https://github.com/coloplay1/PDFEditor/pull/32) 合併發布，Windows 建置（[run #50808163181](https://github.com/coloplay1/PDFEditor/actions/runs/50808163181)）與三份下載檔案均已完成驗證。
- [v1.0.1](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.1) 已由 [PR #33](https://github.com/coloplay1/PDFEditor/pull/33) 合併發布，三份 Windows 下載檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50817761533)。
- [v1.0.2](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.2) 已由 [PR #34](https://github.com/coloplay1/PDFEditor/pull/34) 合併發布，三份 Windows 下載檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50825778838)。
- [v1.0.3](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.3) 已由 [PR #35](https://github.com/coloplay1/PDFEditor/pull/35) 合併發布，三份 Windows 下載檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50831551873)。
- [v1.0.4](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.4) 已由 [PR #36](https://github.com/coloplay1/PDFEditor/pull/36) 合併發布，三份 Windows 下載檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50911847329)。
- [v1.0.5](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.5) 已由 [PR #37](https://github.com/coloplay1/PDFEditor/pull/37) 合併發布，三份 Windows 下載檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/50935785181)。
- [v1.0.6](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.6) 已由 [PR #38](https://github.com/coloplay1/PDFEditor/pull/38) 合併發布，三份下載檔案可公開下載，建置紀錄本輪未核對。
- [v1.0.7](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.7) 已由 [PR #39](https://github.com/coloplay1/PDFEditor/pull/39) 合併發布，三份下載檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/51017533586)。
- [v1.0.8](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.8) 已由 [PR #40](https://github.com/coloplay1/PDFEditor/pull/40) 合併發布，三份下載檔案通過 [Windows 建置與回下載驗證](https://github.com/coloplay1/PDFEditor/actions/runs/51096989724)。使用者選擇「分割空著一側時，開啟檔案一律成為獨立分頁」，取代 v1.0.7 自動補空位的做法。
- [v1.0.9](https://github.com/coloplay1/PDFEditor/releases/tag/v1.0.9) 已由 [PR #41](https://github.com/coloplay1/PDFEditor/pull/41) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51220675291)與回下載驗證。
- [v1.1.0](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.0) 已由 [PR #42](https://github.com/coloplay1/PDFEditor/pull/42) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51259415641)與回下載驗證。
- [v1.1.1](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.1) 已由 [PR #43](https://github.com/coloplay1/PDFEditor/pull/43) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51295817327)與回下載驗證。使用者回報的「關閉的分頁又出現」是否為同一原因，尚未確認。
- [v1.1.2](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.2) 已由 [PR #44](https://github.com/coloplay1/PDFEditor/pull/44) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51352517473)與回下載驗證。使用者回報貼上的截圖會變大。
- [v1.1.3](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.3) 已由 [PR #45](https://github.com/coloplay1/PDFEditor/pull/45) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51371698725)與回下載驗證。使用者回報掃描檔修正後按「截圖」會重新處理整份文件。
- [v1.1.4](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.4) 已由 [PR #46](https://github.com/coloplay1/PDFEditor/pull/46) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51483499347)與回下載驗證。
- [v1.1.5](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.5) 已由 [PR #47](https://github.com/coloplay1/PDFEditor/pull/47) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51500548497)與回下載驗證。依檔案大小拆分僅為建議，尚未核定。
- [v1.1.6](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.6) 已由 [PR #48](https://github.com/coloplay1/PDFEditor/pull/48) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51570747695)與回下載驗證。
- [v1.1.7](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.7) 已由 [PR #49](https://github.com/coloplay1/PDFEditor/pull/49) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51877892125)與回下載驗證。
- [v1.1.8](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.8) 已由 [PR #50](https://github.com/coloplay1/PDFEditor/pull/50) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51969275617)與回下載驗證。
- [v1.1.9](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.9) 已由 [PR #51](https://github.com/coloplay1/PDFEditor/pull/51) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/52070185980)與回下載驗證。
- [v1.1.10](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.10) 已由 [PR #52](https://github.com/coloplay1/PDFEditor/pull/52) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/52112059318)與回下載驗證。
- [v1.1.11](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.11) 已由 [PR #54](https://github.com/coloplay1/PDFEditor/pull/54) 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/52242573658)與回下載驗證。內容：**[v1.1.11](releases/RELEASE-1.1.11.md)**：使用者測試時指出合併後出現兩個「儲存」，並要求合併後保留右側清單、以拖曳取代箭頭、有變更時提示重新合併，以及修正關閉縮圖畫面後清單被清空。提示列（`preview-banner`）全面移除儲存與列印；`syncMergeStatus` 判斷預覽與清單是否一致；`MergeQueue.keep()` 對未變更的清單保留「已合併」狀態，下次右鍵合併仍是新清單。使用者的發布方式：GitHub 版先更新，累積幾次小更新後再送 Microsoft Store。
- [v1.1.12](https://github.com/coloplay1/PDFEditor/releases/tag/v1.1.12) 已由 [PR #56](https://github.com/coloplay1/PDFEditor/pull/56) 於 2026-12-29 合併發布，三份下載檔案通過 [Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/52450227434)，回下載的 SHA-256 與發布頁相同。內容（[更新說明](releases/RELEASE-1.1.12.md)）：公司使用者開始使用後回報的問題。
  - **選取範圍偏移**：`_build_reader_segments()` 原本把字和後面的空隙當成一段，瀏覽器按自己字型的空白寬度分配，字就被擠向左邊。現在空隙自成一段，字的位置與 PDF 相同。測試 `tests/test_letter_places.py`（舊程式偏移約四分之一個字）。使用者回報與螢幕解析度有關，測試中 1、1.5 倍密度結果相同，待使用者在原本的電腦確認。
  - **找不到標楷體**：`_build_font_catalog()` 每個資料夾只收前 160 套，`kaiu.ttf` 按字母排在後面。已取消上限。`document_font_name()` 處理 Big5 字型名稱。使用者指定：先用文件本身的字型，沒有就以標楷體或新細明體為預設（`match_font()`、`default_font()`）；看得出是黑體的用微軟正黑體。一行的字型以中文字為準（`_leading_letter()`），電腦沒有時字型框顯示文件的字型名稱（`font_here`、`ownFontName()`）。文字框預設用該頁文字的字型（`findPageFont()`、`fontForNewText()`）。Windows 測試機安裝標楷體後，三套都找得到。
  - **整段改字**（使用者要求像 Word 一樣框選整段、邊打邊換行，2026-12-29 同意製作）：`foldpdf/paragraphs.py` 的 `add_paragraphs()` 隨 `/text_blocks` 回傳每一段的行、右邊界、字寬與下方可多出的行數；`foldpdf/web/paragraph.js` 的 `lay()` 把文字重新排到各行，`tests/paragraph_flow.js` 以 Node 驗證（含 3,000 次隨機修改不掉字）。一律從文件原本的各行算起，所以改回原文就沒有變更。前端 `openParagraphEditor()`、`withParagraph()`；多出的文字放進文字框（`below` 記住屬於哪一段），`ended` 記住自己按的換行。清空的行由 `change_line()` 直接移除文字。
  - 旁邊有圖片時，圖片邊緣不是文字的右邊界，因此沒寫滿的行只要不是句尾，仍視為同一段（使用者附截圖回報）。
  - 仍以單行編輯：標題與表格等單行文字（太長時以 `offerWrap()` 詢問）、掃描辨識的行、改過字型或大小的段落、靠右的數字（旋轉的頁面自 v1.1.18 起可整段改字）。「搜尋取代」不換行。
  - **標示複製**：選取文字後的標示（`textmark`）原本固定在文字上。`bindMarks()` 加上 Ctrl 拖曳，複製出來的有 `free`，可移動與縮放。
- **[v1.1.18](releases/RELEASE-1.1.18.md)**（分支 `after-1.1.17`，使用者 2026-12-31 11:04 核准發布）：使用者 2026-12-30 23:06 轉述同事的疑問，禁止修改的文件用 FoldPDF 可以直接改。實測確認 v1.1.17 會忽略限制、存檔後移除限制、另存就讓電子簽章失效，且都沒有提醒。使用者 23:09 同意修正。
  - `foldpdf/protection.py`：`read_protection()` 讀取限制與簽章數，`write_saved()` 把改過的內容放進原檔再以 `encryption=True` 儲存，因此不知道的密碼也能保留，並更新 `/ModDate` 與 XMP。`DocumentSession.original` 是開檔時的原始副本（只有加密或有簽章時才留），沒有修改時直接複製。
  - 伺服器在 `_require_allowed()` 統一檢查，錯誤代碼 `LOCKED`。限制分成 modify、annotate、form、assemble，前端以 `state.doc.limits` 判斷，`askUnlock()` 詢問權限密碼，`setMode()` 與頁面圖層會先擋。分割畫面兩側各依自己的限制。
  - 設有開啟密碼的文件，修改後儲存也會保留密碼（先前會變成沒有密碼）。這是同一段程式的結果，已寫進更新說明，請使用者留意。
  - 抽取、拆分、合併、插入到其他文件與轉存圖片沒有阻擋，產生的新檔沒有限制。「禁止列印」「禁止複製」也沒有阻擋。是否要改由使用者決定，尚未核定。
  - 使用者 23:35 提出右側與上方的「組織頁面」重複，23:36 同意：右側移除，上方改為圖示加文字，寬度 1240px 以下只留圖示，「工具」頁保留。
  - 使用者 23:37 提議「掃描檔修正」改名並與 OCR 合併。已建議合成「掃描檔處理」、分成「校正畫面」與「辨識文字（OCR）」兩個頁籤，放在 v1.1.19，尚未製作。
  - 使用者 2026-12-31 00:18 要求完整的穩定性測試。忙碌時 `test_each_side_of_a_split_has_its_own_limits` 偶發失敗，查出 `renderMainPreview()` 會在滑鼠按住時換掉頁面，正在畫的那一筆消失（所有繪圖工具都會，v1.1.17 以前就有）。現在按住時先記在 `renderLater`，放開後由 `catchUp()` 補做，剛畫好的文字框正在輸入時也會等。
  - 同一輪測試（回應隨機延遲、打亂順序）查出：切換分頁還沒完成時儲存，會存到前一份；「儲存並關閉」遇到待套用的掃描檔修正時，會存錯文件並關掉沒存的那份（v1.1.17 以前就有）。`saveCurrentDocument()` 與 `saveTab()` 現在先等 `tabSwitch`，中途換了文件就停止並提示。
  - 穩定性測試的其他結果：同時處理 6 份文件共 1,800 份沒有閃退或錯誤，每份都檢查限制有保留。單項各重複 240 份，記憶體持平，暫存檔與檔案代碼沒有增加。1,500 個隨機損壞的檔案沒有當機，找到一種沒有頁面卻開啟成功的檔案，現在會提示損壞。瀏覽器模式下，右側文件「儲存並關閉」會中斷下載，已改由主視窗下載（Windows 版不受影響）。工具在工作區 `/tmp/stab`，沒有放進專案。
  - 用獨立工具 pyHanko 以合成憑證驗證：沒有修改時另存的簽章有效，修改後無效。自動測試在 `tests/test_protection.py`。
  - 使用者 2026-12-31 07:45 提供 GPT 對 3a93c8a 的驗收報告（五項），並自行發現旋轉後表單沒有跟著轉；07:50 指出旋轉後改字的指標、字型與方向不對。以下都已修正，回歸測試在 `tests/test_turned_pages.py` 與 `tests/test_protection.py`：
    - **表單**：`foldpdf/form_fields.py` 的 `FormKeeper` 在組頁、拆分、抽取與合併時重建 `/AcroForm`，不在結果裡的頁面，其欄位與內容一併移除，同名欄位加編號。`repair()` 處理舊版已弄丟結構的檔案。`fill_form_fields()` 改用 pikepdf 寫值並自行畫出外觀，寫完重新讀取核對，不符就回報錯誤。`render_page_png(forms=True)` 只用於閱讀、列印與匯出圖片，**比對、OCR 與塗黑的繪圖沒有改變**。
    - **旋轉頁面改字**：`text_turn()` 判斷文字方向，伺服器先把複本轉正再辨識，每一行帶 `turn`。前端把這些行放在整張轉過的 `.turned-sheet` 上（`sheetOf()`、`pageFor()`、`shownBox()`、`along()`、`placeOn()`），寫入時 `_apply_turned()` 轉正、改字、再轉回。直立的頁面走原本的路徑。整段改字在四個方向的結果相同。
    - **疊加內容**：浮水印、頁首頁尾與標註保留頁面的 `/Rotate`，不再把旋轉寫進內容，否則連結與欄位會留在原處。`normalize_page_sizes()` 改為直接縮放原頁面，表單、連結、註解與底紋一起縮放。
    - **儲存失敗**：`/api/doc/save` 的中間檔在成功、取消或失敗時都會清除。
    - **簽章提醒**：復原到原始內容後再修改，會重新提醒（`signature_told`）。
    - **權限密碼**：輸入正確後接著執行剛才的操作，只重試一次。取消、密碼錯誤或換了分頁都不會執行。
    - **修改日期**：清除文件個資的狀態（`no_dates`）隨每一步歷史保存，復原與重做後一致。
  - 5b4e140 的驗證：本機完整測試與打亂順序加回應隨機延遲的一輪各 652 passed、2 skipped；GitHub Test 52870907647 通過；Windows 建置 52870896845 成功。等待使用者實機測試，**尚未核准發布**。
  - 使用者 2026-12-31 09:18 提供 GPT 對 479f614 的重測（上次五項通過，新增一項）：A 與先前已合併的 BC 再合併時，B 被改名為 `ticket_2`，與 C 原有的名稱相同，改 B 會連 C 的畫面一起改，平面化後寫入錯誤的值。已修正：
    - `_give_names()` 先保留所有原有名稱，新名稱不與任何欄位重複。`FormKeeper` 的命名依來源文件的順序，不受頁序影響。插入文件時由 `DocumentSession._name_fields_apart()` 先改好名稱，之後調整順序或刪頁都不會變。
    - 同一份文件裡已有重名的欄位（舊版合併的檔案或其他軟體產生）：內容不同就分成獨立欄位（`_kept_apart()`），內容相同視為同一欄位，寫入時每個物件都更新。表單結構已遺失的檔案，除了單選鈕，一律視為獨立欄位。
    - 測試：三種順序加上重複合併，逐頁檢查欄位、重開與平面化結果。工作區另有隨機組合測試 `/tmp/arr/fuzzform.py`（合併、拆分、插入、調序、刪頁、填寫），修正前的程式會失敗，修正後 150 輪通過。
  - e1c04dc 的驗證：本機完整測試 659 passed、2 skipped；隨機組合共 450 輪通過；GitHub Test 52881567919 通過；Windows 建置 52881560567 成功。使用者 2026-12-31 11:04 核准發布。
  - 已知未處理：旋轉或調整頁面順序後，文件資訊（標題、作者）不會保留，v1.1.17 以前就有。
- **[v1.1.19](releases/RELEASE-1.1.19.md)**（分支 `after-1.1.18`，使用者 2026-12-31 20:49 實機測試後核准發布到 GitHub）：使用者 2026-12-31 12:16 要求讓空白 PDF 可以做「截圖 → 貼上 → 調整 → 文字與箭頭 → 儲存」的圖文文件，先評估再開發。12:26 同意[評估文件](https://claude.ai/artifact/XnEQEoDStyHhkNonuyxacV)與三個決策：依 v1.1.19～v1.1.21 分段進行、掃描檔處理延後、同一次開啟期間存檔後仍可編輯即可（關閉重開後保留物件，留待與自訂範本一起設計）。v1.1.19 分兩階段，先修四個已重現的問題並完成回歸測試，再做新功能，**不提前實作 v1.1.20**（多選、框選、輔助線與吸附、上下層、鎖定、`Ctrl+D`）。
  - **物件跟著頁面**：`session.py` 的每一頁有 `place`（合併、旋轉、套工具後沿用的頁面身分）與 `turned`（累計旋轉）。視窗的草稿記住 `place`，`track`／`follow()`／`followPages()` 依此跟隨頁面，伺服器以 `on_pages()` 對應並略過已刪除頁面的物件。物件在旋轉後的頁面以自己的 `turn` 繪製（`sheetOf`、`pointOn`，伺服器端為 `_SHEETS` 矩陣）。頁面上有改過的原文時，旋轉前仍先寫入。
  - **儲存不再把物件併入開啟中的文件**：`/api/doc/save` 只把物件寫進輸出檔，目前文件維持原狀，所以連續儲存不會重複，也能繼續調整。`savePoint`／`markSaved` 判斷是否有未儲存變更。
  - **同一條時間線**：伺服器的歷史紀錄有 `step` 編號，視窗的 `nextStep()` 比較編輯與頁面步驟的先後，依操作順序復原與重做。跳到先前的紀錄不再詢問清除草稿。頁面步驟進行中連按復原會排隊（`takeStep`，最多 4 次）。工具（浮水印、壓縮等）仍會先寫入物件，復原可回到可調整狀態。
  - **畫面與檔案一致**：依加入順序繪製，改字與其遮蓋固定在最下層（`_is_page_text`）。文字框由視窗以 4 倍尺量好換行（`textboxLines`），把每一行交給伺服器照畫，伺服器核對內容後才採用。內距 4 pt、行距預設 1.28。框隨內容增高，靠近頁尾時往上移。
  - **圖片**：拖到頁面上插入（`dropPictures`、`placePictures`），`Shift` 放開則開新分頁，拖曳時顯示提示。角落維持比例，`Shift` 自由縮放，四邊可單向調整。JPEG 原樣寫入並依 EXIF 轉正。圖片以 Flate 寫入，不再經過 ASCII85。
  - **異常復原**：圖片在工作區只存一次（`p_<hex>.txt`），備份只帶編號。先前每 1.8 秒重送全部圖片，80 張 1080p 截圖時伺服器曾用到 1.6 GB（v1.1.18 也有）。目前 100 張時伺服器約 222 MB、視窗約 1.0～1.2 GB（Linux Chromium 量測，Windows 待驗證）。
  - **空白頁尺寸**：「＋」左鍵仍為 A4 直式，右鍵選 A3、A4、A5、B5、Letter 與自訂（20～2000 mm），檔案選單有「新增其他尺寸…」。
  - **縮圖**：`drawn_pages.js` 與 `/api/doc/page/drawn` 讓縮圖、組織頁面與匯出圖片包含尚未寫入的物件。
  - 測試：`tests/test_drawn_pages.py`、`tests/test_picture_pages.py`（含使用者的十步驟情境，比對畫面、檔案與列印）、`tests/drawing_steps.py`（隨機操作，任何時點都能復原、重做與儲存）。收尾時另修正：剛點分頁就放下檔案，較慢的切換回應會讓新分頁暫時消失；頁面步驟進行中連按復原會漏掉一次。
  - 結果（程式 78632fb）：本機完整測試 702 項通過、2 項略過。GitHub [Test 52920599131](https://github.com/coloplay1/PDFEditor/actions/runs/52920599131) 通過，[Windows 建置 52920596617](https://github.com/coloplay1/PDFEditor/actions/runs/52920596617) 成功（[PR #63](https://github.com/coloplay1/PDFEditor/pull/63)）。隨機操作 200～219、300～311 共 32 組種子（各 30 步）通過。打亂順序並延遲回應時 701 項通過、1 項失敗：`test_crop.py` 在復原尚未回應時就按偵測，屬測試時間差（v1.1.18 行為相同，再按一次即可），已改為等待後重複 6 次通過。
  - **使用者 16:48 轉交 GPT 複測資料**（基準 d7cf75a），指出兩個問題：文字框超過一頁時仍直接儲存與列印，末段看不到；連貼第三張全螢幕截圖會蓋住前兩張。要求測試驗證實際可見內容與位置，不能只查 PDF 內是否有文字與圖片，並維持版本範圍。修正：
    - `tooLong()`／`linesLost()` 找出超出頁面的文字框，頁面底部的 `.too-long-flag` 持續標示行數。`fitsPages()` 在儲存、另存、列印、進階列印、Word、匯出圖片、OCR、合併、複製頁面與所有會寫入物件的工具（`commitAnnotations`）之前詢問，預設「回去調整」並選取該文字框，或縮小字級（最小 6 pt，上下留 18 pt）。貼到較小頁面的文字框會重新計算高度。
    - `placePictures()` 改為排隊處理，`placeForPicture()` 避開頁面上已有的物件。放不下時詢問「新增下一頁並貼上」（下一頁是有空間的空白頁時改為「貼上到下一頁」）、「縮小放入剩餘空間」或「取消」，不移動既有圖片。刻意拖到圖上或在右鍵位置貼上，仍可重疊。同一次操作的步驟以 `group`／`newPage` 標記，`takeStep()` 一次復原或重做頁面與圖片。
    - `tests/test_on_the_page.py` 把存出的 PDF 與列印圖片畫成像素，數看得到的完整行數與每張圖片露出的範圍。用複測附檔核對，偵測到 50 行（應為 60 行）與被蓋住的圖片，與複測結論相同。
    - 結果（程式 dca9c88）：[Test 52938930135](https://github.com/coloplay1/PDFEditor/actions/runs/52938930135) 通過，[Windows 建置 52938921408](https://github.com/coloplay1/PDFEditor/actions/runs/52938921408) 成功。本機完整測試 715 項通過、1 項失敗：`test_scan.py` 的批次步驟在面板仍在移動時就點按鈕（該功能自 v1.1.18 未改動），已改為等版面靜止，單獨重複 30 次通過。之後補上分割視窗右側的案例。隨機操作 400～410 共 11 組通過，包含隨機回答「放不下」的詢問。
    - **使用者 19:04 轉交 GPT 對 7deb68a 的驗收**：兩項修正均確認有效（60 行完整可見、列印圖片相同、三張截圖不重疊、新頁與圖片一起復原）。另記錄 `test_on_the_page.py` 偶爾在結束時報 PDFium 鎖錯誤。原因在測試的 `pages_of()` 沒有關閉頁面：Python 3.12 加 pypdfium2 5.13 會把頁面留到之後才回收，可能由另一個執行緒在鎖外關閉。已改用 `pdfium_guard.picture()`。以關閉自動回收的方式跑完整套測試，產品程式沒有留下未關閉的物件。原有鎖檢查保留，`tests/pdfium_guard.py` 另加 `left_open`，任何沒有明確關閉的 PDFium 物件每次都會讓測試失敗並指出建立位置。只改測試，安裝檔不變。
    - 便利貼的文字超過一頁時尚未提醒（先前版本亦同），未在本次處理。
  - 限制與待驗證：Windows 的截圖工具、檔案總管拖曳、`Shift` 拖曳、注音輸入、125%／150% 縮放與實體列印。
- **[v1.1.21](releases/RELEASE-1.1.21.md)**（分支 `after-1.1.20`，使用者 2027-01-02 23:06 實機確認自動偵測後核准發布）：使用者 2027-01-01 23:28 回報裁切框在旋轉頁面後跑掉，23:32 回報圖片拖到浮水印面板會開成新分頁，23:44 回報轉灰階／黑白的「目前預覽」在關閉或換文件後還在。這一版目前只含這三項修正，物件旋轉與手冊教學是否一起發布或順延，待使用者決定。
  - **裁切跟著旋轉**：`crop.js` 的每一列（`rowOf()`）記住頁面的 `place` 與 `turned`，`follow()` 依旋轉差換邊（`turnedBy()`）。四格數字原本對所有頁相同時，`basis` 記住當時各頁的方向，全部一起轉就換數字，只轉部分頁時改成各頁自己的邊距（`parted`，轉回來後恢復相同）。偵測結果 `seen.rows` 也會跟著轉，「每頁相同」改在前端計算，伺服器不再回傳 `nearest`。按「套用裁切」與偵測前會先等排隊中的旋轉完成。
  - **浮水印拖入圖片**：`ontoWatermark()` 判斷圖片放在浮水印面板（含分割右側自己的視窗），`dropWatermarkImage()` 切到「圖片」後使用。PDF 與分頁維持原本行為。尚未開啟文件時先保留圖片，開啟第一份文件後直接可用。
  - **工具的結果訊息**：`showResult(id, { step })` 記住訊息屬於哪個分頁與歷史步驟，`applyDocState()` 內的 `syncResults()` 在換文件、關閉或復原該步驟後隱藏。統一尺寸與裁切、拆分、OCR 原本就各自處理。測試：`test_what_a_tool_says_belongs_to_its_document`。
  - **GPT 回歸測試（8f646f6，2027-01-02 08:57）找到兩項，皆已重現並修正**：
    - 壓縮對照原本借用 `/api/doc/undo`，會撤銷後續旋轉並影響存檔。改由 `before_view.js` 蓋上壓縮前的頁面圖（`render?before=<步驟>`，`render_page(before=)` 依 `place` 找前一步的頁面），不改歷史、存檔與列印。只有壓縮是最後一步時可用，文件、面板或分頁改變就結束。同類問題一併修正：`#btn-cr-undo`、`#btn-wm-undo` 與取消浮水印只在自己的步驟是最後一步時才復原。
    - 待另存的檔案原本每個工具只留一份。`waitingFiles` 改以分頁與工具為索引，分割兩側共用，不含密碼。分頁關閉或暫存失效（`save_as` 回傳 `gone`）時移除。
    - 報告另提 `test_crop.py`、`test_tool_boxes.py` 各有 1 項首次等待逾時、重跑通過。在 2 核心環境加 6 個忙碌程序與延遲回應重跑 4 輪未能重現，原因未確認。
    - 測試：`test_looking_at_the_pages_before_compression_changes_nothing`、`test_every_document_keeps_its_own_file_to_save`、`test_a_file_that_is_gone_is_not_offered_again`、`test_taking_back_a_crop_or_watermark_leaves_later_work_alone`。
  - 驗證（程式碼 38cb6cf）：本機打亂順序並放慢回應的完整測試 775 項通過，Windows 建置 53161339521 成功。GitHub Test 53161345740 有 1 項失敗（`test_pasting_quickly_keeps_the_order_and_the_places`），原因是測試在畫面到達第 2 頁前就貼圖，已改為先確認頁碼，程式沒有更動。
  - **左右對照變更前後**（使用者 2027-01-02 10:40 提出）：`before_view.js` 有兩種看法，`cover` 蓋在原位、`beside` 在 `#reader-main-col` 左邊放 `#before-pane`。左欄依右欄的頁面尺寸重畫，只載入看得到的頁面，兩邊捲動互相跟隨。壓縮與灰階／黑白共用 `LOOKS`、`looksHtml()`、`bindLooks()`。文件、分頁或檢視改變就結束，分割檢視時停用。關閉工具面板仍保留左右對照。測試：`test_the_pages_before_and_after_are_beside_each_other`。
  - **架構盤點**（使用者 2027-01-02 11:50、12:07、12:15、12:20 要求先分析，不做大規模修改或發布）：結果、量測數據與最小改善方案在 [ARCHITECTURE.md](ARCHITECTURE.md)，新工具的共用介面與修改前的檢查寫進 AGENTS.md。
    - ROT-01～ROT-04 與 PERF-01 全部修正（使用者 14:45 同意，每項獨立提交，未合併、未發布）。原因、修正方式與前後數據在 ARCHITECTURE.md 第 2、3 節。`xfail` 已全部移除。
      - ROT-04：`turnsSettled()` 是唯一等待點，含旋轉失敗、連續旋轉、切換與關閉分頁、旋轉後立刻復原。`rotate` 與 `scan_fix` 不等待，避免等待自己。
      - ROT-02／03：新增 `page_turn.py`。轉 Word 改為先把側躺頁面轉正（`_read_page()` 回傳 `turn`，編輯的位置一起轉）。
      - 限制：側躺的掃描頁 OCR 後再比對，標示會分成較多處，與一般側躺文字相同。比對演算法依使用者要求暫停調整。同一頁混合多種文字方向時，選字以佔多數的方向為準。
    - **測試分級**：`scripts/check.py quick／related／full`。GitHub Test 改為 3 個同時執行。第一次用 4 個時 `test_batch_step_works_like_the_tool_for_one_document` 逾時：該步驟連續要求三次全頁分析，每次約 1.5 秒，4 個測試各自使用全部核心時超過 5 秒。改為每個測試程序的影像運算只用一個執行緒，並留一個核心給瀏覽器，沒有放寬等待時間。
    - 驗證（程式碼 c01e2d0）：GitHub Test 53267073935 共 949 項通過（17 分 29 秒），Windows 建置 53267068575 成功（597 項通過）。本機放慢每個回應 0.15 秒並平行執行相關測試 243 項通過。
    - 平行執行的穩定性：3 個同時執行共 5 次，4 次全部通過。1 次有 1 項失敗（`test_text_is_selected_and_marked_where_it_is_seen`），原因是測試只等伺服器旋轉完成，沒有等畫面更新，已改為等頁面方向改變。之後連續兩次 949 項全部通過（53272548817）。安裝檔（建置 53267068575）之後只改過測試與文件。
    - **GPT 複測（90c8cd4，2027-01-02 17:14）**：旋轉後立即操作、選字、螢光筆、左右對照與縮圖通過。找到純掃描頁直接轉 Word 的方向問題，已修正：整頁 OCR、轉 Word 與截圖辨識共用 `recognized_lines()`，每頁只辨識一次，圖片、表格偵測與編輯位置一起轉正。GPT 的案例與延伸案例在 `test_rotation_matrix.py`（`test_scanned_pages_are_upright_in_word`、`test_edits_and_side_notes_on_scanned_pages_in_word`、`test_captured_text_is_read_from_its_own_top`），修正前會失敗。
      - Windows 建置 53277564996 發現 90° 的前兩段在 Windows 上被併成一段：辨識框的寬度每台電腦略有不同，第一行剛好落在「這一行已寫滿」的門檻（頁寬 57.4%）。門檻改為 59%，文字型 PDF 也適用，只影響寬度介於兩者之間的行。
      - 驗證（安裝檔 53279349725）：GitHub Test 53279355276 共 976 項通過，Windows 建置 620 項通過。
      - **Microsoft Word 實測與後續修正**（使用者 2027-01-02 18:28 同意，GPT 複測 c2d9e94 提出相同項目）：
        - 側躺頁面轉正後再辨識一次，找回表格裡單獨的「1」。
        - 粗體改以整頁正文為基準，字級改由行寬推算並統一。懸掛縮排、首行縮排與續行接成同一段。行距沿用原稿，超出一頁時只縮小段落間空白。
        - 這些只用於辨識出來的文字。本機 97 份合成 PDF 中，原生文字型文件轉出的段落、字級、粗體與縮排和修改前完全相同。
        - 驗證（安裝檔 53287309594）：GitHub Test 53287315070 共 993 項通過，Windows 建置 637 項通過。使用者筆電的 Microsoft Word 開啟 4 份（公文 90 度、排滿一頁的公文 270 度、中文申請單 90 度、英文 90 度），皆為 1 頁，段落、懸掛縮排、字級與粗體正確。
        - 測試：`tests/test_scan_to_word.py`（合成公文四個方向與先做過 OCR 的頁面、排滿一頁、側躺表格）。真實公文影本未取得，仍待 GPT 或使用者複測。
      - 報告提到平行測試時偶爾找不到暫存的來源 PDF，改用獨立暫存目錄後正常。啟動時的清理只刪除所屬程序已結束的暫存資料夾（`temp_cleanup.py`）。GPT 已在不同 Linux PID 命名空間共用目錄時重現誤判條件。Windows 沒有這種情況，使用者決定維持現行機制。
    - **分割檢視的提示列**（使用者 17:13 截圖）：`#preview-banner` 原本在主視窗最上方，左側會橫跨兩份文件，右側會蓋住頁碼列。`placePreviewBanner()` 在分割時把它放進該側的頁面上方。測試：`test_the_message_of_a_tool_stays_in_its_half_of_a_split`。
    - **GPT 複測 35bf17b**（2027-01-02 19:44）：關閉視窗、縮圖效能、英文四個方向與真實公文四個角度（皆 1 頁、五段完整、203 字全對）通過。找到一項：正副本清單很長時，小字占整頁多數而被當成正文，真正的正文變成粗體。已修正：有「主旨／說明／公告事項／擬辦」時，正文以該處到「正本／副本」之前為準（`_letter_body()`）。沒有時，占整頁兩成以上文字的字級也不加粗。測試：`test_a_long_list_of_copies_does_not_make_the_letter_bold`、`test_what_a_good_part_of_a_page_is_set_in_is_not_bold`。
    - **自動偵測空白邊距**（使用者 20:54 截圖，右 8、下 51.5 mm 停在圖片邊緣）：第一次以合成圖推測是圖片邊緣的細線（`_without_rims()`、`_grounds()`），使用者 21:26 回報沒有改善並提供原圖。實際原因是右下角有 1 個點與紙色差 11，超過門檻 10。`_without_dust()` 不計孤立且差異 40 以下的小點，5 點以內相連的視為一體，成線或成片的淡色內容保留。原圖結果為上 71、右 41、下 71、左 36 mm。前一次的兩項處理同樣保留。原圖未提交，測試用合成頁面。本機 714 份 PDF 的第 1 頁比對，`_without_dust()` 沒有改變任何一份。這項修改在穩定基準 3cda93f 之後，基準未變更。
    - **測試 `test_each_side_of_a_split_has_its_own_limits` 偶發失敗**（GitHub Test 53303900262 第一次執行，重跑通過）：在延遲回應下重現並記錄。點選文字前 Playwright 有時會自行捲動頁面，之後測試按固定位置框選，滑鼠落在上方工具列。紀錄中沒有程式本身的捲動呼叫，屬測試問題。框選前先把頁面捲回起點，未增加等待時間，也未放寬判斷。強制捲動 154 px 時，舊測試失敗、新測試通過。
    - **關閉分頁的提醒視窗**（使用者 19:25 截圖）：去掉紅色背景框、留下紅字，標題、說明、提醒與按鈕的間距改由 CSS 統一設定。原本隱藏「僅在有未儲存的變更時提醒我」後，提醒與按鈕之間沒有間距。
    - **左右對照**（使用者 14:45 截圖）：寬視窗時工具列與「壓縮後」標題重疊，已改為排在標題與「結束對照」之間。窄視窗時兩側頁面高度不一致也一併修正。測試：`test_tools_do_not_cover_the_headings_of_the_pages_before_and_after`。
    - 測試：`tests/test_rotation_matrix.py`、`tests/test_rotation_flows.py`，頁面由 `tests/turning.py` 產生。
    - **穩定基準**（使用者 2027-01-02 20:21 指示）：v1.1.21 的 `3cda93f` 登記為正式穩定基準，見 [BASELINE.md](BASELINE.md)。歷史問題與測試選擇見 [REGRESSION.md](REGRESSION.md)。兩份文件由 GPT 起草，已依實際結果更新。往後新增功能前先讀 ARCHITECTURE.md、BASELINE.md、REGRESSION.md，每次修復都加入能重現的案例，未經確認不得降低驗收標準。
      - WORD-02（GPT 複測 76be98d）：正文夾有小字註記且正副本清單很長時，主旨與說明仍變粗體。原因是選出正文範圍後，比較字級仍用整頁的文字量。採用 GPT 的修補，測試為 `tests/test_letter_body_mixed.py`。
      - 驗證：GitHub Test 53296931839 共 999 項通過，Windows 建置 53296925739 共 643 項通過，Microsoft Word 開啟 4 份皆正確。實體印表機與 Windows 大型文件尚未驗收，列在 BASELINE.md 的已知限制。
      - 智慧對照預覽的擴充仍暫停。
  - **待使用者決定**：用「組織頁面」或拖曳把頁面複製到另一份文件時，帶過去的是修改後的頁面，在目標文件復原只會移除頁面，無法變回修改前（2027-01-02 實測）。已建議在來源有未儲存的灰階、黑白或壓縮時先詢問要複製哪一種，並在分割畫面的選擇按鈕標示未儲存，使用者尚未回覆。整份文件放進分割畫面可以正常復原。
  - 測試：`test_the_frame_turns_with_the_page`、`test_a_picture_dropped_on_the_watermark_panel_is_the_watermark`、`test_the_watermark_picture_waits_for_the_first_document`，在修正前都會失敗。從檔案總管實際拖曳待 Windows 實機確認。
- **[v1.1.20](releases/RELEASE-1.1.20.md)**（分支 `after-1.1.19`，使用者 2027-01-01 22:18 核准發布）：
  - **選取**：`editor_tools.js` 的 `ed.selectedId` 是單一物件，`ed.chosen` 是同一頁的多個物件。設定 `selectedId` 一律會清空 `chosen`，所以原有只認得單一物件的程式不受影響。`chosenObjects()` 回傳目前選取的全部。選取不建立紀錄，也不影響未儲存狀態（鎖定不寫進檔案，`alike()` 略過 `locked`）。
  - **框選**：`startsArea()` 決定拖曳是框選還是選字。頁面沒有文字層時直接拖曳，有文字時要按 `Shift` 並從文字旁邊開始。只選完全框住的物件，鎖定的物件不會被框到。
  - **計算**在 `object_layout.js`（`tests/object_layout.js` 以 Node 測試）：貼齊、對齊、圖層順序與頁面範圍。貼齊距離 6 個螢幕像素（`REACH`），依頁面目前的顯示大小換算，`Alt` 暫停，設定為 `snapObjects`。
  - **圖層**：`layerObjects()` 只調整 `ed.drafts` 裡同一頁非改字物件的順序。畫面、縮圖、儲存、列印與匯出都依這個順序，改字在最下層、永久塗黑在最上層。「上移一層」會越過下一個真正重疊的物件。
  - **一個動作一步復原**：群組的移動、方向鍵、`Ctrl` 拖曳、`Ctrl+D`、對齊、圖層、刪除、剪下與貼上都只呼叫一次 `checkpoint()`。圖片以同一個字串共用，存檔時相同圖片只寫一次。送給後端的內容由 `objectLayout.asBody()` 產生，相同圖片只送一次，後端的 `_with_pictures()` 接回（修正前 6 張大圖複製成 27 個物件後存檔，視窗會因記憶體不足當掉，總量超過 250 MB 也會被拒絕）。新增帶有圖片的請求時請使用 `asBody()`。
  - **便利貼**：`noteHeight()` 與檔案的算法相同，`fitTextbox()`、`overLong()`、`fitsPages()` 涵蓋便利貼（最小 8 pt）。伺服器在便利貼高過整頁時改從頁首開始畫。
  - **點兩下輸入**（`writeHere()`）只用於空白頁。評估結果：一般 PDF 常有人點兩下選字或誤觸，因此不開放。
  - **列印**：`win_print.py` 直接使用 Windows 的列印功能（winspool、GDI），`#print-dialog` 是唯一的列印入口，移除「進階列印選項」。頁面以最高 300 DPI 的圖片送出，`placement()` 與預覽用同一算法。常用選項（印表機、頁面、份數、配置、彩色）直接顯示，其他放在 `#print-more`，展開狀態存於設定 `printMore`。「印表機設定…」開啟印表機驅動程式的視窗，選擇保留到程式結束。「Microsoft Print to PDF」由 FoldPDF 詢問存檔位置。沒有印表機或非 Windows 時交給系統列印視窗。配置（自動、直向、橫向）由 `win_print.lies()` 決定，預覽的 `sheetFor()` 與 `print_html()` 用同一規則。列印前會等進行中的旋轉與分頁切換完成。`scripts/smoke_printing.py` 在 Windows 建置時以真正的驅動程式印成 PDF，核對頁數、方向、位置與顏色。
  - **不印未儲存的物件**：只影響文字框、圖片、批註與簽名，改字與頁面調整照目前畫面列印（GPT 2027-01-01 複測後確認保留，並寫明在選項下方、摘要、手冊與更新說明）。取消勾選時送出 `Editor.savedPayload()`，也就是上次儲存時的物件，位置依頁面目前的狀態換算。物件寫入文件（`commitAnnotations()`）或永久塗黑後，步驟記在 `track.written`，已在文件裡的物件不會再送一次，塗黑的內容不會回來。文件復原到無法判斷的狀態時回傳 `null`，停用勾選框並照畫面列印。
  - **貼到較小的頁面**：`layout.fits()` 判斷整組外框，放不下時詢問，再以 `layout.share()` 等比例縮到離頁緣 18 pt 以內，字級與線條粗細一起縮。單一圖片原本會被壓縮變形，也一併修正。
  - **連續詢問**：`<dialog>` 的 `close` 事件較晚送達，會把緊接著開啟的下一個 `foldpdfConfirm()` 當成取消。現在只有視窗確實關閉時才算回答，被取代的詢問會先回覆取消。首頁清單改由 `askRecent()` 依請求順序顯示。
  - **修正舊錯誤（v1.1.19 已存在）**：分頁點選會排隊處理，`saveTab()` 只等目前這一個，後面排隊的切換會插進來，造成存到另一份文件，要關閉的文件沒有儲存就關閉。現在先等 `tabsSettled()`，並由 `saveCurrentDocument(saveAs, wanted)` 核對要存的分頁，不符就停止並提示。重現測試：`tests/test_drawn_pages.py` 的 `test_the_tab_that_closes_is_the_one_that_is_saved`。
  - 測試：`tests/test_several_objects.py`、`tests/test_printing.py`、`tests/object_layout.js`，`tests/drawing_steps.py` 的隨機操作加入多選、群組移動、對齊、圖層與鎖定。
  - 2027-01-01 依使用者實機回饋與 GPT 複測（`FoldPDF-v1.1.20-驗收與重現.zip`）調整列印視窗，並修正漏印與跨尺寸貼上。
  - **與 Windows 視窗同步**（使用者 2027-01-01 15:01 回報：選好橫向、黑白後改按系統列印不會跟著變動，印表機設定也要重選一次）：`win_print.setup()`（驅動程式設定）與 `win_print.system()`（`PrintDlgW`）都以 `_ready()` 把 FoldPDF 的選擇寫進 DEVMODE 再開啟，回傳 `changed` 列出在視窗內改過的項目，前端 `loadAbility(given)` 只套用這些。系統視窗按「列印」後仍由 `send()` 送出，所以結果與 FoldPDF 的列印一致。換成另一台印表機時，FoldPDF 的選擇會保留，只排除那台不支援的項目。份數等只用於這一次的選擇由 `_for_later()` 還原，紙匣等驅動程式設定保留到程式結束。印表機沒有回應時仍用瀏覽器的列印畫面。不連續的頁碼無法在系統視窗更改。
  - **份數、離線、換印表機與雙面**（GPT 2027-01-01 印表機複測）：
    - 份數只接受 1 到 999 的整數，前端 `wrongCopies()` 與後端 `_options()` 都檢查，不再自動改成別的數字。
    - 按鈕狀態由 `ready()` 依預覽、印表機回應、份數分別判斷，訊息由 `say()` 決定。印表機沒有回應時仍可使用系統列印視窗（瀏覽器的列印畫面，會帶入頁碼、配置與黑白）。
    - 使用者選過的份數、彩色、紙張、雙面記在 `wish`，換印表機時帶過去，新機器不支援的會列出並改用它的設定，換回來時還原。沒選過的使用各印表機自己的設定。從系統視窗換機也用同一規則，有不支援的項目時先停下來讓使用者確認。每次開啟列印重新開始。
    - `win_print.sequence()`：由 FoldPDF 分份、雙面且頁數為奇數時，在兩份之間補一個空白面。印表機自行分份時不補。實體印表機的雙面與分份結果尚未驗證。
  - **系統列印視窗的彩色、方向、紙張與雙面**（使用者 2027-01-01 18:58 回報：系統列印的彩色黑白設定消失）：`PrintDlgW` 原本只有印表機、範圍與份數，`win_print._Added` 以掛勾在按鈕上方加入四個選單，尺寸依視窗內既有控制項計算。「內容」按鈕由 FoldPDF 接手，帶入選單目前的值，回來後更新選單。換印表機時沿用使用者選過的項目（前端傳 `wish`）。「自動」方向與 FoldPDF 相同，依每頁決定。
  - **設定回應綁定列印視窗**（GPT 2027-01-01 第二次印表機複測）：`turn` 在開啟、關閉與換印表機時遞增，舊回應直接作廢。等待期間不能送印。驅動程式設定先放在 `PrintQueue.answers`，前端確認仍是同一次列印後才以 `/api/print/keep` 寫入 `setups`。
  - 「實際大小」每次開啟都重設，頁面比紙張大時提醒會被裁切。多份且總頁數達 300（`MANY`）時先確認，從系統視窗帶回的份數也會檢查。
  - **以系統視窗最後顯示的設定送印**（GPT 2027-01-01 系統列印複測）：在系統視窗內換到另一台再換回時，顯示與送印不一致。現在前端的 `wish` 連同數值傳入，`_Added.wanted` 保存使用者選過的值，`carried()` 依每台印表機的能力計算目前可用的設定，不支援的值會留著，換回時還原。回傳的 `whole` 表示前端要採用視窗顯示的全部設定。選過的項目在視窗內非使用者更改而不同時，先停下來確認。
  - 從系統視窗帶回後，送印前會再檢查份數範圍，以及「實際大小」是否因紙張變小而裁切（可縮小、照實際大小或取消）。
  - `scripts/smoke_printing.py` 在 Windows 建置時會實際開啟這兩個視窗並按下按鈕，核對帶入與帶回的設定。畫面存於建置的 `print-windows` 檔案（保留 7 天）。建置時另外安裝「Generic / Text Only」印表機，驗證兩台不同能力的印表機來回切換。
  - 驗證（程式碼 43c5bd4）：GitHub Test 53138537499、打亂順序並放慢回應的完整測試（Python 3.12）各 771 項通過。同一份程式碼的 GitHub Test 53139481102 有 1 項失敗，原因是測試在捲動停止前貼圖，已改為等頁面停止。Windows 建置 53138529576 成功，以印表機驅動程式核對自動、直向、橫向。隨機操作 36 組（74624f0 以前，之後只改列印視窗）（含不印未儲存物件的核對）沒有失敗。驗收報告與 Windows 測試清單：https://claude.ai/artifact/3CMUAigMnmFovjpYmaMFeS 。PR #64。
  - **Windows 視窗的位置**（使用者 2027-01-01 22:18 回報：系統列印視窗與印表機設定都開在左上角）：`_with_windows(show, owner)` 以 `WH_CBT` 掛勾在第一個 `#32770` 視窗啟用前，由 `_to_the_middle()` 移到 FoldPDF 視窗中央並保持在同一螢幕的工作區內，只作用於目前執行緒，視窗關閉後移除。從系統視窗按「內容」時，驅動程式視窗以系統視窗為中心。`smoke_printing.py` 核對三個視窗的位置（建置 53150754931）。多螢幕與不同廠牌的設定視窗待實機確認。
  - 限制與待驗證：實體印表機的雙面、紙匣與大量頁數，不同廠牌驅動程式的設定視窗，Windows 125%／150% 顯示比例的操作手感。多選不能一起縮放或改色。
- **[v1.1.17](releases/RELEASE-1.1.17.md)**（分支 `after-1.1.16`，使用者 2026-12-30 21:02 核准發布）：使用者 2026-12-30 觀察到，第一次使用的人會直接把頁面拖到右側的框，結果只選取了文字，看起來沒有反應。
  - `toolDropAt()`、`dropOnTool()` 是合併（`#drawer-merge`）與比對（`#cmp-source-card`）共用的放置判斷。分頁沿用 `bindTabDrag()`，縮圖用 `bindThumbnailPull()`，頁面用 `bindPagePull()`（指標移到框上才視為拖曳，其他時候照常選取文字）。右側分割畫面經由 `__foldpdfSplitHost.toolBoxes` 使用主視窗的框。已選取的文字會由瀏覽器自行拖曳，以 `toolBoxes.textOf` 記住屬於哪份文件。
  - 首頁最近開啟與星號文件（使用者 15:23 提出）用 `bindRowPull()`，以檔案路徑加入，不需先開啟。只在合併或比對面板開著時作用。
  - 合併或比對面板開著時，分頁拖出分頁列不會立刻變成新視窗，放開後才會，否則還沒拖到框就先離開視窗。
  - 曾製作「帶入目前文件」按鈕，使用者認為可以拖曳後就不需要，已移除。
  - 比對不再預選分頁（`refreshCompareSources()`）。使用者指出 v1.1.16 會依分頁順序帶入，開著分割畫面時抓到其他文件。
  - 未儲存的標註：`drawnOn()` 取得任一分頁的草稿，伺服器以 `_export_as_shown()` 套用到複本。v1.1.16 以前選擇分頁比對時不包含未儲存的標註。尚未套用的掃描修正與待塗黑區域仍不包含。
  - 分割右側還在載入時，未儲存的標註由 `onItsWay` 提供，否則會漏掉（GitHub 測試失敗時查出，伺服器延遲 0.35 秒可重現）。
  - 待查：`test_split_organize_stacks_both_documents` 在 2026-12-30 的完整測試中失敗一次（關閉右側後按「組織頁面」，右側空位仍在）。之後以延遲與滿載重跑 66 次都通過，沒有重現，已加上檢查點。再發生時先看是哪一個檢查點。
  - 測試要在頁面上畫圖前請先用 `tests/until.py` 的 `at_rest()`，頁面在切換分頁或面板後會再重繪一次。
  - 加入合併清單為 `/api/merge/add_tabs` 與 `MergeQueue.add_document()`，放在暫存區，釋放方式與上傳的檔案相同。
  - 使用者要求切換分頁時右側工具都要正確。逐一核對 17 個工具在切換分頁與分割左右時的內容，只有「填寫表單」仍顯示前一份的欄位，已修正（`formTyped` 保留各份未套用的內容）。
  - **裁切邊距**（使用者 15:59、16:00 提出自動偵測、拉動調整、滑鼠座標與格線）：`foldpdf/crop_ops.py` 的 `find_margins()` 以 100 DPI 逐頁找內容範圍，取每一邊的最小值，因此不會切到任何一頁。圖片佔六成以上的頁面視為掃描檔，先用 `_without_edges()` 找黑邊，再忽略 1.2 mm 以下的黑點。未儲存的標註會一併計算。端點為 `/api/doc/crop_margins`，放在 `/api/doc/` 是為了不觸發寫入草稿。
    - 前端 `foldpdf/web/crop.js`：`sync()` 依面板是否顯示加上或移除 `.crop-layer`，長文件只處理靠近畫面的頁面。`cropChoice` 讓分割左右兩側使用相同的模式，邊距則依分頁各自保留。測試在 `tests/test_crop.py`。
    - 使用者 17:01 回報偵測後仍有白邊。原因是預設保留 5 mm，以及全部頁面取最小值。預設改為 0，並以 `nearest()` 說明四邊各由哪一頁決定。
    - 使用者 17:35 同意加入「各頁貼齊」並設為預設：`find_margins()` 的 `each` 是各頁邊距，`crop_pdf_pages(each=)` 逐頁裁切。前端 `own` 記錄各頁邊距，`followPages()` 在頁面重新命名（寫入草稿）或移動後對應回來。沒有偵測時，所有頁面仍使用相同邊距。
    - 使用者 17:36 要求裁切也能拖入文件，19:39 再要求掃描檔修正、OCR、拆分與抽取相同，20:13 要求壓縮、表單、印章、塗黑、浮水印、灰階與頁碼也適用（轉圖片與保護一併加入）。共用一個框 `#doc-dropzone`，放在面板最上方，工具與用字在 `DOCUMENT_BOXES`，由 `syncDrawerTarget()` 顯示。改字與組織頁面沒有加。塗黑時頁面拖曳仍是框選，`activateTab()` 與 `workOnDocument()` 會在換文件後保持框選模式。`workOnDocument()` 切換文件，`droppedOn` 讓開啟檔案後工具保持開啟。
    - 使用者 19:39 要求移除開啟圖片時的提示列與「改用批次處理」按鈕，Office 檔案的說明保留。
    - 使用者 19:47 要求新舊版兩個框右上角加 ✕：`btn-cmp-remove-old/new`，只清掉那一側。同時修正同一份文件換到另一側時，原本那側出現更早選過的檔案。
    - `closeDocTab()`：關閉分頁期間按了首頁就留在首頁（GitHub 測試在 5ffba8f、355ed63 失敗的原因，伺服器回應慢時必現）。
    - 奇偶頁分開裁切未提供，未核定。
    - 使用者 21:00 反映看不懂「統一尺寸」。已建議改標題、直接顯示說明、預設先顯示「裁切邊距」，使用者決定先不改。
    - 4f03ac4 驗證：本機 592 passed、2 skipped，GitHub Test 52749371049 與 Windows 建置 52749362085 成功。Windows 實機操作結果使用者未逐項回報。
  - 使用者以 v1.1.13 比對時，新增的彎曲箭頭沒有列出，v1.1.16 已能找到，使用者實機確認。目前一個箭頭會分成兩處，比對演算法暫停調整，未處理。測試為 `test_an_arrow_drawn_on_a_page_is_found()`。
- **[v1.1.16](releases/RELEASE-1.1.16.md)**（[PR #60](https://github.com/coloplay1/PDFEditor/pull/60)，2026-12-30 發布，[Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/52684687655)，三份下載檔案已回下載核對 SHA-256）：使用者建議比對分成「大區塊變更」與「逐字比較」，整塊都改時不必指出是哪個字。
  - `Match._gathered()` 以段落為單位，不同的字超過一半（連續三個字以上相同才算沒改）且至少 12 個字詞時，合成一筆 `block: True`，原本的細項放在 `parts`。相鄰的段落若中間沒有保留下來的內容，會合併成同一塊。兩邊都少於 12 個字詞的文字（表格欄位、編號）與頁首頁尾不合併。
  - 前端 `pageChanges()`、`gatherChanges()`、`setCompareDetail()`，偏好設定 `compareWords`。HTML 報告固定以合併後的區塊列出。
  - 浮水印（使用者附截圖：一個字列成一筆，共 108 筆新增）：新增 `compare_marks.py`。`text_runs()` 收集斜放、半透明或 36 點以上的文字，`take_out_marks()` 依大小、是否在多數頁的同一位置、是否滿版判斷浮水印，圖片則要壓在三行以上的文字上。`_visual_lines(leave=)` 略過這些字，繪製前以 `hide_marks()` 關閉。`changed_mark()` 每頁一筆，由 `_told_once()` 合成一筆。向量外框的浮水印尚未支援。
  - 使用者另提供「最後一輪穩定性與易用性」規格（2026-12-30），範圍是降低漏報、改善結果呈現，不動文字比對門檻：
    - **結果用語**：`_notes()` 是唯一來源，通知、清單、摘要、報告共用。不使用「完全一致」。`summary` 的 `identical` 改名 `nothing_found`，有頁面失敗時一定是 False。讀取或影像比對失敗的頁面記在 `failed_pages`（單頁失敗不影響其他頁），沒有文字層的記在 `unread_pages`。
    - **重要數值**：`compare_values.py` 以規則抽出金額、日期、百分比、期限、數量，換算成同一寫法後比較，只看 `parts` 的文字。先以數值前的欄位名稱（`Value.field`）配對，再抵銷其他相同的數值，因此欄位間互換也看得出來。欄位名稱不同時，同類型兩邊各剩一個，而且子句的用途（付款、保固等）不衝突，才寫出對應關係。相同數值改屬另一種用途時只提示有變更。使用者 2026-12-30 以五組模擬合約測出 173f112 漏提醒四種（期限互換、金額互換、正負號、2026.01.01），已修正並加入測試。`alert` 是要顯示的各行文字。
    - **掃描頁**：`compare_scans.py` 只用在兩邊都沒有文字層、圖片佔六成以上的頁面。以 ORB 特徵對齊，再用各個字的實際位置修正，3 倍灰階逐塊比對筆畫。頁面配對以 56×80 縮圖的相似度輔助（`pair_pages(pictures=)`），只決定配對，不當作內容相同的依據。評估後改動集中在新模組，沒有改架構，因此納入本版。
    - **進度與取消**（使用者 09:16 提出）：`compare_pdfs(progress=)` 沿用 `_tracked()`，讀取文字佔 35%。取消時關閉所有開啟的 PDF，保留選好的檔案與上一次的結果。
    - 回歸測試在 `tests/test_compare_regression.py`，案例在 `tests/compare_cases.py`。量測用 `python scripts/measure_compare.py [另一版本的資料夾]`。
    - 另以合成掃描檔測試 11 種條件（解析度、雜訊、歪斜 2 度內、縮放 93% 到 104%），內容相同與改一個數字各 198 次：相同時沒有誤報，11 點字 132 次全部找到，9 點中文字型 66 次有 17 次找不到（多為 0 與 8）。這是合成資料，真實掃描檔仍待使用者確認。
    - 使用者 2026-12-30 10:45 回覆：**文件比對驗收通過，暫停調整比對演算法與容差**。以下穩定性修正沒有動到比對的判斷。
  - **PDFium 執行緒安全**（使用者指定檢查 [run #52661063098](https://github.com/coloplay1/PDFEditor/actions/runs/52661063098) 的 Segmentation fault）：
    - 原因在測試碼。`tests/test_paragraphs.py` 第 475 到 477 行沒有持有 `_PDFIUM_LOCK` 就開檔、繪製，`doc[0].render()` 的暫時頁面又由 Python 自動關閉，同一時間測試中的伺服器執行緒也在使用 PDFium。以同樣方式重現時會當機、重複釋放記憶體或出現讀檔錯誤，上鎖後正常。先前五次當機（v1.1.12 起）也停在同一個測試或緊接其後。
    - 程式碼逐處檢查，沒有發現漏鎖。釋放順序統一為 bitmap／textpage → page → document，都在鎖內完成。`scan_ops._drawn()`、`extract_embedded_image()` 與比對的兩處例外路徑改為明確關閉。
    - 檢查時另發現**程式本身的問題**：結束時 pypdfium2 會直接關閉所有文件與函式庫，背景執行緒若正在繪製就會當機（重現 14 次有 9 次）。`pdf_engine._leave_pdfium()` 在結束前先取得鎖並一直持有，最多等 10 秒。
    - `tests/pdfium_guard.py` 在所有測試期間檢查每一次 PDFium 呼叫。程式沒有持有鎖，或物件留給 Python 自動關閉時，該測試會失敗。測試要看存好的頁面請用 `pdfium_guard.picture()`。`tests/test_pdfium_lock.py` 驗證檢查器、物件全部關閉、多執行緒同時使用與結束程式。
  - **分割視窗與分頁**：GitHub 的 Test 工作流程其實從 v1.1.7 起經常失敗，先前只看本機與 Windows 建置結果，沒有處理。失敗分為上述當機與偶發的時間差。
    - 其中一種是程式問題：切換、關閉、新增分頁同時進行時，較晚回來的結果會蓋掉最後一次點選，左側分割可能換成別的文件。`inTurn()` 讓使用者的分頁動作依序執行，測試為 `test_the_tab_clicked_last_is_shown_however_late_an_answer_comes`（舊程式會失敗）。新增分頁動作時請一併使用 `inTurn()`，但在另一個 `inTurn()` 裡面要直接呼叫內部函式，否則會互相等待。
    - 其他是測試太早檢查樣式或寬度，改用 `tests/until.py` 等到結果出現。
    - **發布前必須確認 GitHub 的 Test 工作流程通過**，不能只看本機與 Windows 建置。
    - 驗證（5c4854c）：本機完整測試 562 項通過。[GitHub Test](https://github.com/coloplay1/PDFEditor/actions/runs/52677400213) 連續兩次通過，前一個提交 f6ddf4f 也通過。分割視窗相關 52 項平時 3 輪、CPU 滿載 3 輪都通過。[Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/52677388068)成功。14 組比對案例正反兩向的結果與驗收版 4739875 相同（只有產生時間不同）。
    - Store 套件 1.1.16.0：[建置](https://github.com/coloplay1/PDFEditor/actions/runs/52680353136)（由分支 5c4854c 建置），安裝與檔案總管檢查通過，認證工具只有選擇性項目「Blocked executables」未通過，與先前版本相同。待使用者上傳，1.1.15.0 不需上傳。SHA-256 為 `0ab04586359d57f5fa19a54b42f46e6106b5e5ae65a6710f016e47258b6e1180`。使用者的 Chrome 下載時顯示「已封鎖危險下載內容」，原因未確認（推測為套件未簽章且少有人下載）。
    - 40 頁掃描檔中間插入一頁：由 31 處、26.9 秒、200 MB 變成 1 處、19.4 秒、169 MB。47 頁手冊由 16.8 秒、255 MB 變成 16.5 秒、256 MB。
  - 選檔區改版（使用者附截圖：長檔名被切斷，看不出兩份差在哪裡，並希望能拖入檔案）：`.cmp-side` 是拖放區，`dropIntoCompare()` 依放開的位置指定左右，兩份同時拖入時依修改時間排序。Windows 路徑沿用 `foldpdfDropId` 與 `foldpdf-drop`，兩秒內沒有收到就讀取檔案內容。`showCompareNames()` 顯示完整檔名，`swapCompareSides()` 對調。
  - 這只減少零碎的項目。相同內容被當成不同，仍要從配對修正。
- **[v1.1.15](releases/RELEASE-1.1.15.md)**（[PR #59](https://github.com/coloplay1/PDFEditor/pull/59)，2026-12-30 發布，[Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/52629644676)，三份下載檔案已回下載核對，完整本機測試 481 項通過。Store 套件 1.1.15.0：[建置](https://github.com/coloplay1/PDFEditor/actions/runs/52629674920)，待使用者上傳。2026-12-30 查詢時 Store 公開版本為 1.1.13.0）：v1.1.14 發布當天，使用者以兩份指南比對後附截圖回報，整頁往下移但內容相同時仍會誤判（頁尾「開始前」「2」與表格疊在一起、步驟編號 1 到 4 被列為刪除與新增）。
  - 原因是讀取順序依高低決定，字只要高一點或低一點就會排到別的位置。`set_running_apart()` 找出多頁同一高度的頁首頁尾，單獨成段，`Match._running()` 以位置配對。`Match._alone()` 配對剩下的短字：位移要和附近的字一致（`Shifts.fits()`），或三個以上不同的短字保持相對順序。是／否互換仍會列出。
  - 表格：同一欄起點有三行以上就視為欄位（`_rows()` 的 `column`），同一列有其他欄且行距較大時逐格分段（`_blocks()` 的 `cell`）。
  - 新增 `compare_shapes.py`：讀出頁面上的外框、線條與色塊，兩頁相同的（`same_shapes()`）在繪製前以 `FPDFPageObj_SetIsActive` 關閉，不參與畫面比較。沒有文字或圖片可以解釋大小改變的色塊由 `resized()` 列出（長條圖）。每頁超過 2,000 個圖形時不使用。
  - 仿製文件（合成資料）：同一份 v1.1.14 列出 22 處，現在 2 處，都是真正的修改。另以 12 種小改動確認沒有漏掉。
- **[v1.1.14](releases/RELEASE-1.1.14.md)**（[PR #58](https://github.com/coloplay1/PDFEditor/pull/58)，2026-12-30 發布，[Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/52619998004)，三份下載檔案已回下載核對。Store 套件 1.1.14.0：[建置](https://github.com/coloplay1/PDFEditor/actions/runs/52620053536)，由 1.1.15.0 取代，不需上傳）：使用者回報比對時縮放沒有反應、分割檢視圖示亮著、有些差異框選整頁、匯出報告時出現「您無法儲存到這裡」，並偶爾跳回分割畫面。
  - 比對結果改為分頁列上的 `.compare-tab`（`compareTab()`），離開後仍保留；`syncCompareBar()` 讓上方工具列只控制比對，其他按鈕設為 `inert`。縮放由 `compareZoom()`、`sizeComparePages()` 處理。
  - 使用者再回報「好幾個字一樣的被設為差異，判讀的句子有點問題」。原因是文字一行對一行比對。新增 `compare_text.py`：`PageText` 把同一欄相鄰的行接成段落，再切成字詞與句子。`match_pages()` 依序比對：同頁相同的整句 → 同頁換了位置的整句 → 前後頁相同的整句 → 剩下的逐字比對 → 前後頁剩下的片段。`Match.changes()` 依句子輸出差異，框只圍住不同的字。`pair_pages()` 以每頁用字的重疊程度對齊頁面，`rows` 不一定等於頁碼，所以每列多了 `label`（`page_number` 是列的順序）。
  - `compare_ops.py`：文字先以周圍底色抹掉（`_Look.wipe()`），其餘以 1.5 倍繪製後比較，容許一個像素的邊緣差異。相同文字的位移當作候選位置（`places`），每個區塊取差異最少的。相同文字只看顏色與粗細（`_styles()`）。圖片以物件比對（`_pictures()` 含裁切範圍、`_compare_pictures()`）。表格線與外框只移動幾點時不列入（`_moved_a_little()`、`_without_moved_rules()`）。`_told_once()` 把每頁相同的頁首頁尾變更合成一筆（`on_pages`、`repeat_of`）。
  - 測試 `tests/test_compare_text.py`（合成資料）。47 頁手冊與前一版比對約 18 秒，差異由 60 多筆降為 18 筆。圖片縮放後的小字改動可能漏掉。Windows 建置曾因替代字型的 g、p 尾端超出文字框而失敗，已由 `PageText.tails()` 處理並加入測試。相同字少於兩成的頁面只列「整頁內容不同」，轉向的頁面只列「頁面的方向不同」。完整本機測試 476 項通過（之後的修正另跑比對與瀏覽器測試，並在 Windows 跑過比對測試）。
  - 差異清單：`differingPieces()` 標出不同的字，`compareState.only` 篩選類型，`showCompareSources()` 收合選檔區。
  - 存檔視窗：pywebview 預設使用 `HOMEPATH`（沒有磁碟機代號），Windows 可能因此開在「常用」等不能存檔的檢視。改由 `win_dialogs.save_folder()` 指定實際資料夾。
  - 「按匯出後跳回分割畫面」在 Windows 主機以 v1.1.13 實際存檔與取消各一次都沒有重現，使用者之後也無法重現，原因**待查**。
  - 提示訊息（`toast()`）放大為 14 px，停留時間依字數調整，可關閉，位置改在文件區右下角。
- 參考 Acrobat、Draftable、Foxit 後的建議（尚未核准）：匯出並排標示的 PDF 報告、單頁或重疊檢視。
- **[v1.1.13](releases/RELEASE-1.1.13.md)**（[PR #57](https://github.com/coloplay1/PDFEditor/pull/57)，2026-12-29 發布，[Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/52513794995)，三份下載檔案已回下載核對。Store 套件 1.1.13.0：[建置](https://github.com/coloplay1/PDFEditor/actions/runs/52514931220)，待使用者上傳）：使用者回報有些行被當成獨立一行，並建議選取後從右鍵改字。
  - 選取文字後按左側「改字」與右鍵「改字」相同，都走 `editWords()`（`selection_bar.js` 的 `markSelection("text_edit")`，分割檢視也適用）。改字工具裡拖曳框選的行由 `framedLines()` 提供給右鍵選單。
  - 第一次開啟很慢（使用者替同事安裝時回報，「切個畫面就正常」）：GitHub 的 Windows 主機量到 v1.1.12 視窗 2.7 秒出現、空白到 9.2 秒、11.3 秒可用，第二次 2.5 秒。原因是 WebView2 第一次啟動，以及開場畫面等 `/api/info`（會載入 onnxruntime 與 RapidOCR）。新增 `opening.py`：載入前以 WinForms 面板顯示圖示與文字；安裝程式以 `--warm-up` 先載入元件（靜默安裝與更新不執行，最長 25 秒）。`is_ocr_available()` 改為只找檔案。先跑 `--warm-up` 後，第一次開啟約 4 秒可用；沒有先跑時約 9.8 秒，但不再空白。公司電腦的防毒影響**待驗證**，記錄檔會寫入「程式啟動後 x 秒」。
  - 改字的顏色與字級改為直接套在原本的字上（草稿欄位 `new_color`、`new_size`、`old_size`，由 `line_edit.change_line(color=, scale=)` 寫入），保留每個字的字型與粗細，段落仍可整段編輯。字型、粗體、斜體、底線、對齊、底色與拖曳縮放仍會以同一種樣式重寫整行（`rewrite()`）。整段改字級時以 `resized` 重新分行。
  - 字級欄第一項顯示偵測到的大小。便利貼輸入框與便利貼同尺寸，可以左右拖曳（`sizeNoteField`、`draggedNoteSize`）。
  - 便利貼樣式存在偏好設定 `noteLook`，`font_id` 為空白時跟著文件字型。使用者回報要切換工具才能縮放：拖小時高度沒有立即更新，且點在縮放點旁會新增另一張便利貼。已修正並加大可拖曳範圍（`draft-edge-handle`）。
  - `paragraphs.py`：`_laid_over()` 略過浮水印的大字；`_reach()` 把同一列的圖示與前面的粗體字算進這一行的左右端；`_parted()` 以列與列之間的橫線、各項前面的符號分開表格與清單；右邊界改由段落自己的行推算。
  - 文字框原本預設 `border_color: #00B8A5`，存檔後會印出綠色外框（使用者附截圖回報）。已改為透明，畫面上只在滑鼠移上去或選取時顯示虛線框。
  - 便利貼：編輯視窗加上底色（`color`），原本沒有作用的文字顏色存為 `text_color`，字級在畫面上也會套用。加上 `bg_opacity`；畫面（`createDraggableBoxElement`）與存檔（`_draw_single_annotation`）使用相同的邊距、行高與外框，修改時兩邊要一起改。使用者詢問便利貼能否在存檔後再編輯，已說明做法，**尚未核定**。文字框與便利貼的 ✕ 不再被裁切。
  - 圖示（使用者附截圖回報沒有一起框進編輯框）：`_join_rows()` 把「文字＋圖示＋文字」接回同一行，先以 `can_change()` 確認每個字都找得到才接。Windows 的 PDFium 把表情符號分成兩半回報，已合併。與文字重疊而 PDFium 漏掉的圖示，由 `change_line()` 一起移動。
  - 選取改字：`Editor.editWords()` 對應到文字行，以 `/text_blocks?together=` 請伺服器把這幾行當成一段（`chosenLines` 在頁面沒有變動時會記住）。

## Microsoft Store 版（2026-12-29 公開上架）

公開頁面：[https://apps.microsoft.com/detail/9PKD6GRZH926](https://apps.microsoft.com/detail/9PKD6GRZH926)。未登入時可以看到商店頁面；在未登入帳戶的 GitHub Windows 測試機上，以 `winget install 9PKD6GRZH926 --source msstore` 安裝並開啟 `1.1.11.0` 成功（[紀錄](https://github.com/coloplay1/PDFEditor/actions/runs/52421917667)）。使用者公司電腦待確認。

使用者已註冊開發者帳戶並保留名稱 FoldPDF（識別名稱 `JiaRong.FoldPDF`；另有一個打錯的 FlodPDF 產品，不使用）。帳戶、填表與送出由使用者操作。

- `scripts/build_msix.py` 把 `dist/FoldPDF` 包成未簽章的 `dist/FoldPDF-Store.msix`，由 Store 簽章。`store/` 放資訊清單與檔案總管右鍵選單（C++ `IExplorerCommand`，因為 Store 版寫入登錄檔的內容檔案總管看不到）。
- `foldpdf/packaged.py` 判斷是否為 Store 版。Store 版的設定、記錄與暫存檔放在 `%LOCALAPPDATA%\Packages\<套件>\LocalCache\FoldPDF`，Word 等外部程式才讀得到；不使用 GitHub 更新，設定頁不顯示右鍵與「傳送到」的啟用按鈕。與 GitHub 版可同時安裝，設定不共用。
- `scripts/smoke_msix.py` 在 Windows 簽測試憑證、安裝、從開始功能表與檔案總管使用、再解除安裝。2026-12-28 在 GitHub 的 Windows 測試機全部通過，LibreOffice 轉檔也通過。Microsoft 認證工具的必要項目沒有失敗；有一項 DPI 警告，以及一項選用的「Blocked executables」未過（與 Windows S 模式有關）。
- `.github/workflows/build-store.yml` 只能手動執行，不會發布。
- 待驗證：從 Store 更新時保留設定。
- 商店頁面資料：文字與字數檢查在 `store/listing/text.py`，截圖由 `scripts/capture_store_images.py` 產生（虛構文件），隱私權說明在 `docs/privacy.html`，手冊已補上 Store 版的更新方式。使用者同意後以 [PR #53](https://github.com/coloplay1/PDFEditor/pull/53) 併入 `main`，[隱私權網頁](https://coloplay1.github.io/PDFEditor/privacy.html)已公開，沒有發行新版。
- 使用者決定先以「私人對象」送出，自己從 Store 安裝測試，再改成公開。公開後不能改回私人。
- 2026-12-28 使用者送出 Submission 1（套件 `1.1.10.0`），約 35 分鐘後通過認證（含 `runFullTrust`），開始發布給測試群組。通過後從 `https://apps.microsoft.com/detail/restricted/9PKD6GRZH926` 安裝測試，需登入測試群組內的帳戶。下次上傳的套件版本要比 `1.1.10.0` 新。使用者已從商店安裝，右鍵合併、Word 合併、朗讀（Yating）、列印與「開啟所在資料夾」五項都正常。
- 套件 `1.1.11.0` 已由 [build-store](https://github.com/coloplay1/PDFEditor/actions/runs/52247595486) 建置並通過安裝測試。使用者上傳後通過審核，並回報可以從商店更新。2026-12-28 使用者已送出改為公開對象的提交，2026-12-29 確認已公開。發行者名稱「Jia Rong」使用者決定不改。公開後要確認未登入時能否開啟商店頁面與安裝。README 與作品集已加上商店連結；線上手冊的安裝說明已隨 v1.1.12 補上。
- 套件 `1.1.12.0` 已由 [build-store](https://github.com/coloplay1/PDFEditor/actions/runs/52450242158) 建置，安裝與檔案總管測試全部通過，認證工具只有選用的「Blocked executables」未過（與前幾版相同）。**待使用者上傳並送出**；下次的版本要比 `1.1.12.0` 新。
- 製作截圖時發現批次浮水印的「字型」欄是空白（實際會用預設字型），已改為顯示正在使用的字型。

## 比對功能量測（v1.1.16，修改前 → 修改後）

2026-12-30 在開發環境（Linux，2 核心）以合成文件量測，各案例獨立執行。Windows（GitHub 主機）以同樣案例量測，修改後也是 0 誤報、0 漏報，每案 0.2 到 1.0 秒，記憶體峰值 97 到 183 MB。這些都是合成文件，不代表所有 PDF 都沒有誤報或漏報。

| 案例 | 真正差異 | 誤報 | 漏報 | 時間（秒） | 記憶體峰值（MB） |
| --- | ---: | ---: | ---: | ---: | ---: |
| 完全相同 | 0 | 0 → 0 | 0 → 0 | 0.14 → 0.07 | 121 → 122 |
| 換行位置不同 | 0 | 0 → 0 | 0 → 0 | 0.25 → 0.28 | 205 → 205 |
| 整段重寫含金額 | 1 | 0 → 0 | 0 → 0 | 0.26 → 0.26 | 206 → 206 |
| 日期、百分比、期限 | 3 | 0 → 0 | 0 → 0 | 0.22 → 0.24 | 205 → 205 |
| 表格一個數字 | 1 | 0 → 0 | 0 → 0 | 0.26 → 0.26 | 205 → 205 |
| 文字與浮水印 | 2 | 0 → 0 | 0 → 0 | 0.25 → 0.25 | 205 → 206 |
| 掃描檔一個數字 | 1 | 0 → 0 | 1 → 0 | 0.30 → 0.61 | 178 → 141 |
| 重新掃描，內容相同 | 0 | 0 → 0 | 0 → 0 | 0.27 → 0.46 | 178 → 142 |
| 重新掃描，一個數字 | 1 | 0 → 0 | 1 → 0 | 0.28 → 0.48 | 178 → 142 |
| 掃描檔插入一頁 | 1 | 5 → 0 | 1 → 0 | 2.99 → 0.94 | 244 → 244 |
| 掃描檔縮小 5% | 0 | 1 → 0 | 0 → 0 | 0.78 → 0.51 | 244 → 244 |
| 掃描檔縮小 5%，一個數字 | 1 | 1 → 0 | 1 → 0 | 0.79 → 0.48 | 255 → 255 |
| 圖片縮放，內容相同 | 0 | 0 → 0 | 0 → 0 | 0.24 → 0.24 | 255 → 255 |
| 圖片縮放，內容修改 | 1 | 0 → 0 | 0 → 0 | 0.26 → 0.27 | 255 → 255 |
| 合計 |  | 7 → 0 | 4 → 0 |  |  |

## 接下來怎麼做

1. `v1.1.16`：使用者已驗收文件比對並核准發布，Store 套件 1.1.16.0 由使用者上傳。真實掃描檔的比對與分頁順序的修正仍待使用中確認。比對演算法與容差暫停調整。使用者若再回報比對有誤，請先取得是哪一句，用合成資料重現後加入 `tests/test_compare_text.py`。
   `v1.1.13` 發布後，請使用者留意公司電腦第一次開啟的時間（記錄檔有「程式啟動後 x 秒」）。使用者自行上傳 Store 版。「便利貼儲存後可再編輯」已提議，尚未核准。
   `v1.1.11` 發布後確認使用者的 Windows 使用情形：合併清單拖曳排序、合併後更新預覽、清空與還原。使用者打算之後累積幾次小更新才更新 Store 版。「儲存後仍可編輯標註」經討論後先不做。
   `v1.1.9` 發布後確認使用者的 Windows 使用情形：子選單是否好點、選取文字的圖示與開關。
   `v1.1.8` 發布後確認使用者的 Windows 實際使用情形：各種區塊版面的朗讀順序、選取文字朗讀、最愛的 `✦`（最後一版才改，使用者尚未在 Windows 看過）。
   `v1.1.6` 已發布（[PR #48](https://github.com/coloplay1/PDFEditor/pull/48)、[Windows 建置](https://github.com/coloplay1/PDFEditor/actions/runs/51570747695)），三份下載檔案已回下載核對。使用者已在 Windows 確認首頁拖入多個 PDF 與彎曲箭頭存檔。`v1.1.5` 尚待確認的項目：拆分時選擇資料夾並直接存成個別 PDF，試新建資料夾與不新建兩種；以合併過的文件依書籤拆分。`v1.1.4` 尚待確認的項目：重新啟動後掃描檔修正沿用上次的選擇；多頁掃描檔勾選掃描檔修正後按「截圖」與左側繪圖工具，確認不再處理整份文件，儲存後位置與畫面一致。`v1.1.3` 尚待確認的項目：擷取頁面上的一塊再按 `Ctrl+V`，確認與原本一樣大；在頁面按右鍵貼上截圖；用左側「截圖」框選後試存成圖片與辨識文字（使用者已於 2026-12-24 確認複製後可貼到 Word 與 LINE）。`v1.1.2` 尚待確認的項目：畫直線、箭頭與矩形後按 `Esc` 調整大小與顏色，並試 `Ctrl` 拖曳複製。`v1.1.1` 尚待確認的項目：開著分割頁，連續兩次從檔案總管右鍵合併，確認清單、分頁與畫面底部。`v1.1.0` 尚待確認的項目：開兩組以上的分割並來回切換，確認未儲存的編輯還在；用實際的掃描檔試「掃描檔修正」，確認角度、標點與預覽；批次處理一份 PDF 與一張圖片。以 `Release FoldPDF vX.Y.Z (Windows)` 為標題合併到 `main` 會自動發布，須先取得使用者同意。`v1.0.7` 尚待確認的項目：確認標題列只有一個 FoldPDF；點右側分頁後 `Ctrl+S`／`Ctrl+Z`／`Ctrl+W` 與檔案選單作用在右側；兩側各自翻頁，按 ✕ 後分割保留；從檔案總管拖檔到左側會留在分割。另確認灰階與黑白的進度顯示，以及批次「存到資料夾…」（發布前最後加入，使用者尚未試用）。
2. 提供測試版給使用者時只給安裝檔：對 PR 分支手動執行 `build-windows.yml`，提供 `FoldPDF-Setup.exe` 這一項下載即可，下載後就是 EXE，不必解壓縮（免安裝版另列為 `FoldPDF-win64-portable.zip`）。
3. 後續改版若調整介面或版本號，執行 `.venv/bin/python scripts/build_manual.py --recapture`（或不含 `--recapture` 僅同步文字／版號）即可一鍵同步更新 `foldpdf/web/manual.html`、`docs/index.html` 與 `docs/FoldPDF-使用手冊.pdf`。
4. 暫不處理：分割的「組織頁面」中，從檔案總管拖入檔案會開成獨立分頁並離開分割，與分割閱讀「拖到哪一邊就換哪一邊」不一致。使用者於 2026-12-23 決定先不改，也不新增「取代目前文件」的進階選項。

## 程式位置與限制

| 工作 | 入口及注意事項 |
| --- | --- |
| 桌面與工作區 | `foldpdf/main.py`、`ipc.py`、`server.py`（含 `_resolve_tab_and_session` 依 `X-FoldPDF-Tab`／`?tab=` 分頁隔離）、`workspace.py`。Windows 使用者資料位於 `%LOCALAPPDATA%\FoldPDF`，工作副本在系統暫存。 |
| 閱讀器與分頁 | `foldpdf/web/app.js`（含 `#app-confirm-dialog`、`syncTwoPageUI`、Chrome Split View `getActiveSplitPairIds`/`setSplitFocus`/`syncSharedActionBar`/`forwardIfRightFocused`/`openSplitView`/`swapSplitPanes`/`handleSplitDropTab`、`applyOrganizeZoom`）、`workspace.js`、`editor_tools.js`（含 `onModeChanged` 共用左側工具列同步、`exportTabDraft`/`importTabDraft`）、`reader.js`、`styles.css`。編輯器狀態須跟隨分頁，延遲回應不能寫入另一份文件。 |
| 書籤與裁切縮放 | `foldpdf/pdf_engine.py`（`_write_bookmarks`、`merge_files`、`crop_pdf_pages`、`normalize_page_sizes`、`ensure_pdfium_readable`、`read_pdf_metadata`、`update_pdf_metadata`）、`foldpdf/session.py`（`page_uid` 書籤錨定與歷史快照）、`foldpdf/server.py`（`/api/doc/bookmarks`、`/api/doc/metadata`、`/api/tools/crop_resize`）。 |
| PDF 差異比對 | `foldpdf/compare_text.py`（文字）、`foldpdf/compare_values.py`（重要數值）、`foldpdf/compare_scans.py`（掃描頁）、`foldpdf/compare_marks.py`（浮水印）、`foldpdf/compare_shapes.py`（外框與線條）、`foldpdf/compare_ops.py`（`compare_pdfs`、`build_compare_report_html`）、`foldpdf/server.py`（`/api/compare/*`）、`foldpdf/web/app.js`（`#stage-compare` 連續多頁捲動與等比例鎖定、`scrollToComparePage`、`#drawer-compare` 一鍵清空、`file_menu.js`）。 |
| 多檔批次處理 | `foldpdf/batch_ops.py`（`BatchManager`、`PIPELINE_ORDER` 含首步 `unlock`、`normalize_batch_steps`、`process_batch_pipeline_file`、`process_single_batch_file`）、`foldpdf/workspace.py`（`batch_presets` 無密碼範本持久化）、`foldpdf/server.py`（`/api/batch/*`、`/api/batch/presets`、`/api/dialogs/pick_batch_*`）、`foldpdf/web/batch_center.js`、`foldpdf/web/batch_preview.js`、`#stage-batch`、`#drawer-batch`。使用獨立 `batch_work_dir`（與 `export_dir` 分離），逐檔依序串接並在單檔完成後清理中間暫存，絕不覆蓋原檔。 |
| 整段改字 | `foldpdf/paragraphs.py`、`foldpdf/web/paragraph.js`，前端 `openParagraphEditor`、`withParagraph`、`offerWrap`。 |
| 只改幾個字 | `foldpdf/line_edit.py`（`PageText` 讀出每個字的位置，`change_line()` 移動、移除或加入字）、`editor_ops.change_lines()`、`show_changed_lines()`、`/api/doc/lines`，前端 `keepLetters`、`showLine`、`fetchLines`。做不到時丟出 `Unsupported`，改用底色遮蓋。 |
| 行內改字與文字框 | 前端 `sampleLineColors`、`openSingleBlockEditor`、`openInlineTextBoxEditor`、`finishInline`、`fitLineRoom` 及後端 `foldpdf/editor_ops.py`。原始 nw、nh 用於遮蓋與重新辨識，line_width、line_height 是調整後的頁面比例。 |
| 資源管理 | `foldpdf/session.py` 維護來源、歷程（預設 40 步，可在進階調整 40／10／1）及 PNG 快取（預設 80 張／64 MiB，省記憶體模式 20 張／16 MiB），切換時清前一分頁快取；`editor_ops.py` 提供 `unload_ocr_engine()` 釋放 OCR 模型。 |
| 暫存與匯出 | `foldpdf/temp_cleanup.py`（`make_owned_temp_dir` 於前綴編碼 PID、`scan_orphan_temp_dirs`、`cleanup_orphan_temp_dirs`）於啟動背景與 `檔案 → 進階…` 回收已結束程序殘留的 FoldPDF 暫存目錄；`foldpdf/server.py` 的 `_file_tool` 用個別暫存目錄，`_send_file` 分段傳輸。下載成品與工具輸入分開保存，閒置 24 小時或超過 30 份時清理下載，使用中的傳輸及另存受保護。 |
| 離線與線上使用手冊 | `docs/manual.src.html`（單一來源）、`scripts/capture_manual_screenshots.py`（合成繁中範本自動截圖與標號）、`scripts/build_manual.py`（同步產出 `foldpdf/web/manual.html`、`docs/index.html`、`docs/FoldPDF-使用手冊.pdf`）；`foldpdf/server.py`（`/api/help/open_manual_pdf`）與 `#manual-dialog` 提供軟體內雙入口。 |
| 更新與建置 | `foldpdf/updates.py`、`scripts/update_runner.py`、`scripts/build_windows.py`、`.github/workflows/`、`releases/RELEASE-*.md`。保持手動更新、檔案驗證及停用線上更新選項。 |

## v1.1.10 移動圖示列、存檔提示與首頁常用功能

- **存檔提示**：原本只有右下角 3.6 秒的小字，使用者以為沒有提示。有本機路徑的存檔一律呼叫 `app.js` 的 `showSaved(path, title)`（`#saved-notice`，8 秒，分割時顯示在主視窗）。`/api/saved/reveal` 只接受本次執行期間存過的路徑（`saved_paths`），由 `show_in_folder()` 開啟檔案總管並選取檔案。Word 匯出在關閉對話框後才顯示。
- **首頁常用功能**：`workspace.js` 的 `COMMON` 決定項目與說明，卡片由「工具」頁的卡片複製，點選時觸發原本的卡片。只在沒有最近檔案（或停用紀錄）、沒有搜尋且不在「已加星號」時顯示。
- `selection_bar.js` 的 `.grip` 可拖曳。放開後以可用空間的比例存成偏好 `selectionBarPlace`（`[x, y]`，空清單代表跟著文字），所以視窗大小改變後仍在畫面內。
- 固定位置後捲動不會隱藏，按兩下 `.grip` 清除位置。分割的兩側共用上層視窗的 `foldpdfIconSpot`。右鍵選單內的圖示沒有把手。
- `scripts/smoke_windows.py` 用真的滑鼠拖曳檢查。

## v1.1.9 選取文字後畫重點與右鍵選單

- **圖示列**：`foldpdf/web/selection_bar.js` 與 `#selection-bar`。放開滑鼠後出現在選取範圍的下方（往上拖曳則在上方），在選取的文字上按右鍵時，同一排圖示放在頁面選單最上方（`iconsFor()`）。第一版只顯示圖示而不開選單，使用者回報「在文字上不能右鍵」，所以右鍵一律要開啟選單。捲動、按 `Esc` 或點別處就消失。使用者要求以圖示呈現，不要改回文字選單。
- **標示**：`editor_tools.js` 的 `markText()` 建立 `textmark` 編輯項目，一頁一個。`parts` 是各行在整個標示內的比例，所以旋轉頁面也只存一般的框。三種樣式都是填滿的框，畫面與 `_draw_single_annotation()` 都用同一個路徑，兩行交界不會變深。標示跟著文字，不能移動或縮放。
- **點選標示**：沒有放接收滑鼠的元素，由 `bindMarks()` 以座標判斷，因此標示下的文字仍可再選取。
- **左側工具**：已有選取文字時，`螢光筆`／`底線` 經由 `host.markSelection()` 直接標示，分割時先看使用中的一側。
- **右鍵選單**：`showContextMenu()` 的項目可帶 `items`（子選單 `#pdf-context-submenu`）與 `key`。`/reader_text` 新增 `pictures`（`_pictures()`），讓「圖片」只在圖片上出現；物件超過 4000 個時為空值，選單照常顯示「圖片」。
- **子選單的滑鼠路徑**（使用者回報右鍵故障）：斜著移向子選單時會經過下面的項目，原本子選單會被換掉或關閉。`headingForSubmenu()` 依最近 0.2 秒的移動方向判斷，朝子選單移動時先不切換。`scripts/smoke_windows.py` 的 `right_click()` 在 Windows 用真的滑鼠檢查。
- **圖示的範圍與開關**：只有在選取的文字上按右鍵，選單才有圖示。偏好 `selectionBar`（「進階 → 閱讀與歷史」，預設開啟）只控制是否自動出現，分割的右側經由 `showsIcons()` 讀取主視窗的設定。

## v1.1.8 朗讀

- **語音**：`foldpdf/web/speech.js` 使用 WebView2 的 `speechSynthesis`，只列出 `localService` 為真的語音，因為線上語音會把文字傳到網路。沒有加入任何套件或模型。
- **閱讀順序**（使用者回報分成區塊的版面會由左唸到右）：`foldpdf/web/reading_order.js` 的 `blocks()` 先把同一個外框或底色內的文字放在一起（`/reader_text` 的 `boxes`，由 `_frames()` 取得），再依最寬的空白反覆切成區塊。每列都有並排短文字且沒有自己標題的視為表格，逐列讀。`reader.js` 也用這個順序放置選取層，所以選取與複製不會跨到旁邊的區塊。沒有外框、文字又短的並排清單仍可能被當成表格。
- **文字**：`paragraphsOf()` 接回斷行，`sentencesOf()` 斷句並保留每句在頁面上的位置。頁面上下緣 10% 內，與前後兩頁相同（數字除外）的行視為頁首頁尾。
- **聲音**（使用者試聽第一個測試版後決定）：只有 Yating 比較自然，所以有安裝時全部由它朗讀，也不顯示聲音選單。沒有 Yating 的電腦才列出其他語音。
- **選取的文字**（使用者回報選取後仍從頭開始唸）：`selection()` 依選取範圍切出每行的部分與位置，朗讀列自動換成「選取的文字」。按朗讀列時瀏覽器可能清除選取，所以用 `onBar` 保留。
- **按鈕位置**：第二個測試版移到分割按鈕旁邊，使用者要求放回左側，與搜尋之間以「|」分隔。視窗較窄時隱藏在別處也有的按鈕，避免「儲存 PDF」被切掉（v1.1.7 就有的問題）。
- **最愛的外觀**：`styles.css` 的 `.rail-item.favorite`。使用者要求白底、較大的 `✦`，且最愛下方不要分隔線（試過後要求拿掉）。自訂工具視窗用 `✦`／`✧`。文件的「已加星號」是另一個功能，仍用 `★`。原本的綠底也蓋掉滑鼠移過與使用中的底色。
- **Windows 視窗檢查偶發失敗**：建置 51958919079 在「拖出分頁」等不到新視窗，同樣的程式之後連跑 14 次都通過，當時原因未確定。v1.1.9 在十台全新機器上記錄事件，發現檢查開始時啟動畫面還在，較慢的機器會按到啟動畫面，現在會先等它消失（最可能的原因）。`scripts/smoke_windows.py` 失敗時會印出滑鼠位置、最前面的視窗與頁面狀態，再發生時先看這段紀錄。字型下載失敗會自動重試。
- **Edge 的線上語音**（使用者詢問「曉臻 Online (Natural)」）：微軟沒有開放第三方程式使用 Edge 或朗讀程式的自然語音，內容也會傳到微軟的伺服器。正式管道是 Azure 語音服務，需要帳號與金鑰。**尚未核定**，不要自行加入。
- **語音的決定**（2026-12-27）：使用者詢問 Claude、Gemini、GPT 的語音，了解都需要上網且另外計費後，決定先維持 Yating。Kokoro 離線語音也先不做，除非使用者再提出。
- **播放**：一次只送出一句。暫停時取消目前這句，繼續時從最近的 `boundary` 位置開始，不使用 `speechSynthesis.pause()`，因為引擎的佇列由所有頁面共用。
- **只唸一份**：`quietOthers()` 暫停分割的另一側，並以 `/api/speech/start` 通知其他視窗（`/api/state` 的 `quiet` 計數）。
- **行尾連字號**：PDFium 以控制字元 2 表示，`_visual_lines()` 原本略過，改字後會遺失連字號，已修正。
- **驗證**：`tests/test_speech.py` 以替身語音檢查唸出的內容、順序、標示、暫停與說明。另在 GitHub 的 Windows 環境加裝虛擬音效卡與「中文（台灣）」語音，用原始碼開真的視窗實際朗讀：列出 Hanhan、Yating、Zhiwei 與英文語音，中英文會換聲音，句子標示、翻頁、2 倍速、暫停後繼續都正常。沒有音效裝置時語音會回報錯誤，朗讀列會提示檢查喇叭。聲音好不好聽、多音字與實際喇叭播放待使用者確認。`scripts/smoke_windows.py` 每次建置會確認視窗裡看得到內建語音。

## v1.1.7 多個視窗

- **架構**：同一個程式、一個 pywebview，每個視窗各有一個 `FoldPDFAppState` 與自己的 `FoldPDFServer`（不同連接埠）。頁面因此不需要知道有其他視窗。`foldpdf/windows.py` 的 `WindowGroup` 記錄所有視窗，最後使用的排在最後面。
- **共用**：以 `sibling=` 建立的視窗沿用同一個 token、鎖、`workspace`、`merge_queue`、`batch_manager`、`updates`、`export_dir` 與下載清單。分頁、事件、列印與關閉旗標各自獨立。
- **移動分頁**：`FoldPDFAppState.detach()` 把 `DocumentSession` 物件移到新視窗的 `tabs`，復原紀錄、暫存資料夾與復原草稿都不變。視窗開不起來時放回原位。頁面端的未儲存編輯、復原步驟、閱讀位置、雙頁與掃描修正選項由 `handoff` 帶過去（`detachTab()`、`receiveTabs()`），圖片只傳一份（`packWork()`）。
- **第一個視窗**：檔案總管只認得它的伺服器（`instance.json`），所以視窗關閉後伺服器仍要留到最後（`window_closed()`）。收到的檔案由 `window_for()` 轉給最後使用、或已開啟該檔的視窗。
- **重複開檔**：檔案已在另一個視窗時丟出 `OpenInOtherWindow`，並把那個視窗帶到前面，避免兩邊互相覆蓋。
- **拉出分頁**（使用者試用第一個測試版後要求）：分頁改用 pointer 事件（`bindTabDrag()`），不再是 HTML 拖放，所以視窗外不會出現禁止符號，也能在按鍵放開前就開視窗。離開分頁列 24 px 即呼叫 `/api/window/detach`（`follow`）。新視窗由 `follow_pointer()` 移動，直到放開滑鼠左鍵。GitHub 的 Windows 環境約 0.3 秒出現視窗，內容稍後載入。
- **放回另一個視窗**（使用者要求）：拖曳中的 `follow_pointer()` 以 `_tab_bar_below()` 尋找正下方的 FoldPDF 視窗，只有滑鼠在標題列或分頁列時才算，中間有其他程式的視窗則不算。可以放回時視窗變半透明。放開後由 `let_go()` 記錄目標，頁面收到 `dock` 後以 `dockTabs()` 送出未套用的編輯，`dock_tabs()` 移動 `DocumentSession`。目標視窗的 `/api/state` 出現 `arrivals`，由 `takeArrivals()` 接手並依放開的位置排列。頁面還沒載入就放回時，直接轉交原本的 `handoff`，新視窗先隱藏，等 WebView2 載入後才關閉。
- **開新視窗**：「檔案」選單與 `Ctrl+Shift+N` 呼叫 `/api/window/new`。桌面捷徑維持叫回最後使用的視窗（使用者同意），避免連點或找視窗時多出空白視窗。
- **解除分割**（使用者回報只剩左邊的分頁）：以隨機操作沒有重現文件遺失。右側文件原本會回到舊的排列位置，分頁多時會捲到看不見的地方，畫面也固定顯示左側。`dissolvePair()` 改為兩份排在一起，並停在使用中的那一份。只有右側有文件時不再回到首頁。
- **只剩一個分頁**：`/api/window/move` 讓整個視窗跟著滑鼠，最大化時先還原。
- **分割**：`split` 記錄左右兩側，空著的一側也會帶過去。兩側都空時沒有任何分頁，由頁面以 `split_stays` 告訴伺服器原視窗還有空白分割。
- **拖進分割**：只在畫面上有分割時保留（左右放入區）。沒有分割時拖到頁面不再變成分割，因為使用者認為往下拉就應該是新視窗。
- **新視窗位置**：`window_place()` 使用原視窗還原後的大小，並限制在滑鼠所在螢幕的工作區內。拖曳不使用 Windows 的標題列移動，因此拉出時沒有貼齊半邊的效果，放開後拖標題列才有。
- **設定同步**：其他視窗的 `/api/state` 會多出 `settings` 計數，頁面再以 `/api/window/shared` 取得設定並發出 `foldpdf-settings`。合併清單在視窗取得焦點時更新。
- **分割兩側的復原**：`exportTabDraft()`／`importTabDraft()` 一併帶著未套用編輯的復原步驟，換邊與放進分割後仍可復原。
- **瀏覽器模式**：沒有 pywebview 時不提供新視窗（`BOOT.moreWindows`）。
- **暫存清理**：`is_pid_alive()` 原本讀到先前呼叫留下的錯誤碼 5，會把已結束的程式當成還在執行。改用 `use_last_error=True`，在 Windows 建置時的測試發現。
- **驗證**：`tests/test_windows.py`（伺服器與 Chrome 實際拖曳），以及 `scripts/smoke_windows.py`：在 GitHub 的 Windows 環境開真的視窗，用滑鼠把分頁拉出並確認視窗跟著移動、只有一個分頁時移動視窗、從選單移動、關閉第一個視窗後再由 IPC 開檔。多螢幕、不同顯示比例與實際拖曳手感待使用者確認。

## v1.1.6 詳細版使用手冊

- **內容**：`docs/manual.src.html` 重寫為功能索引加 13 章，每一節是 `<section class="topic" id>`，章節內的連結與編號互相對應。內容逐項對照介面文字與程式，不照舊手冊沿用。
- **更正的舊說明**：沒有橢圓章；簽名板不能匯入圖檔；裁切只能輸入公釐，不能拖曳邊界；常用章按鈕是「儲存設定」（`F1` 說明一併修正）。塗黑過的頁面會變成圖片，裁切只改 CropBox，都已寫進手冊。
- **建置**：`build_manual.py` 從頁面讀取章節，不再寫死書籤。PDF 會產生兩次，第一次取得頁碼，第二次填入目錄。
- **畫面**：`capture_details()` 新增第 12 到 26 張，`_shoot(..., clip=...)` 可只截取一部分。
- **塗黑標記**：`renderOverlay` 只在標記夠寬時顯示「待永久塗黑」，其他情況放在提示文字。
- **彎曲**：`item.bend` 是曲線中點在頁面上的位置，`linePoints()` 由兩端與 `bend` 算出 33 個點（箭頭再加箭頭尖端），PDF 端仍是一般 `ink` 折線，不需改動。`isArrow`／`isLine`／`lineEnds` 為判斷入口，移動、貼上與改線寬都要一併處理 `bend`。工具還在手上時只提供節點，不提供端點，避免擋住下一條線的起點。
- **合併畫面**：`merge_page.js` 與 `#merge-prep-modal`（改為分頁列以下的整頁畫面，id 沿用）。縮圖由 `/api/merge/preview` 提供，Office 檔只顯示格式。卡片依檔案 id 重複使用，排序時不重新載入。`MergeQueue._past` 供復原，`_release_uploads()` 會保留還能復原的檔案。快捷鍵在 capture 階段處理，不會傳到後面的文件。「關閉」會清空清單，點分頁離開則保留。
- **取代後字型改變**（使用者回報，附截圖）：原因是整行遮蓋後以單一字型重打，粗體認不出來（瀏覽器產生的 Type 3 字型，PDFium 不回報名稱），Windows 字型的中文名稱也對不上 PDF 裡的英文名稱。現在只改字的草稿帶有 `in_place`（原文），由 `change_lines()` 直接修改頁面內容串流：沒改到的字保留原本的編碼與字型，後面的字移動，新字優先用文件內同名字型的其它子集，沒有才嵌入 `match_font()` 找到的字型。調整字型、字級或文字框大小會移除 `in_place`，回到整行重寫。
- **合併畫面的縮放條**：依使用者意見由底部移到上方工具列，視窗窄於 920 px 時工具列改為兩排。
- **取代後停留**（使用者要求）：`reader.js` 的 `result` 是剛取代的字，存在時按鈕顯示「下一筆」，`move()` 才離開。復原時以 `find(false, at)` 回到同一筆。取代列的 `#find-count` 固定預留最長訊息的寬度，視窗變窄時縮小輸入框，不壓縮文字與按鈕。
- **右側工具列的最愛**：`updateRailDropTarget()` 只在同一組（最愛或一般）裡找位置，拖曳不再改變 `favorites`。
- **自訂右側工具列視窗**：改用 pointer 事件拖曳（`startToolDrag`／`dragTool`），停在邊緣時以計時器捲動，右側工具列的長按拖曳也相同。↑↓ 按鈕已移除，鍵盤可在 ⠿ 上按上下鍵。
- **寬度規則**：先用同欄的右緣，再用到旁邊文字、表格框線（從頁面影像判斷）或頁邊之前的空間，仍不夠才壓縮。靠右或置中由周圍的行判斷。底線、框線等圖形不會移動。
- **改字預覽**：畫面上的結果是伺服器以同一段程式產生的圖片（`.as-saved`），等待時不顯示替代字型。做不到的行由前端以最接近的字型顯示。
- **改字驗證**：`tests/test_line_edit.py`。另以手冊、Chrome 與 LibreOffice 產生的 PDF、特殊檔案逐行改字並比對，其它行的像素沒有改變。600 頁、24,000 筆取代約需 1 到 2 分鐘（Linux）。
- **首頁拖入多檔**：`onHome()` 為真時由 `openSeveral()` 各開一個分頁，結束後停在第一份，有密碼的最後再逐一詢問。`_bind_desktop_drop()` 一次回傳所有路徑，缺任何一個就改傳內容。閱讀文件時拖入多檔，以及拖入資料夾，仍是右側合併清單。使用者已在 Windows 確認。
- **說明選單**：移除「本次更新項目…」，內容保留在「檢查更新…」的視窗。
- **剛畫好的物件**：`restyleObject()` 改用 `framedObject()`，工具在手上也會套用設定。
- **搜尋取代列**：`#find-bar` 為容器查詢的容器，內容放在 `.find-grid`，寬度 880 px 以上排成一列。
- **說明選單**：`bindHelpMenu()` 與 `.help-dialog` 視窗。`F1` 改為直接開啟手冊，`Shift+F1` 為快捷鍵。選「檢查更新…」即視為手動檢查，會直接連線。`#whats-new` 為本次更新項目，發版時要一起更新，`data-version` 有測試把關。
- **穩定測試找到並修正**：`transfer_rotation_to_content()` 只能用於屬於 writer 的頁面，旋轉頁統一尺寸必定失敗；pypdf 直接讀 AES 檔需要 `cryptography`，改先經 pikepdf；檔尾缺損時 qpdf 不會補上 `/Size`，改在 `_open_pikepdf()` 補值，開檔與批次以 `is_writable_pdf()` 判斷是否修復；塗黑以 `MAX_REDACT_PIXELS` 限制像素；`scan_ops.TINY` 略過極小圖片；分頁關閉時的讀取改回應 409。
- **穩定測試方式**：API 長時間循環 400 輪、重複開檔存檔 360 次（記憶體穩定在 167 MB）、600 頁文件、120 份合併與批次、23 種特殊檔案乘以 28 項工具、12 個執行緒同時存取、強制結束後復原，以及隨機操作介面。都在 Linux 上以合成檔案執行，Windows 實機仍待使用者確認。
- **驗證**：新增 `test_lines_and_arrows_bend_at_the_node_in_their_middle`、`test_what_was_just_drawn_follows_the_settings_of_its_tool`、`test_rotated_and_cropped_pages_can_be_resized`、`test_batch_takes_restricted_and_damaged_files` 等，`test_files_from_explorer_are_seen_and_put_in_order_before_merging`、`test_what_was_taken_off_the_merge_list_can_be_undone`，以及 `tests/test_manual.py`。完整測試 357 項通過。

## v1.1.5 拆分與抽取

- **拆分計畫**：`split_ops.plan_split()` 決定每一份的頁面與檔名，`/api/doc/split_plan` 供面板即時顯示，`/api/tools/split` 以同一個函式拆分，因此畫面上的檔名就是實際檔名。`split_plan` 刻意不放在 `/api/tools/`，避免預覽時寫入未儲存的編輯或掃描檔修正。原本的 `split_every_n` 已移除。
- **介面**：`#drawer-split` 與 `split_tool.js`。使用者看不懂書籤拆分、全選沒有回饋、邏輯奇怪，因此改成先選「拆成多份／抽取成一份」，以 `data-split-for` 只顯示相關欄位，兩者共用一個頁碼欄並顯示已選頁數。`showBookmarks()` 帶使用者到左側書籤欄。沒有 Windows 對話框時逐一下載，超過 `DOWNLOAD_LIMIT` 的一半則請使用者改用 ZIP。
- **書籤**：`bookmarks_for()` 換算每一份的書籤頁碼與層級，抽取也使用。同一頁有多個書籤時無法分開，檔名以「、」連接。第一個書籤之前的頁面存成「開頭頁面」。
- **首頁最近開啟**：`.home-recent-card` 為 `overflow: hidden` 且會縮小，超出的列被裁掉（使用者回報）。改由 `.home-recent-rows` 捲動，驗證為 `test_a_long_recent_list_scrolls`。
- **存檔**：`batch_ops.fill_new_folder()`（批次的「存到資料夾」共用）建立不重複的資料夾，`add_to_folder()` 放進既有資料夾並為同名檔案編號。失敗時會移除已寫入的檔案。
- **抽取**：「直接另存成 PDF」與頁面右鍵的另存共用 `saveExtractedPages()`。
- **驗證**：新增 `test_split_into_separate_files_without_a_zip`、`test_split_and_extract_save_without_a_zip` 與 `tests/test_split.py`。完整測試 296 項。

## v1.1.4 掃描檔修正後的截圖與繪圖

- **原因**：`modeStarting` 在拿起任何左側工具時都會執行 `scanFix.run()`，`captureArea()` 也會再呼叫 `settleScan()`，因此只看不改的截圖也會修正整份文件。
- **修正**：截圖不再套用修正，改由 `scanFix.shown()` 送出畫面上預覽的選項，伺服器以 `scan_page()` 只處理該頁並沿用預覽的暫存結果，再套用未儲存的編輯與裁切。關閉預覽時截取原本的頁面。
- **繪圖工具**：`modeStarting` 只在改字、區域遮蓋、塗黑，或 `scanFix.canWait()` 為否時（範圍不是整份文件，或預覽已關閉）才先修正。其餘工具與貼上（`settleForDrawing`）直接放在預覽上。
- **順序**：`scan_fix` 不再先把未儲存的編輯寫入 PDF（`Editor.changesText()` 為真時除外），所以修正後的頁面在下、畫好的內容在上，與畫面一致，且仍可調整。`commitAnnotations()` 會先 `settle()`，避免編輯寫進未修正的頁面。
- **掃描檔修正的起始選項**：使用者轉達回饋，要求改回預設全選並記住上次的選擇（取代 v1.1.0 的「預設不勾選」）。`scanStart` 存於 `workspace.json` 的 `scanChoice`，單檔與批次共用。只在面板為該文件開啟時帶入（`openHere()`），分割的另一側在切換過去之前不受影響。全部取消不會被記住，套用後該文件的勾選仍會清除。`tests/test_scan.py` 以 fixture 將起始值設為全部不勾，預設行為另有專門測試。
- **橡皮擦**：`bindEraser()` 以半徑 14 px 的圓判定（`erasedAt()`，與 `styles.css` 的游標圓圈一致），拖曳一次算一個復原步驟。圖片、印章與簽名由 `pictureAt()` 處理，只在點擊且該處沒有筆畫時移除。
- **驗證**：新增 `test_a_capture_takes_the_scan_preview_and_leaves_the_document_alone`（含分割右側）、`test_drawing_on_a_scan_preview_corrects_the_document_only_when_saving`、`test_scan_correction_goes_under_drawings_and_comes_first_where_it_must`，`test_eraser_takes_what_its_circle_touches`，`test_scan_tool_starts_with_everything_and_then_with_the_last_choice`、`test_only_a_complete_scan_choice_is_kept`，並依新行為更新分割與未儲存提示的測試。完整測試 288 項。

## v1.1.3 截圖

- **截圖**：`ed.mode === "capture"`，框選範圍存在 `capture`，由 `showCapture()` 畫在頁面層，按鈕列 `#capture-bar` 由 `placeCapture()` 依可視範圍定位。`takeCapture()` 經 `captureArea()` 呼叫 `/api/doc/page/capture`，伺服器以 `export_page_pdf()` 單獨輸出該頁、套用未儲存的編輯，再由 `capture_page_area()` 只繪製框選範圍（200 至 400 dpi，不低於螢幕解析度）。文件本身不變。有待塗黑區域時不能截圖。
- **辨識文字**：一律辨識看得到的畫面，不讀 PDF 文字層，避免取出已被遮蓋的內容。`image_text()` 把同一列排在一起，欄位以 Tab 分隔。
- **貼回 PDF**：截圖像素比螢幕多，因此 `clipboard().capture` 記住紙上的寬度，貼回時維持原尺寸。
- **右鍵貼上**：選單沒有貼上事件，`navigator.clipboard.read()` 在 WebView2 會先詢問權限，因此 Windows 由伺服器 `clipboard_picture()`（`PIL.ImageGrab`）讀取，其他環境才由頁面讀取。`pasteAt()` 貼在按右鍵的位置，剪貼簿有圖片就貼圖片，否則貼上複製的物件。
- **貼上變大的原因**：`pastePicture()` 固定以 96 dpi 換算（1 px＝0.75 pt），頁面縮放或 Windows 顯示比例不是 100% 時，貼上的截圖就與螢幕上看到的大小不同。
- **修正**：以 `page.width / 圖層寬度 / devicePixelRatio` 換算，截圖的一個像素對應螢幕的一個像素。放不進頁面的圖片（例如照片）仍縮到頁面的六成。
- **驗證**：新增 `test_a_pasted_screenshot_is_as_large_as_on_the_screen`，在顯示比例 100%、125%、150% 與兩種頁面縮放下測試，修正前三項皆失敗。另新增 `test_part_of_a_page_is_captured_as_picture_and_as_text` 與 `test_capture_takes_the_area_that_is_shown`（四種旋轉）、`test_windows_clipboard_picture`。完整測試 282 項。`smoke_packaged_exe.py` 在 Windows 建置時以打包後的程式讀取真正的剪貼簿圖片，並驗證截圖與辨識。

## v1.1.2 物件調整大小

- **調整大小**：`addGrips()` 在選取外框加上控制點，直線、箭頭與底線為兩個端點（`withEnd()`），其他為四角與四邊（`withSize()`）。箭頭由 `arrowPoints()` 重新產生，箭頭大小不隨長度變形。`Shift` 讓端點對齊 45 度、讓圖形維持比例。外框太小時只顯示放得下的控制點。拿著畫筆工具時不顯示控制點，避免接著畫的線被攔截，按 `Esc` 會放下工具並保留選取。線條與圖形在復原後仍保持選取。
- **更改樣式**：選取線條、圖形或便利貼時，`updateFloatingBar()` 顯示同一條設定列並由 `showObjectStyle()` 帶入物件的值，`restyleObject()` 寫回物件。單頁時設定列浮在頁面上（`.for-object`），避免選取時頁面位移。連續拖曳顏色只算一個復原步驟。`restoreToolStyle()` 讓下一次繪製沿用工具原本的設定。
- **貼上截圖**：複製、剪下與貼上改由 `copy`／`cut`／`paste` 事件處理（`clipboardEvent()`），不再攔截按鍵，否則瀏覽器不會送出貼上事件。複製物件時在系統剪貼簿放入 `application/x-foldpdf-object`，因此貼上的永遠是最後複製的內容。分割時由 `sideClipboard` 轉給右側。
- **自訂工具列**：原本只在設定裡，使用者不知道已有此功能。右側工具列底部加入 `btn-customize-rail`，開啟同一個視窗。清單的圖示直接複製工具列按鈕的 `.rail-ico`。
- **環境與授權**：原本在設定與說明之間搬移同一張卡片，現在固定放在說明。
- **驗證**：新增 `test_drawn_lines_and_shapes_can_be_resized`、`test_selected_objects_change_their_style_and_pictures_are_pasted`，完整測試 273 項，Linux 與 Windows 建置各執行一次。

## v1.1.1 檔案總管合併與多開修正

- **蓋掉文件**：`state.docFromMerge` 只記得「合併過」，不管目前是哪一份，所以下一次合併會用 `session.open_path()` 取代顯示中的分頁。與檔名相同無關，自動命名的結果看起來像同名。現在 `state.mergeResult` 記住結果的分頁與 revision，`showsMergeResult()` 成立且結果未編輯、未儲存時才取代，其餘一律開新分頁。
- **合併清單**：檔案總管每個檔案各啟動一次程式，清單會分批送達，因此不能在合併後立刻清空（「調整順序重合併」還要用）。`MergeQueue.mark_merged()` 標記已合併，之後第一個 `from_external` 檔案才清空並讓 `batch` 加一。重新排序、從面板加入檔案，或按「調整順序重合併」會取消標記，之後送來的檔案會加進同一份清單。使用者後來指出，看到舊檔案是因為按了「先保留清單」：`keep()` 把清單標為 `kept`，有新檔案加入時在合併視窗標示「上次保留」，並提供 `drop_kept()` 一次移除。
- **底部空白**：停在背景的右側分割（`.split-pane-host.is-parked`）保留原本高度，上方出現提示列時會超出中央區域 36 px，`scrollIntoView()` 便把整塊往上推。改為 `position: fixed`，不參與版面。
- **重複開啟**：多開時檔案總管每個檔案各啟動一次程式並轉交給主視窗。原本只等 1 秒，逾時便在 20 秒內持續重送，主視窗每次都再開一次。現在 `try_forward_with_retry()` 每次轉交帶 `request_id`，`FoldPDFAppState.first_time()` 只處理一次，等待時間改為 5 秒。
- **找不到頁面**：外部開檔會先切換伺服器的使用中分頁，視窗約 0.45 秒後才知道，期間要求的頁面會到錯的分頁找。`pageRenderUrl()` 與 `apiGet("/api/doc/page/…")` 現在一律註明分頁。
- **掃描檔修正不再自行還原**：使用者多次回報切換分頁或編輯另一側後恢復原狀。原因是工具面板一收起就清除勾選。現在勾選依分頁存在主視窗的 `scanChoices`（分割的兩個視窗共用），`active()` 在有未套用的修正時也成立，與面板是否開啟無關。`settleScan()`／`scanFix.run()` 會在儲存、列印、匯出、進入組織頁面、開始編輯（`modeStarting`）及 `needsDocument` 的請求前先套用，避免編輯位置與畫面不符。v1.1.0 段落中「關閉工具會清除勾選」已不適用。測試為 `test_scan_choices_stay_with_a_split_while_another_tab_is_shown`、`test_editing_one_split_side_does_not_take_back_the_scan_correction_of_the_other`。尚未處理：在閱讀模式從左側縮圖把頁面拖到其他文件時，複製的是套用前的頁面。
- **淺灰紙張**：使用者回報同一份文件有的頁面變白、有的仍偏灰。`_whitened()` 的略過門檻由 246 改為 250。變白程度固定，不提供調整。測試為 `test_nearly_white_paper_turns_white_too`。
- **複製畫好的物件**：使用者要求像小畫家一樣以快捷鍵與 `Ctrl` 拖曳複製。原本線條與圖形畫完無法選取，現在選取模式下由 `.shape-hit` 接收點選、`.shape-frame` 顯示外框，`dragObject()` 移動，`leaveCopy()` 在 `Ctrl` 拖曳時留下一份。拿著畫筆工具時由 `objectUnderCtrl()` 以幾何距離判斷。`objectAction(ev)` 處理按鍵，`clipboard()` 存在主視窗供分割兩側共用，未使用系統剪貼簿。筆畫的 `points` 與復原紀錄共用，移動時必須換成新陣列。調整大小於 v1.1.2 加入。測試為 `test_drawn_objects_are_copied_moved_and_deleted_like_in_a_drawing_program`。
- **組織頁面快捷鍵**：使用者要求。`organizeAction(ev)` 判斷按鍵並回傳動作，全選、旋轉、刪除直接觸發既有按鈕，因此按鈕停用時按鍵也無效。`selectRange()` 處理 Shift，`shiftSelected()` 以 `reorderPagesByDrop()` 移動並依序執行。分割時由 `forwardKeyToRightPane()` 轉給使用中的一側。測試為 `test_organize_view_works_from_the_keyboard`。
- **切換按鈕**：掃描檔修正的角度與強度由系統選單改為 `.segmented`（單選按鈕），`scan_fix.js` 在群組元素上定義 `value`，讀寫方式與選單相同。其他工具的系統選單尚未調整。
- **合併完成視窗**：依使用者建議移除「直接列印」，主要按鈕改為「繼續編輯」並與「另存合併 PDF」交換位置，開啟時焦點在主要按鈕。
- **測試**：`test_a_slow_opening_is_not_repeated_after_the_tab_was_closed`、`test_opening_several_files_at_once_loads_every_page_from_its_own_tab`、`test_files_from_explorer_start_a_new_list_after_a_merge`、`test_merging_from_explorer_twice_with_a_split_open`、`test_a_new_merge_never_replaces_a_document_in_a_split`，均確認在修正前會失敗。
- **驗證**：完整測試 271 項，Linux 與 Windows 建置各執行一次。

## v1.1.0 多組分割與掃描檔修正

- **多組分割**：`state.splitPairs` 保存分頁列上的每一組，`state.splitPair` 是畫面上（或最後一次顯示）的那組。`splitGroups()` 在每次重畫前整理：畫面上的那組依實際顯示更新，同一份文件從其他組移除，缺了文件的等待組會解散。切換走 `restoreSplitPair(side, pair)`，開新組走 `startSplit(tabId)`，解除走 `dissolvePair(pair)`。只有一個 iframe，因此只有最後顯示的那組保持載入。
- **校正傾斜**（`scan_ops.py`）：`measure_tilt()` 取筆畫下緣與右緣，找出讓投影最集中的角度，分別得到橫向與縱向的歪斜。`_straighten_page()` 只在內容前加上 `cm` 矩陣，不重畫頁面，隱藏文字與註解位置一起轉動。PDFium 顯示旋轉後的圖片時角度最多差 0.1 度，以 Poppler 核對過矩陣本身正確。
- **去除黑點**：`_specks()` 先估計黑點旁文字的高度，再看大小（句點約為字高的 1/7）、是否與文字同一行、是否在字母正上方、是否成排或密集。表格線不算文字。只改有黑點的圖片。以使用者的測試範本量測，「標準」清除約 82–89%，沒有誤刪標點；「加強」每頁會誤刪數個小點。標點的保護在 `test_punctuation_survives`，清除率在 `test_most_specks_go_even_between_letters_and_table_rules`，調整門檻時兩項都要看。
- **清除黑邊**：`_without_edges()` 逐邊計算黑色從邊緣往內延伸多深，須連續達該邊的五分之一。離邊緣有距離的細線視為表格外框，有顏色的色帶與深色大圖不處理。補色取自緊鄰的紙張。分條存放的掃描圖只處理左右兩側。測試為 `test_black_scanner_edges_are_removed`。
- **紙張變白**：`_whitened()` 找出頁面最常見的淺色當作紙色，估計各處的紙色後逐色相除，所以墨水顏色不變。比周圍紙張暗 6% 以上的平整區塊視為表格底色而保留；紙色範圍不到 35% 的頁面視為照片，不處理。黑白單色圖不處理。測試為 `test_paper_turns_white_and_ink_keeps_its_color`。
- **只轉一次**：自動轉正的頁面會留下 `/FoldPDFStraight` 標記，之後不再量測。預覽的角度與清除結果依頁面存在 `app_state.scan_results`（批次為 `BatchManager._scans`），改變其中一項不會重算另一項。套用後會取消勾選（使用者要求）。
- **介面**：單一文件為 `scan_fix.js`（`/api/doc/page/<uid>/scan_preview` 與 `/api/tools/scan_fix`），批次步驟為 `scan`，排在解除密碼之後。兩邊的選項、預設值與文字須一致：偵測結果都由 `window.describeScan()` 組字，預覽都由 `scan_ops.scan_page()` 產生（傾斜與清除分開快取），批次以 `X-Scan-Found` 標頭回傳結果。測試為 `test_batch_step_works_like_the_tool_for_one_document`。`PICTURE_OPERATIONS` 內的步驟可直接處理圖片並保留圖片格式。
- **分割時的預覽**：工具面板會跟著使用中的一側移動。`scan_fix.js` 的 `active()` 看的是整個視窗正在用的工具（`toolInUse()`），所以另一側會保留自己的預覽，直到工具關閉或換成別的工具。`handOverTools()` 移動面板期間以 `movingTools` 暫停同步，結束後由 `syncScanPreviews()` 更新兩側。由使用者回報，測試為 `test_each_split_side_keeps_its_scan_preview`。
- **預覽視為未儲存**：使用者把勾選後的預覽當成已完成，因此回報沒有橘色圓點、關閉不詢問。現在 `choices` 依分頁記住勾選，偵測到會改變頁面時 `unapplied()` 為真，圓點、關閉、全部儲存與結束程式都會計入（`hasUnapplied()`），`saveCurrentDocument()` 會先執行 `scanFix.run()`。關閉工具會清除勾選。測試為 `test_a_scan_preview_counts_as_unsaved`。
- **建議中，尚未核定**：OCR 與「擷取頁面到新分頁」完成後，在提示列加「取代原本的分頁」按鈕（使用者詢問工具儲存後是否要取代目前頁面，已回覆此建議，等待決定）。
- **批次預覽滾輪**：`batch_preview.js` 的 `#batch-viewport` 處理 `wheel`，頁面還能捲動時不翻頁，往回翻會停在上一頁底部。捲動條 `#batch-scroll` 把所有頁面當成上下相接，`syncBar()` 換算位置，拖曳中略過的頁面不會繪製。鍵盤操作也在同一個檔案。測試為 `test_wheel_turns_pages_in_the_batch_preview`、`test_batch_preview_has_a_scroll_bar_for_all_pages`。
- **限制**：不處理梯形與彎曲。以上數據都來自合成頁面，尚未用真實掃描檔驗證。
- **黑邊與摺痕**：掃描器留下的黑邊是直的，會誤導直線的角度，所以先移除碰到頁邊的筆畫，並要求至少三條直線才校正表格的垂直。
- **測試**：`tests/test_scan.py`、`test_several_splits_stay_side_by_side_in_the_tab_bar`。
- **驗證**：完整測試 260 項，Linux 與 Windows 建置各執行一次。

## v1.0.9 跨文件拖曳頁面

- **流程**：`bindPageDrops()` 掛在 `#organize-grid` 與 `#thumb-list`，以插入線標示位置。自己的頁面走 `reorderPagesByDrop(uids, index)`，另一側的頁面走 `insertDraggedPages(index)`。
- **分工**：來源視窗以 `requestPageCopy()` 送出請求，因為只有它知道尚未寫入的編輯。目標視窗先寫入自己的編輯再插入，否則頁碼位移後編輯會落在錯的頁。
- **伺服器**：`/api/tabs/copy_pages` 加上 `at_index`。有指定位置時不切換分頁，`active_tab_id` 回傳來源分頁，避免右側視窗誤認自己的文件。
- **測試**：`test_pages_are_dragged_to_a_place_in_the_other_document`、`test_dragged_pages_keep_unsaved_edits_of_both_documents`、`test_cross_tab_copy_is_independent_and_undoable`。
- **右側面板高度**：使用者回報選下方文件時，歷史紀錄與工具面板縮到下半部。下方文件的面板畫在它自己的 iframe 內，所以有面板時（`.lower-tools`）iframe 改為涵蓋整個高度，再以 `clip-path` 只露出下半部與右側面板；子視窗的內容以 `--lower-y` 下移，對話框與右鍵選單也限制在下半部。調整分界高度的算式在主視窗與子視窗各有一份（`styles.css`），修改時要同步。
- **複製與移動**：選擇在分隔線上的 `#page-drag-mode`，存於 `localStorage` 的 `foldpdf.pageDrag`，`Shift`／`Ctrl` 可暫時切換（`dropMoves()`）。移動時 `copy_pages` 帶 `move`，先插入目標再從來源刪除，兩邊的歷史紀錄寫入同一個 `move` 標記。`/api/doc/undo`、`redo` 收到 `linked_tabs`（沒有未寫入編輯的分頁）時一起復原或重做；另一份文件之後又有變更時只處理目前這份，並以 `left_behind` 提示。從歷史紀錄清單直接跳步不會連動。
- **由下往上卡頓的原因**：pywebview 在主視窗的 `body` 監聽 `drop`，會把事件中的每個元素連同整個頁面轉成文字傳給 Python。以 pywebview 6.2.1 的程式碼在 Linux 的 Chrome 實測，約 11–15 MB、停住 1.2–1.7 秒；下方是 iframe，沒有這個監聽。現在 `body` 的最後一個 `drop` 處理只放行等待路徑的檔案，並清空事件中的元素。新增拖放功能時不要讓事件繞過這裡。
- **新增測試**：`test_moved_pages_leave_the_source_and_one_undo_restores_both`、`test_pages_are_copied_or_moved_between_split_documents`、`test_dropped_pages_do_not_reach_the_desktop_bridge`、`test_tool_panel_keeps_its_height_for_the_lower_document`。
- **分割空位的檔名**：`.split-empty-tabs .btn` 改為區塊並靠左，原本置中的 flex 按鈕會把長檔名兩端切掉。測試為 `test_long_names_in_an_empty_split_start_at_the_left`。
- **取代的標記位置**：原本以「整行寬度 ÷ 字數」估算，字寬不同就會偏。`search_pdf_text(editable_lines=True)` 現在附上每個字的左右邊界 `edges`（以 UTF-16 計數）；OCR 與已編輯的行以字型量測，畫面上的已編輯行直接取實際文字的位置（`placeOnEdit()`）。測試為 `test_replace_marks_cover_the_whole_word`。
- **測試穩定性**：`test_dragged_pages_keep_unsaved_edits_of_both_documents` 偶爾會點到先載入的第 2 頁，已改為指定第 1 頁。
- **驗證**：完整測試 214 項，Linux 與 Windows 建置各執行一次。

## v1.0.8 雙頁閱讀與使用手冊

- **雙頁閱讀**：`tabSpreads`（分頁 ID → `{cover}`）取代原本共用的 `localStorage`，`applyDocState()` 依目前文件還原。分割的子視窗經 `spreads()` 共用主視窗的清單，互換左右時設定跟著文件。不跨重新啟動保存。測試為 `test_two_page_reading_stays_with_its_document`。
- **中止**：`OperationCancelled` 由 `progress` 回呼丟出，停在兩頁之間，結果檔與工作文件都還沒寫入。單檔經 `/api/tool_cancel`（編號記在 `tool_stops`）與伺服器的 `_tracked()`，前端為 `followProgress()` 的 `#btn-loading-stop`。批次由 `report()` 檢查 `cancel_ev`，會移除做到一半的圖片資料夾與空的子資料夾。加浮水印、頁碼、加密等較快的步驟沒有逐頁回報，批次會在該步驟結束後停止。測試為 `test_stopping_a_tool_changes_nothing`、`test_stopping_a_batch_keeps_finished_files_only`、`test_long_work_can_be_stopped`。
- **分割只收主動放入的文件**：`splitPair` 可記住空的一側，`syncTabsFromPayload()` 在其他文件開啟時一律保留分割並離開。左側空位由 `emptyLeftSide()` 建立，明確放入左側走 `openFileInLeftPane()`。`syncSplitSelector()` 不再自動挑選右側文件，空的一側由 `renderSplitChoices()` 列出已開啟的 PDF。測試為 `test_split_only_takes_what_is_put_into_it`。
- **圖片轉成 PDF 的提示**：`session.converted` 記錄來源種類與檔名，`showConvertedNotice()` 只在新開檔時顯示。「改用批次處理」經 `batchCenter.addSource()` 以路徑或拖入的檔案加入清單。批次的輸出格式說明在 `syncPictureNote()`。
- **處理文件**：`syncDrawerTarget()` 在首頁、「工具」頁等看不到文件的畫面，於文件類工具（`DOCUMENT_TOOLS`）面板上方顯示 `#drawer-target`。選擇後經 `switchDocTab()` 顯示該文件並保留面板。「改字」與「組織頁面」列在 `START_TOOLS`，選好文件就開始。測試為 `test_tool_panel_names_its_document_when_none_is_shown`。
- **使用手冊**：新增 2.2 分割檢視、5.2 轉灰階／黑白與圖 5-2 批次結果。截圖腳本的 `_shoot()` 會把暫存路徑顯示成 `D:\範例文件\`，編號畫在框外。列印樣式避免標題落單與步驟跨頁。
- **驗證**：完整測試 206 項通過（Linux）。

## v1.0.7 分割檢視操作對象、左右各自頁次與標題精簡

- **操作對象**：`isRightPaneActive()` 是唯一判斷依據（分割中、焦點在右、且正在閱讀畫面）。檔案選單與其快捷鍵經 `file_menu.js` 的 `resolve()` 與 `rightPaneCommands()` 交給子視窗，搜尋／復原／翻頁鍵由 `forwardKeyToRightPane()` 轉送。子視窗按下的分頁類快捷鍵由 `forwardKeyToHost()` 轉回主視窗。
- **左右各自頁次**：`.split-pane-bar` 與 `syncSplitPagers()`，分割時隱藏上方共用頁次。
- **編輯工具併入頁次列**：`syncPaneTools()` 依欄寬切換 `.pane-tools`（≥560px 同列）與 `.is-roomy`（≥720px 直接顯示顏色）。`#word-format-bar`、`#editor-floating-bar` 只在焦點側顯示，子視窗由 `setActive()` 切換 `.is-pane-active`，`#wf-more` 收納其餘選項。過窄時退回獨立一列。
- **✕ 關閉後保留分割**：`closeSplitPaneDoc()` 只清空該側。左側以 `/api/tabs/close` 的 `keep_slot` 原位清空，右側以 `state.splitRightVacant` 避免自動帶入其他分頁。頂部分頁的 ✕ 與 `Ctrl+W` 維持原行為（回到單頁）。
- **拖入左側**：`openFileInLeftPane()` 以 `keep_active` 開檔後再換到左側，原左側文件留為一般分頁。
- **儲存並關閉**：右側改由子視窗 `save()` 儲存後再關閉。
- **標題**：原生視窗標題改為 `FoldPDF`，移除頁首 `.brand-mini`。
- **測試**：`tests/organize_gestures.js` 自 v1.0.1 起因缺少 `localStorage`／`location` 而失敗，會讓 `test.yml` 停在語法檢查步驟，已補上。新增 `test_split_commands_follow_the_document_in_use`、`test_split_panes_have_own_pages_and_close_without_unsplitting`、`test_close_tab_keep_slot_leaves_active_side_empty` 與標題測試。
- **右側文件的工具面板**：`DOCUMENT_TOOLS` 列出單一文件工具。焦點在右時 `openRightTools()` 改由子視窗顯示自己的 `#right-pane`，位置與主面板重疊（`--tools-w`），切換焦點由 `handOverTools()` 交接，版面不位移。合併、批次、比對與設定固定留在主視窗。新增單一文件工具時要加入這個清單。
- **印章／簽名／圖片**：`Editor.placement()` 與 `mirrorMode()` 讓備妥的內容在兩側都能放置。
- **組織頁面上下並列**：`syncSplitView()` 切換 `.split-organize`，上半為 `#stage-organize`，下半為子視窗的組織頁面。
- **右側留在背景**：`parkSplitPane()` 離開配對時保留子視窗與尺寸，`resume()` 比對 revision 與草稿後直接沿用，不符才重新讀取。配對消失時由 `renderDocTabs()` 釋放，省記憶體模式不保留。`onChildUpdate` 只更新右側自己的分頁資料。
- **分割配對**：`switchDocTab()` 遇到已收起的配對成員會呼叫 `restoreSplitPair()`，只有逐份處理的工作才用 `solo`。分頁順序與分組統一由 `tabGroups()` 提供。
- **全部儲存**：`saveTab()` 會讓右側文件由子視窗儲存，`rememberTabView()` 在完成後恢復原畫面。
- **取代空白檔**：`DocumentSession.is_untouched_blank()` 與前端 `untouchedBlank()` 都成立時，`_place_session()` 在原分頁開檔並保留分頁編號與位置。檔案總管開檔由輪詢的 `blank` 參數回報目前是否為未使用的空白檔。
- **離開工具**：`endToolMode()` 依 `TOOL_MODES` 結束蓋章／簽名／圖片／塗黑。切換左右側的交接不會結束模式。
- **工具面板寬度與精簡**：清單與面板共用 `rightRailWidth`（230–480），只有批次中心使用 `rightDrawerWidth`。長說明加上 `.drawer-help` 就會自動收進「ⓘ」，少用設定放在 `details.drawer-more`。
- **組織頁面分隔線**：`#split-org-divider` 調整 `--organize-top`（20–80），可用滑鼠、方向鍵或點兩下重設。
- **開新分頁的結果**：右側抽取頁面或 OCR 產生的新分頁由 `openResultTab()` 在主視窗開啟。後端 OCR 改以 `X-FoldPDF-Tab` 判斷來源分頁，修正右側 OCR 必定失敗的問題。
- **縮圖與書籤跟著操作側**：子視窗載入後由 `hostPagePanel()` 把自己的 `#left-pane` 移到主視窗（`.hosted`），事件仍由子視窗處理，`syncPagePanel()` 依焦點切換顯示。子視窗的 `$()` 會到移出的面板內找元素，新增面板內的查詢請用 `$()` 或 `pagePanel`，不要用 `document.querySelector`。快捷選單由主視窗的 `showContextMenu()` 顯示。
- **從右側拖曳縮圖到分頁**：`draggedPages()` 會讀取子視窗的拖曳資料，`/api/tabs/copy_pages` 改以 `expected_tab_id` 對應的文件為來源。
- **重新開啟已關閉分頁**：以 `replace_blank: false` 固定新增分頁，不取代空白檔。
- **首頁與工具頁**：首頁只放開檔與檔案清單，工具入口只有右側工具列與「工具」頁，不要再加重複捷徑。兩頁以 CSS 隱藏文件工具列與左側面板，「工具」頁在沒有開啟工具時隱藏右側工具列。
- **大尺寸頁面**：手動縮放範圍 10–220%，「適合」模式下限 2%（`computeEffectiveZoom()` 的 `fit`），`workspace.py` 的閱讀位置範圍同步放寬。
- **開檔補上空側**：右側空著時作用分頁改變，`syncTabsFromPayload()` 會記下 `vacantSplit`，`showOpenedDocument()` 再以 `restoreSplitPair()` 把新文件放到右側。`applyDocState()` 會清除記號，避免 `＋` 等其他操作誤用。
- **分割空側的分頁**：不在分割畫面時，點 `.is-placeholder` 只回到分割；已在分割畫面才開啟選檔。
- **轉灰階／黑白**：`foldpdf/mono_ops.py`。灰階由 `_GrayRewriter` 改寫內容串流、圖片、漸層、特別色、註解與表單顏色，轉換後逐頁檢查，仍有顏色或明暗差異過大的頁面才以 300 DPI 重畫。黑白一律以 600 DPI 繪製，`_cut_map()` 依色塊內文字的深淺決定底色，避免文字消失，並以 `_text_only()` 在圖片下方保留可搜尋的文字。低於 `COARSE_DPI`（190）的圖片另以 300 DPI、16 階平滑邊緣疊在上層（`_page_to_black_white()`），其餘文字仍為 600 DPI 1 位元。
- **拖曳資料夾**：`collectDroppedFiles()` 必須在 drop 事件內同步取得 entry，再逐層讀取。批次大量檔案以每 24 MB 分段上傳。
- **批次預覽**：`mono` 由 `/api/batch/preview?mono=…` 實際轉換該頁，不用 CSS 濾鏡模擬。縮放以 `offsetWidth` 計算，避免捲軸反覆出現與消失造成晃動。
- **批次子資料夾**：佇列項目的 `subfolder` 是相對於所選資料夾的路徑，經 `_clean_subfolder()` 清理後用於輸出位置。`output_name` 是相對輸出根目錄的路徑，也是 ZIP 內的名稱。
- **批次存到資料夾**：`/api/batch/save_folder` 由 `save_results()` 把結果 ZIP 解到所選位置下的新資料夾，同名時加編號，不覆寫既有檔案。只有桌面版（有原生對話框）顯示。使用者曾回報 ZIP 解壓後子資料夾仍像壓縮檔，之後重新解壓確認正常。
- **右側空白檔取代**：`openFileInSplitPane()` 會先等右側回報 `splitChildState`（最多 2 秒），否則剛切換文件就拖入檔案會多開一個分頁。
- **轉換進度**：`convert_pdf_to_mono(progress=…)` 回報完成比例。灰階分改寫與檢查兩輪，各佔一半。單檔以 `progress_id` 輪詢 `/api/tool_progress`，批次寫入作業的 `current_page`／`percent`。
- **批次圖片與勾選**：批次項目新增 `kind`，圖片與 `mono` 以外的步驟搭配時先轉成 PDF。前端以 `bState.skipped` 記錄未勾選項目，經 `item_ids` 送出。壓縮會略過 1 位元圖片。
- **首頁空白分割**：`openBlankSplit()` 先呼叫 `/api/tabs/empty_slot` 取得空的左側，再以 `blank` 開啟分割，不帶入既有分頁。已有配對時改為回到該配對。
- **恢復各半**：`#btn-split-even`、`#btn-split-even-menu`、`#btn-org-even` 與點兩下分隔線，比例為 50 時隱藏或停用。
- **縮放**：`setZoom()` 是唯一入口（`in`／`out`／百分比／`fit-*`），`#zoom-control` 由 `syncZoomControl()` 依焦點側同步，非固定比例以 `data-exact` 選項插入選單。右側經 `exec("zoom")` 交給子視窗。曾試過左右各一條拉條，因會擠壓同列的編輯工具，依使用者意見改回上方單一拉條。
- **未儲存圓點**：`syncEditControls()` 以 `data-tab-id` 找目前文件的 `.dirty-dot`（分割的半邊沒有 `.active`），顏色與 `#status-save.unsaved` 一致。
- **手冊截圖**：`capture_manual_screenshots.py` 改設 `XDG_CACHE_HOME`，在 Linux 上也不會混入既有的最近開啟紀錄。
- **驗證**：完整測試 189 項通過（Linux、Chrome）。
- **待處理**：「組織頁面」中兩份文件的頁面不能互相拖曳（v1.0.9 已完成）。`test_dual_pane_split_live_editing` 的偶發失敗已確認是測試點到先載入的第 2 頁，已改為指定第 1 頁。Windows 實機尚未驗收。

## v1.0.6 分割檢視按 `＋` 開新分頁與膠囊定位修正

- **按 `＋`／外部開新分頁保留分割配對**：`syncTabsFromPayload()` 在非 `splitMutatingLeft`（互換或拖放左側）且左側有開啟文件時，先呼叫 `closeSplitView({ preservePair: true, stayInReader: true, skipRender: true })` 保留 `[ 左檔名 | 右檔名 ]` 配對膠囊，再讓新分頁獨立於全畫面開啟。
- **分割膠囊固定錨定不漂移**：`renderDocTabs()` 改於 `state.tabs` 首次遇到 `pair.left` 或 `pair.right` 時就地繪製 `.doc-tab-split-group`，徹底解決連續按 `＋` 或左右互換導致膠囊往後跑的問題。
- **驗證**：`git diff --check`、`node --check`、104 項後端單元測試，以及擴充後的 Playwright `test_dual_pane_split_live_editing`（驗證連續點兩次 `＋` 後原檔不覆蓋、膠囊索引 0 偏移、點膠囊秒回含未存草稿之雙頁）全數通過。

## v1.0.5 仿 Chrome 分割檢視（Split View）全面重構

- **頂部成對分割分頁膠囊（`.doc-tab-split-group`）**：`renderDocTabs()` 將分割中的兩份分頁合體為 `[ 左檔名 ✕ | 右檔名 ✕ ]` 膠囊，點選第三分頁時以 `state.splitPair` 保留配對膠囊於分頁列，一點即切回原雙頁分割；分頁右鍵選單亦提供互換與解除分割。
- **左右完全對稱等高視窗 ＋ 焦點跟隨共用主工具列**：移除 `#split-pane-header`，左右 `#reader-main-col` 與 `#split-pane-host` 以對稱 10px 圓角卡片等高齊平，作用側套用 `.is-split-focused` 青綠色焦點外框；`setSplitFocus()`、`syncSharedActionBar()`、`forwardIfRightFocused()` 與子視窗 `onChildFocus`／`exec()` 讓單一 `.actionbar` 依點擊自動控制左或右側 PDF（含開檔、存檔、列印、復原、重做、搜尋、翻頁、縮放、旋轉與插頁）。
- **分割彈出選單（`#split-view-menu`）**：將右側選檔、右側開檔、左右互換、同步捲動與解除分割整合於 `#btn-split-view` 彈出選單；同時修正空白分割模式時 `body.no-document` 不再隱藏上方主工具列。
- **驗證**：`git diff --check`、`node --check`、104 項後端單元／穩定性／API 測試，以及強化版 Chrome Playwright `test_dual_pane_split_live_editing`（含等高像素檢查與視覺截圖驗證）全數通過。

## v1.0.4 並排右側單列工具列、右側開檔直接匯入與頂部分頁拖入修復

- **右側工具列與檔案選單整併單一 36px 列**：隱藏子視窗 `.actionbar`，將儲存、復原、重做、搜尋、頁碼導覽與縮放控制整合至 `#split-pane-header`，由 `notifySplitParentState()` / `syncSplitHeaderControls()` 與 `window.__foldpdfSplitChild.exec()` 雙向同步；於 1366／1440／1920 寬度實測均維持 36px 單列無溢位。
- **右側開檔直接匯入並排不切換左側**：修正 `foldpdf/server.py` 的 `/api/dialogs/pick_open_pdf` 與 `/api/doc/open` 在 `keep_active=True` 時改回傳 `split_tab_id` 並保留 `active_tab_id = self.app_state.active_tab_id`，並修正 `openFileInSplitPane()` 呼叫 `fileToBase64`。
- **Windows WebView2／Chromium 頂部分頁拖曳修復**：`bindDocTab` 補寫 `text/plain`（`foldpdf-tab:<id>`）並以 `requestAnimationFrame` 延後開啟放置遮罩；多容器（`#split-pane-host`、`#split-empty-state`、`#split-left-empty`、`#reader-main-col`）與 `document.body` 補齊分頁拖放接手且避免 `dragleave` 誤清。
- **驗證**：`git diff --check`、`py_compile`、`node --check`、104 項後端單元／穩定性／API 測試、原生對話框 `keep_active=True` 驗證，以及 4 項 Chrome Playwright E2E 測試（含強化版 `test_dual_pane_split_live_editing`）全數通過。

## v1.0.3 並排編輯共用左側工具列、首頁空白雙頁入口與分頁拖入

- **右側並排窗移除重複頂部／編輯列 ＋ 共用左側工具列**：修正 `foldpdf/web/styles.css` 以 `header.tabstrip` 與 `#edit-rail` 隱藏右側並排窗重複 chrome，僅保留 34px 精簡 `.actionbar`；`foldpdf/web/editor_tools.js` 新增 `onModeChanged` 廣播與 `getMode()`，`app.js` 透過 `window.__foldpdfSplitChild.setMode()` 讓主畫面左側工具列同步驅動左右兩份 PDF。
- **首頁「雙文件並排編輯…」空白雙頁入口**：`foldpdf/web/index.html` 首頁「本機操作」新增 `#btn-home-split`，`#stage-reader` 加入 `#split-left-empty` 並解除 `#btn-split-view` 停用限制，未開檔時即可進入左右雙空白拖放畫布（且支援一次拖進兩份 PDF 自動分放左右兩側）。
- **頂部分頁與本機檔案直接拖曳進左右並排視窗**：新增 `#split-drop-left` 與 `#split-drop-right` 拖放遮罩（覆蓋 iframe 避免吞掉事件），拖曳頂部分頁或本機 PDF 即可直接載入左側或右側視窗。
- **驗證**：`git diff --check`、`node --check`、104 項後端 Python 測試與 4 項 Chrome Playwright E2E 測試（含更新後的 `test_dual_pane_split_live_editing`）全數通過。

## v1.0.2 兩份不同 PDF 左右並排同時編輯與組織頁面眼睛圖示

- **兩份不同 PDF 左右並排同時編輯（Dual-Pane Split Editor）**：
  - 後端 `foldpdf/server.py` 新增 `_resolve_tab_and_session()` 支援 `X-FoldPDF-Tab` 標頭與 `?tab=` 查詢參數，讓全部文件讀取、頁面渲染、文字區塊、批註套用、復原與存檔皆可針對指定分頁獨立執行；`open_in_new_tab`／`open_bytes_in_new_tab` 支援 `activate=False`（`keep_active`）讓右側開檔不切換左側分頁。
  - 前端 `foldpdf/web/index.html`、`styles.css`、`app.js`、`editor_tools.js`、`workspace.js` 新增 `#btn-split-view`、分頁右鍵「在右側並排編輯」、可拖曳寬度分隔線、`/?split=1` 精簡單行工具列嵌入式編輯窗、左右互換、同步捲動，以及透過 `exportTabDraft`/`importTabDraft` 在互換、關閉並排或關閉程式時無損移交未儲存草稿。
- **組織頁面眼睛圖示 ＋ 80% 以下緊湊排版 ＋ 雙擊縮圖檢視**：將 `.org-view-btn` 改為固定尺寸眼睛 SVG 圖示按鈕、縮至 `≤ 80%` 自動套用 `.organize-grid.is-compact` 緊湊排版，並支援雙擊 `.org-thumb` 直接跳回閱讀模式該頁。
- **驗證**：`git diff --check`、`py_compile`、`node --check`、104 項後端單元／穩定性／API 測試與 Chrome Playwright 瀏覽器 E2E 測試（含 `test_dual_pane_split_live_editing` 與 60% 緊湊眼睛圖示／雙擊檢視測試）全數通過。

## v1.0.1 雙頁閱讀、組織縮圖比例與實機回饋修正

- **深色／漸層背景改字取色修正**：`foldpdf/web/editor_tools.js` 升級 `sampleLineColors()`，當文字區塊為漸層或壓縮底圖（無單一精準 RGB 達 45%）時，改對外緣像素排除字色後取中位數 RGB 作為 `bg_color`，並於 `blockStyle()` 防止淺色字回退為 `#ffffff`（實測 `FoldPDF-使用手冊.pdf` 綠底封面準確取樣 `#053c41`／`#055357`）。
- **閱讀模式雙頁並排＋封面單頁**：`foldpdf/web/index.html`、`styles.css`、`app.js` 新增 `#btn-two-page` 與 `#btn-cover-page`，採用 CSS Grid 維持 `#reader-pages-stack` 子節點順序不變，自動計算雙頁適配寬度、跨頁翻頁步進並持久化至 `localStorage`。
- **組織頁面縮圖顯示比例控制**：`#stage-organize .organize-header` 新增 `60%–200%` 縮放拉條、`−`/`＋`、點百分比重設 `100%` 與 `Ctrl + 滾輪` 縮放，依縮放級距自動升級頁面渲染解析度（0.45 → 0.72 → 1.0）。
- **並排比對翻頁捲動修復**：修復 `scrollToComparePage()` 呼叫未定義 `prefersReducedMotion()` 導致點擊 `◀ 上一頁`／`下一頁 ▶` 時僅更新標題頁碼卻拋錯不捲動的根因；改以 `getBoundingClientRect()` 即時定位同步捲動兩欄，並支援上方換頁鈕、頁碼輸入框與鍵盤翻頁。
- **驗證**：`git diff --check`、`node --check`、104 項 Python 後端／API 測試與 Playwright 瀏覽器 E2E 測試（含新增的 `test_dark_banner_text_edit_two_page_org_zoom_and_compare_jump` 及實測 `FoldPDF-使用手冊.pdf` 封面取色）全數通過。

## v1.0.0 正式版：完整離線／線上／書籤 PDF 手冊與全面主題式確認框

- **單一來源完整使用手冊系統**：新增 `scripts/capture_manual_screenshots.py`（以虛構商業報價單 PDF 自動截取 7 張最新實機畫面並依 DOM 座標疊加紅框編號）、`docs/manual.src.html`（6 大辦公情境章節、左側固定目錄＋即時關鍵字搜尋、提示／資安／保證卡片、快捷鍵總表與 FAQ）及 `scripts/build_manual.py`，一次同步產出 `foldpdf/web/manual.html`（軟體內建離線版）、`docs/index.html`（GitHub Pages 線上版）與 14 頁含 7 組章節書籤的 `docs/FoldPDF-使用手冊.pdf`。
- **軟體內雙入口與打包整合**：`F1` 說明視窗新增「開啟完整使用手冊」（大尺寸內建 `#manual-dialog` 檢視窗）與「用 FoldPDF 開啟手冊 PDF」（`POST /api/help/open_manual_pdf` 直接在閱讀器新分頁開啟並保留書籤）；`scripts/build_windows.py` 隨安裝版與免安裝版附帶 `FoldPDF-使用手冊.pdf`，`.github/workflows/build-windows.yml` 一併上傳並 SHA-256 驗證三份發行檔案。
- **全面消除 `127.0.0.1:xxxx 說` 原生彈窗**：新增 `#app-confirm-dialog`、`window.foldpdfConfirm` 與 `window.foldpdfPrompt`，取代 `editor_tools.js`、`reader.js`、`workspace.js` 與 `app.js` 全站 9 處原生 `confirm`/`prompt`（刪除常用章、手寫簽名改名／刪除、永久塗黑、全部取代、歷史時間軸、清除紀錄與復原草稿）。
- **驗證**：Linux 合成文件驗證涵蓋 `git diff --check`、`py_compile`、`node --check`、JS 測試、74 項後端單元／API／更新測試與 7 項 Chrome Playwright E2E 測試（含主題式確認框與離線手冊檢視／PDF 書籤分頁）全數通過。

## v0.9.25 異常暫存自動清理、文件個資清除、批次解密與範本、F1 速查表

- **啟動時自動清理異常殘留 `%TEMP%` 與進階空間監控**：新增 `foldpdf/temp_cleanup.py`，透過 `make_owned_temp_dir()` 將建立者 PID 編碼進 `foldpdf_session_`、`foldpdf_queue_`、`foldpdf_exports_`、`foldpdf_batch_` 目錄前綴（不在工作目錄內留下額外隱藏檔）；啟動時在背景執行緒自動清理已結束程序殘留與逾期未標記暫存目錄，`檔案 → 進階…` 新增 `#adv-stat-temp` 第 4 張卡片並於 `release_memory()` 一併清理。
- **PDF 文件屬性編輯器與一鍵清除個資（Ctrl+D）**：`foldpdf/pdf_engine.py` 新增 `read_pdf_metadata()` 與 `update_pdf_metadata()`，`foldpdf/server.py` 新增 `GET/POST /api/doc/metadata`；`#doc-info`（`foldpdf/web/file_menu.js`、`index.html`、`styles.css`）支援檢視編輯 6 項 DocInfo 欄位、偵測顯示隱藏 XMP 標籤，以及一鍵清除所有 DocInfo 與 `/Metadata` XMP（寫入新版本可復原、不覆蓋原檔）。
- **批次處理新增「1 解除密碼」與「批次常用範本」**：`foldpdf/batch_ops.py` 於 `PIPELINE_ORDER` 最前方加入 `unlock` 並開放已完成解密任務的 `成品` 預覽；`foldpdf/workspace.py` 新增 `batch_presets()`（最多 20 組、支援儲存圖片浮水印、嚴格移除 `password`/`user_password`/`owner_password` 絕不寫入磁碟）；`foldpdf/web/batch_center.js`、`batch_preview.js`、`index.html` 完成 7 步驟手風琴與範本儲存／套用／刪除介面。
- **`F1` 快捷鍵速查表**：於 `#about-dialog` 加入預設展開的三欄式 `<kbd>` 快捷鍵速查表（`#about-shortcuts-details`）。
- **驗證**：Linux 合成文件驗證涵蓋 `git diff --check`、`py_compile`、`node --check`、JS 測試、74 項後端單元／API／更新測試與 6 項 Chrome Playwright E2E 測試全數通過。

## v0.9.24 批次手風琴清單改版與穩定度／記憶體強化

- **批次手風琴勾選清單**：移除重複的 `#batch-op-select` 下拉選單，於 `foldpdf/web/index.html`、`styles.css`、`batch_center.js`、`batch_preview.js` 重構為 6 張依序排列的可收合勾選卡片（`#batch-pipeline-list`）；預設清爽不預先勾選、勾選新項目時自動將其他已勾選項目收合為一行即時摘要（未填必填欄位顯示橘黃提示），並提供每張卡片內的「清空並取消此項」與頂端「全部取消」（保留檔案清單）。
- **部分損壞／截斷 PDF 自動修復顯示**：`foldpdf/pdf_engine.py` 新增 `ensure_pdfium_readable()`，`foldpdf/session.py` 於 `_register_source_pdf` 複製工作副本後探測 PDFium 可讀性，若失敗則以 `pikepdf` 產生修復副本取代工作副本（原始檔零異動，並同步避免已解密修復副本重複套用密碼）；`render_page_png`、`render_batch_preview` 與 `foldpdf/compare_ops.py` 同步加入暫時修復回退。
- **友善繁中開檔錯誤訊息**：`foldpdf/pdf_engine.py` 新增 `_friendly_pdf_open_error()`，將非 PDF、空檔與底層解析錯誤轉為清晰繁體中文並隱藏內部暫存路徑（`foldpdf_session_xxx`、`src_xxx.pdf`）與英文技術訊息。
- **大量合併與大檔渲染記憶體減壓**：`merge_files()` 移除長期保留所有來源 `pikepdf.Pdf` 的 `temp_pdfs` 清單，改為逐檔即時關閉來源與清理中繼檔／緩衝並主動 `gc.collect()`；`render_page_png()`、`render_batch_preview()`、`_rasterize_pdf_to_compressed()` 與 `pdf_to_images()` 改以串流檔案控制代碼開啟 PDF 並顯式關閉 `bitmap`，避免多執行緒並發渲染整份複製大檔至 Python 記憶體。
- **驗證**：Linux 合成文件驗證涵蓋 `git diff --check`、`py_compile`、`node --check`、JS 測試、70 項後端單元／API／更新測試（含新增的截斷 18% PDF 全頁渲染、非 PDF／空檔錯誤訊息及 31 份大圖合併測試）與 Playwright 批次手風琴／預覽／比對 E2E 測試全數通過。

## v0.9.23 批次多步驟串接、單項取消與圖片浮水印短邊一致性

- **圖片浮水印短邊比例基準**：`foldpdf/pdf_engine.py`（`_build_watermark_overlay`）與 `foldpdf/web/app.js`（`appendWatermarkLayer`，單檔與批次共用）將圖片浮水印目標寬度改以頁面短邊 `min(width, height) * image_scale` 計算，修正橫向簡報與直向 A4 在相同百分比下尺寸不一致的問題。
- **批次浮水印預設 `0°`**：`foldpdf/web/index.html`、`batch_center.js` 與 `foldpdf/batch_ops.py` 將批次浮水印預設旋轉角度改為 `0°`，保留輸入 `0` 不被 fallback 覆蓋。
- **多步驟複選串接與疊加預覽**：`foldpdf/batch_ops.py` 新增 `PIPELINE_ORDER`、`normalize_batch_steps`、`process_batch_pipeline_file` 與 `job["has_pdf_result"]`（自動依 `resize → watermark → header_footer → compress → protect / to_images` 排序並拒絕 `protect` 與 `to_images` 同時勾選）；`foldpdf/server.py` `/api/batch/start` 傳遞 `steps`；前端 `batch_center.js`、`batch_preview.js`、`index.html` 與 `styles.css` 新增 `#batch-pipeline-checks` 6 項複選按鈕、執行順序摘要、多步驟疊加即時預覽與完成後的「成品」檢視。
- **單項取消並清空設定**：新增 `#btn-batch-reset-current`（`resetOperation(op)`），可清除單一項目的輸入值、取消勾選並移出預覽圖層，保留批次檔案清單與其他已勾選項目；於未勾選項目面板直接輸入或點預設會自動重新勾選該項目。
- **驗證**：Linux 合成文件驗證涵蓋 `git diff --check`、`py_compile`、`node --check`、JS 測試、全部非瀏覽器單元／API 測試（含直橫向短邊圖片浮水印像素比對與 4 步驟串接＋互斥驗證）以及 Playwright 瀏覽器 E2E 測試（含 `test_batch_pipeline_short_edge_preview_and_per_item_cancel`）。

## v0.9.22 批次預覽、密碼輸入與分頁管理

- 開啟本機文件時，`open_in_new_tab` 比對實際路徑。已解鎖文件還會比對開啟時的檔案時間、大小與識別碼。只啟用仍開啟的分頁，未新增密碼快取。`origin_stamp` 不授權覆寫檔案。檔案總管、最近開啟、原生選檔和取得路徑的拖放共用此流程。僅收到檔案內容時無法判別路徑，不依檔名合併。
- 分頁列先縮短檔名，擠不下才顯示箭頭。搜尋入口在「＋」旁，支援 Ctrl+Shift+A。已以合成文件測試切回已解鎖分頁、保留變更、同名異路徑、檔案替換、關閉後重開、分頁捲動及鍵盤搜尋。Windows 實機請再驗收檔案總管連續雙擊與觸控板橫向捲動。

- `batch_preview.js` 管理選取、翻頁縮放、即時預覽和已輸出成品。單檔及批次共用 `appendWatermarkLayer`。批次佇列不佔用閱讀器分頁。`/api/batch/preview` 透過佇列 ID 取得單頁，不接受任意路徑。輸出為 ZIP 時只暫時解開所選成品。
- `password_input.py` 依 Windows 桌面視窗焦點控制輸入法，`/api/password-focus` 只傳布林值。無法切換時保留原本輸入方式。未變更加密方式或密碼內容。
- Linux 合成文件測試涵蓋批次切檔、縮圖、翻頁、拖曳位置和輸出取樣、頁碼、ZIP 與指定資料夾、受保護檔案和輸入法模擬。檢視 960 × 620、1320 × 860 及 1920 × 1080 排版。尚待 Windows 實機確認。

## v0.9.21 多檔批次處理中心與浮水印清空／疊加修正

- **多檔批次處理中心**：新增 `foldpdf/batch_ops.py`（支援 `watermark`、`header_footer`、`compress`、`protect`、`resize`、`to_images` 6 種作業、自然檔名排序掃描資料夾與遞迴選項、背景執行緒逐檔回報進度、單檔錯誤隔離、防碰撞輸出命名保護原檔、指定輸出資料夾或 ZIP 打包）；`foldpdf/server.py` 與 `win_dialogs.py`／`main.py` 新增 `/api/batch/*` 與原生多選 PDF／資料夾／輸出目錄視窗；前端新增 `foldpdf/web/batch_center.js`、`#stage-batch` 與 `#drawer-batch`，掛載至首頁、所有工具、右側工具列及檔案選單，並支援視窗拖放 PDF 直接進入佇列。
- **浮水印預設留空**　單檔和批次工具移除範例預填。切換文件、收合或離開單檔面板時，`resetWatermarkForm()` 只清除表單、未套用的預覽與上次操作的關聯。重開批次中心或重新選擇批次浮水印也清除舊文字及圖片。保留同次操作內的圖文切換。已在 Chromium 重現原本的預填問題，並確認修正後重新開啟、跨分頁及取消新草稿不會改動先前已套用的圖文。Windows 安裝版仍待實測。
- **圖文浮水印**　`#wm-combine` 控制是否同時套用兩種浮水印，`wm-type` 選擇目前編輯的圖層。單檔各自保存位置、角度與透明度，共用頁碼與平鋪。預覽與輸出都先畫圖片再畫文字，一次寫入與復原。批次 `wm_type=both` 可分別指定位置。批次清單忽略上傳完成後才抵達的舊讀取結果。
- **加密檔開啟**　`main.py` 和 `/api/ipc/enqueue` 共用 `open_external_file`。需要密碼時先保留路徑，由前端透過 `/api/ipc/next-unlock` 逐一取出，沿用原本的密碼視窗與 `/api/doc/open`。佇列只存路徑，不存密碼。
- **驗證**　[PR #27](https://github.com/coloplay1/PDFEditor/pull/27) 延續 v0.9.21。合成文件測試涵蓋雙層預覽、讀回輸出、修改後無重複、取消、批次 ZIP、程式啟動和執行中開檔、錯密碼重試及取消保留分頁。Linux 另以 `--serve-only` 測過 `--open` 和直接傳入路徑。本機完整 OCR 測試因執行環境擋下可能的遙測而未驗完。發布前核對 PR 最新檢查，在 Windows 實機測試首次與已啟動時的雙擊、右鍵開啟及圖文浮水印存檔重開。

## v0.9.20 浮水印即時定位、中英混排選取對齊、文字框拖曳原地編輯與紀錄整併

已由 [PR #26](https://github.com/coloplay1/PDFEditor/pull/26) 合併並正式發布（[v0.9.20 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.20)、[Windows 建置 #50727195771](https://github.com/coloplay1/PDFEditor/actions/runs/50727195771)）。

- **即時互動浮水印工作室**：`foldpdf/pdf_engine.py` 於 `_build_watermark_overlay` 與 `apply_watermark` 新增 `pos_x`、`pos_y` 定位參數並垂直置中文字；`foldpdf/server.py` 的 `/api/tools/watermark` 支援 `replace_previous` 原子還原前一次「套用浮水印」再寫入（改以 `session.export_assembled_pdf` 輸出快照）；前端 `index.html`、`styles.css`、`app.js` 改為不透明度／字級／圖片比例／角度／位置即時滑桿、九宮格定位、頁面點擊與拖曳移動即時預覽層，重新微調拉桿時自動復原前一次浮水印回到即時預覽，並補齊「取消」與「還原浮水印」鈕。
- **中英混排／襯線字型閱讀選取層逐段對齊**：`foldpdf/editor_ops.py` 的 `_visual_lines(..., reader=True)` 新增 `_build_reader_segments()` 依空白、語系切換（ASCII／CJK／其他）與較大間距切出精準 PDF 水平邊界 `segs`（尾隨空白併入前段避免交界重疊）；`foldpdf/web/reader.js` 與 `styles.css` 以 `<span class="reader-line">` 內嵌逐段 `<i class="rseg">` 精準縮放並縮緊行高與基線，消除混排切半字。
- **文字框先拖曳拉框再原地編輯**：`foldpdf/web/editor_tools.js` 與 `styles.css` 將 `textbox` 改為 `isDrawMode` 橡皮筋拖曳（單擊亦可建立預設框），工具啟用後先顯示浮動提示列、隱藏 `#word-format-bar`；放開建立後立即於框內掛載 `.inline-textbox-input` 並顯示 `#word-format-bar` 即時套用字型／字級／B/I/U／對齊／顏色（含字型懸停即時預覽不破壞輸入框）；點框外空白或 `Ctrl+Enter` 提交、`Esc` 移除空框、雙擊既有框直接原地編輯。
- **發布紀錄目錄整理**：所有歷代 `RELEASE-*.md` 統一移至 `releases/`，同步更新 `README.md`、`ROADMAP.md`、`AI_HANDOFF.md`、`AGENTS.md` 與 `.github/workflows/build-windows.yml`。
- **回歸測試**：在僅本機回環的 Linux 環境通過 `git diff --check`、`py_compile`、`node --check`、JS 單元測試、40 項 Python 單元／API 測試，以及 Playwright 新增之 `test_live_watermark_sliders_position_replace_and_undo`（含 90%→15% RGB 採樣與連續替換驗證）與 `test_drag_draw_inline_textbox_and_mixed_selection_alignment`。

## v0.9.19 星號釘選、重複開檔切分頁、四邊停靠編輯列、右鍵複製與選取對齊

已由 [PR #25](https://github.com/coloplay1/PDFEditor/pull/25) 合併並正式發布（[v0.9.19 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.19)、[Windows 建置 #50719726092](https://github.com/coloplay1/PDFEditor/actions/runs/50719726092)）。

- **開啟中文件星號切換與重複開檔切分頁**：`foldpdf/workspace.py` 新增 `is_pinned()` 與 `update_recent("pin_path", ...)`，`foldpdf/server.py` 擴充 `/api/workspace/recent` 並於 `open_in_new_tab` 比對 `origin_path`（大小寫不敏感）直接喚回既有分頁並回傳 `already_open: true`；前端 `index.html`、`styles.css`、`workspace.js` 與 `app.js` 於動作列新增 `#btn-doc-star`（即時同步首頁「已加星號」），並在重複開檔時切換至原分頁保留頁碼與編輯狀態。
- **編輯工具列回歸預設左側直排＋四邊磁吸長按停靠**：`foldpdf/workspace.py` 擴充 `editRailPosition` 支援 `left`／`right`／`top`／`bottom`（預設 `left`）；前端 `index.html`、`styles.css`、`workspace.js` 恢復 `#edit-rail` 預設左側位置並新增 `#edit-rail-grip` 握把、240ms 長按或握把拖曳與 `#edit-dock-overlay` 四邊磁吸停靠預覽區（僅於實際啟動拖曳時呼叫 `setPointerCapture`，不影響一般按鈕點擊）。
- **修正 Windows 資料夾開檔視窗縮小**：`foldpdf/main.py` 的 `_bring_win32_window_to_front` 移除 Windows 平台無條件呼叫 `win.restore()` 的行為，改為僅在 `IsIconic(hwnd)` 時還原、隱藏時 `SW_SHOW`，保留最大化視窗狀態。
- **瀏覽 PDF 右鍵複製文字、選取陰影對齊、浮動工具框與底部狀態列精簡**：
  - `foldpdf/web/app.js` 於 `openPageContextMenu` 頂端新增「複製選取文字」（同步擷取選取字串避免右鍵失焦清空）與「複製第 N 頁全部文字」。
  - `foldpdf/editor_ops.py` 的 `reader_text()` 回傳 `page_width`／`page_height`，`foldpdf/web/reader.js` 與 `styles.css` 改以 PDF 實際 `font_size` 與 `baseline`（0.82 ascent 基準＋`left top` 縮放原點＋`Noto Sans TC`／`Microsoft JhengHei` 字型量測）取代寬鬆 `nh` 高度，消除選取陰影過高與偏移。
  - `foldpdf/web/workspace.js` 與 `styles.css` 於「所有工具」長按排序時建立跟隨游標的浮動卡片 `.hub-drag-ghost`。
  - `foldpdf/web/editor_tools.js` 清空 `#status-tip` 預設「選擇左側工具開始編輯」提示詞。

## v0.9.18 全視窗拖放開檔、上方精簡編輯列、條列式首頁、預設程式與裁切還原

已由 [PR #24](https://github.com/coloplay1/PDFEditor/pull/24) 合併並正式發布（[v0.9.18 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.18)、[Windows 建置 #50712599662](https://github.com/coloplay1/PDFEditor/actions/runs/50712599662)）。

- **全視窗檔案拖放開檔**：`foldpdf/main.py` 的 `_bind_desktop_drop` 改綁定至 `win.dom.body`（同步寫入 `document.body.dataset.nativeDrop` 與 `#center-stage`），`foldpdf/web/app.js` 將全域 `dragover`／`dragleave`／`drop` 攔截提升至 `document.body`（`#merge-dropzone` 保留獨立 `stopPropagation`），把 PDF 拖曳至左側書籤欄、縮圖欄或工具列皆由 FoldPDF 直接開啟，不再觸發 Chrome。
- **上方橫向精簡編輯工具列（可切換左側直排）**：`foldpdf/workspace.py` 於 `_preferences` 新增並持久化 `editRailPosition`（`"top"`｜`"left"`）；`foldpdf/web/index.html`、`styles.css` 與 `workspace.js` 將 `#edit-rail` 預設改為 `.edit-rail-top` 橫向膠囊列置於 `.actionbar` 下方（僅閱讀器顯示），並於 `#drawer-settings` 提供 `#select-edit-rail-pos` 即時切換回左側直排。
- **Acrobat Pro DC × Fluent 雙欄條列式首頁**：`foldpdf/workspace.py` 記錄 `opened_at` 並新增 `recent_entries()` 補齊 `size_bytes` 與 `opened_at`，`foldpdf/server.py` 的 `/api/workspace/recent` 直接回傳完整欄位；前端 `index.html`、`styles.css`、`workspace.js` 與 `app.js` 重構 `#stage-home` 為左導覽（最近開啟／已加星號／本機操作）＋右上精簡常用工具列＋下方完整最近開啟檔案清單（含即時搜尋 `#home-recent-search`、開啟時間、檔案大小與星號釘選）。
- **Windows 安裝精靈預設程式選項與設定捷徑**：`scripts/build_windows.py` 新增預設未勾選之 `[Tasks]` `defaultpdf` 與 `[Run]` `ms-settings:defaultapps?registeredAppUser/Machine=FoldPDF`（`shellexec nowait skipifsilent`），嚴守不直寫 `UserChoice` 規範；`foldpdf/shell_integration.py` 新增 `open_default_apps_settings()`，`foldpdf/server.py` 新增 `POST /api/shell/default_apps`，並於設定面板加入 `#btn-open-default-apps`。
- **裁切與統一頁面尺寸面板內建還原按鈕與方向說明**：`foldpdf/web/index.html` 與 `app.js` 在 `#drawer-crop-resize` 新增 `#btn-cr-undo`（隨 `state.doc.can_undo` 即時同步啟用，點擊立即復原並清除 `#cr-result-box`），並於 `#cr-orientation` 下方補充「紙張畫布調整與上方工具列旋轉 90° 的差異」說明。
- **回歸測試**：在僅本機回環的 Linux 環境驗證 `git diff --check`、`py_compile`、`node --check`、`node tests/*.js`、88 項非瀏覽器單元／API／安裝腳本測試（含 `tests/test_windows_installer.py` 的 `defaultpdf` 驗證），以及 `test_window_wide_drop_on_bookmarks_and_top_edit_bar`、`test_bookmark_editor_and_crop_resize_drawer`（含 `#btn-cr-undo`）、`test_drop_recent_and_close_layout` 與 7 項工作區／首頁／工具頁瀏覽器測試全數通過。

## v0.9.17 系統列印橫向自適應與「所有工具」長按拖曳排序

已由 [PR #23](https://github.com/coloplay1/PDFEditor/pull/23) 合併並正式發布（[v0.9.17 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.17)、[Windows 建置 #50706527204](https://github.com/coloplay1/PDFEditor/actions/runs/50706527204)）。

- **系統列印直向／橫向即時切換**：`foldpdf/printing.py` 新增 `paper="auto"` 模式（省略 `@page size`、改用 `@page {margin:0;}` 與 `.sheet {width:100vw; height:99.8vh;}` 搭配 `object-fit: contain`），`foldpdf/web/file_menu.js` 的 `printDirect()` 改傳 `paper: "auto"`，使 Windows／Edge 系統列印視窗切換直向／橫向與紙張尺寸立即反映於預覽且不產生多餘空白頁（進階列印選項的 `a4`／`letter`／`actual` 仍完整保留）。
- **「所有工具」頁面長按拖曳排序與本機持久化**：`foldpdf/workspace.py` 於 `_preferences` 擴充驗證並持久化 `hubOrder` 至 `%LOCALAPPDATA%\FoldPDF\workspace.json`；`foldpdf/web/index.html`、`styles.css` 與 `workspace.js` 為 `#tools-hub-grid` 全部 16 張卡片實作 2D 長按（220ms）拖曳排序、放置框線提示、放開防誤點與「還原預設順序」按鈕（`#btn-reset-tools-hub`）。
- **回歸測試**：擴充 `test_file_menu_and_print_preview` 以真實 Chromium 列印驗證 `paper="auto"` 在橫向與直向皆輸出精準頁數與對應方向，並新增 `test_tools_hub_long_press_reorder_and_persistence` 驗證長按拖曳、重整後持久化與還原預設順序。

## v0.9.16 並排比對修正、極簡書籤面板與一步直達系統列印

已由 [PR #22](https://github.com/coloplay1/PDFEditor/pull/22) 合併並正式發布（[v0.9.16 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.16)、[Windows 建置 #50704145317](https://github.com/coloplay1/PDFEditor/actions/runs/50704145317)）。

- **修正並排比對差異標示框偏移與頁尾裁切**：`.compare-scroll` 為直向 Flexbox，先前 `.compare-canvas-wrap` 未設 `flex: 0 0 auto` 導致較高的 A4 頁面容器被壓縮而圖片保持原比例被裁切，使 `.compare-overlay` 高度小於實際影像、標示框由上往下越來越往上偏移。改於 `foldpdf/web/styles.css` 與 `app.js` 設定 `flex: 0 0 auto`、`aspect-ratio`（圖片載入後同步 `naturalWidth / naturalHeight`）與 `img { width: 100%; height: 100% }`，徹底鎖定標示框與頁面 1:1 對齊。
- **升級並排比對連續多頁滑鼠上下捲動翻頁與一鍵清空**：於 `foldpdf/web/app.js` 實作 `renderAllComparePages`、`buildComparePageSlot`（左右等高 `.compare-page-slot` 與每頁差異徽章）、`IntersectionObserver` 延遲載入與 `updateVisibleComparePageFromScroll`；於 `index.html` 與 `app.js` 新增 `#btn-cmp-clear-files` 與 `#btn-cmp-stage-clear-files`（`clearCompareFiles()`）。
- **極簡清爽書籤面板**：`foldpdf/session.py` 與 `server.py` 擴充 `/api/doc/bookmarks` 支援 `set_page`（指定目標頁碼）與 `reorder`（拖曳目標索引）；前端 `index.html`、`styles.css`、`app.js` 移除每條書籤下常駐的 6 顆按鈕，改為單行呈現＋單一目前項目左指示條＋可折疊「＋ 新增書籤」（含頁碼），並提供長按拖曳排序、雙擊行內改名與右鍵／「⋯」選單。
- **一步直達系統列印與列印中主視窗 X 防護**：`foldpdf/web/file_menu.js` 與 `app.js` 新增 `printDirect()` 讓工具列列印與 `Ctrl+P` 自動帶入改字與批註一步進系統列印視窗，原多條件視窗保留於「檔案 → 進階列印選項…」（`#file-print-advanced`）；`foldpdf/server.py` 與 `main.py` 新增 `app_state.printing_active` 事件，於列印視窗開啟期間在 `on_closing()` 忽略主視窗右上角 X 並於 `print_release` 清除殘留 `close_requested`，避免退出列印時誤跳關閉 PDF／程式提示。
- **合併自動獨立命名與清單清空確認**：`foldpdf/web/index.html` 與 `app.js` 將 `#merge-filename`／`#prep-merge-filename` 改為預設留空並以 `buildAutoMergeFilename` 依「首檔名（＋檔數）＋時間戳記」自動命名；取消／清空時呼叫 `resetMergeFilename()` 重置；若正預覽剛合併檔案時按右側「清空」，改彈出 `#merge-clear-confirm-modal` 選擇繼續瀏覽、儲存此檔或離開並關閉預覽檔。
- **回歸測試**：更新 `tests/test_api.py::test_bookmark_editing_nested_merge_and_crop_resize_api` 與 `tests/test_editor_browser.py`（`test_side_by_side_compare_pdf_browser_workflow`、`test_bookmark_editor_and_crop_resize_drawer`、`test_file_menu_and_print_preview`），驗證 A4 頁底標示框對齊、真實滑鼠滾輪翻頁同步、一鍵清空比對檔案、極簡書籤與指定頁碼、以及一步列印＋列印中抑制 `close_requested`。

## v0.9.15 書籤編輯、頁面裁切與統一尺寸、兩份 PDF 並排比對與工具頁圖示

已由 [PR #21](https://github.com/coloplay1/PDFEditor/pull/21) 合併並正式發布（[v0.9.15 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.15)、[Windows 建置 #50689291933](https://github.com/coloplay1/PDFEditor/actions/runs/50689291933)）。

- **書籤目錄編輯與合併保留階層書籤**：`foldpdf/pdf_engine.py` 新增 `_write_bookmarks`、`assemble_document(..., bookmarks=...)`，並升級 `merge_files` 自動將來源 PDF 的多層 Outline 嵌套掛在各檔案書籤之下；`foldpdf/session.py` 以 `page_uid` 錨定書籤，在頁面重排／插入／刪除時自動更新對應頁碼並納入 `_layout()` 與歷史時間軸；`foldpdf/server.py` 新增 `POST /api/doc/bookmarks`；前端 `index.html`、`styles.css`、`app.js` 在左側書籤面板新增工具列與行內改名、上下移、縮排／反縮排（最多 4 層）及刪除。
- **頁面裁切與統一標準紙張尺寸**：`foldpdf/pdf_engine.py` 新增 `crop_pdf_pages`（考量頁面旋轉角度之視覺四邊 mm 裁切，同步更新 `CropBox` 與 `MediaBox`）與 `normalize_page_sizes`（等比例置中統一為 A4／A3／Letter／A5／Legal，支援 `auto`／`portrait`／`landscape` 與四邊留白），更新 `inspect_pdf` 讀取實際可見 `CropBox`；`foldpdf/server.py` 新增 `POST /api/tools/crop_resize`；前端新增右側工具列 `crop-resize` 與 `#drawer-crop-resize`。
- **兩份 PDF 並排離線比對差異**：新增 `foldpdf/compare_ops.py` 實作 `compare_pdfs`（文字行比對＋`difflib.SequenceMatcher` 產出紅／綠／琥珀標註框＋Pillow `ImageChops.difference` 視覺像素差異框，相容掃描頁、印章、簽名與增減頁佔位）與 `build_compare_report_html`（繁體中文可列印離線 HTML 差異報告）；`foldpdf/server.py` 新增 `compare_state` 與 `/api/compare/{render,run,report,clear}`、`/api/dialogs/pick_compare_file`；前端新增 `檔案 → 比對兩份 PDF…`、右側工具列 `compare`（同步微調 `@media (max-height: 780px)` 確保 15 個工具在 1366×720 全數完整顯示）、`#stage-compare` 並排同步捲動檢視與 `#drawer-compare` 差異清單。
- **「工具」頁與首頁快捷卡片圖示**：於 `foldpdf/web/index.html` 與 `styles.css` 為 `#stage-tools` 全部 16 張功能卡與 `#stage-home` 4 張快捷卡補齊對應右側工具列的彩色 `.rail-ico` 線性 SVG 圖示，並將淡灰描述樣式限定於 `.quick-card-desc` 以保留徽章原色。
- **測試結果**：在僅本機回環的 Linux 環境，以 Chromium、Playwright 與合成 PDF 執行完整驗證：`git diff --check`、`python -W error -m py_compile`、`node --check foldpdf/web/*.js`、`node tests/*.js`、`FOLDPDF_BROWSER_TEST=1 python -m pytest -q` 共 **129 項全數通過**（含新增的 `test_bookmark_editing_nested_merge_and_crop_resize_api`、`test_bookmark_editor_and_crop_resize_drawer`、`test_compare_pdfs_text_visual_and_report_api`、`test_side_by_side_compare_pdf_browser_workflow`，並更新工具列計數至 15 項）。

## v0.9.14 Office 風格「檔案 → 進階…」效能與資源管理視窗

已由 [PR #20](https://github.com/coloplay1/PDFEditor/pull/20) 合併並正式發布（[v0.9.14 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.14)、[Windows 建置 #50636273236](https://github.com/coloplay1/PDFEditor/actions/runs/50636273236)）。

- **後端效能與記憶體控制**：`foldpdf/editor_ops.py` 新增 `is_ocr_loaded()` 與 `unload_ocr_engine()`；`foldpdf/workspace.py` 擴充並驗證 `ocrEnabled`、`lowMemoryPreview`、`disableThumbnails`、`readerTextLayer`、`historyLimit`（1／10／40）、`skipSplash` 及 `recovery_stats()`；`foldpdf/session.py` 支援動態調整 `MAX_HISTORY`、`MAX_RENDER_CACHE`、`MAX_RENDER_BYTES`（保持實例屬性與既有測試完全相容）並提供 `cache_stats()`；`foldpdf/server.py` 新增 `GET /api/workspace/performance`、`POST /api/workspace/release_memory`，並於停用 OCR 時攔截 `/api/tools/ocr`、`text_blocks?ocr=1` 與 Word 匯出自動 OCR。
- **Office 風格前端介面與即時連動**：`foldpdf/web/file_menu.js` 新增「進階…」選單項目，`index.html`、`styles.css` 與 `app.js` 實作左分類導覽＋右設定清單＋即時資源統計卡片與一鍵釋放記憶體／還原預設；同步串接 `reader.js`（文字選取層開關）、`editor_tools.js`（動態草稿歷史上限）、`animations.js`（跳過啟動動畫）與 `README.md` Shields.io 下載次數徽章。
- **測試結果**：在僅本機回環的 Linux 環境，以 Chromium、Playwright 與合成 PDF 執行完整驗證：`git diff --check`、`python -W error -m py_compile`、`node --check foldpdf/web/*.js`、`node tests/*.js`、`FOLDPDF_BROWSER_TEST=1 python -m pytest -q` 共 **125 項全數通過**（含新增的 `test_advanced_performance_settings_and_memory_release_api` 與 `test_file_advanced_options_dialog_and_resource_controls`）。

## v0.9.13 統一編輯歷史紀錄面板與 Windows 11 `pdf_auto_file` 圖示修補

已由 [PR #19](https://github.com/coloplay1/PDFEditor/pull/19) 合併並正式發布（[v0.9.13 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.13)、[Windows 建置 #50632107420](https://github.com/coloplay1/PDFEditor/actions/runs/50632107420)）。

- **統一編輯歷史紀錄時間軸（方案 A）**：`foldpdf/session.py` 以具名時間軸 `_history`（上限 `MAX_HISTORY + 1 = 41`，附 `label`、`detail`、`HH:MM:SS` 時間戳記與 `jump_history(index)`）取代原堆疊；`foldpdf/server.py` 新增 `POST /api/doc/history/jump` 並替各文件工具標註繁中操作名稱；前端 `index.html`、`styles.css`、`app.js` 與 `editor_tools.js` 整合 `#doc-history` 與 `#edit-history` 於同一右側歷史面板，保留既有 `#edit-history` 相容性並於有未套用草稿時先確認再回復。
- **Windows 11 `pdf_auto_file` 文件圖示修補**：`scripts/build_windows.py` 泛化 `MatchesExistingFoldPDFKeyIn(RootKey, ProgIdSubkey)`，為 `HKA` 與 `HKCU`（`IsAdminInstallMode`）補寫 `Software\Classes\pdf_auto_file\DefaultIcon`（僅在 `shell\open\command` 指向 FoldPDF 且尚未設定圖示時寫入，移除時乾淨清理）；同步補齊 `tests/test_windows_installer.py` 與 `scripts/smoke_update.py` 驗證。
- **測試結果**：在僅本機回環的 Linux 環境，以 Chromium、Playwright 與合成 PDF 執行完整驗證：`git diff --check`、`python -W error -m py_compile`、`node --check foldpdf/web/*.js`、`node tests/*.js`、`FOLDPDF_BROWSER_TEST=1 python -m pytest -q` 共 **123 項全數通過**（含新增的 `test_document_history_timeline_and_jump_api` 與 `test_unified_document_and_draft_history_timeline`）。

## v0.9.12 格式刷比例、右鍵精簡、右側長按排序與 allusers 圖示修補

已由 [PR #18](https://github.com/coloplay1/PDFEditor/pull/18) 合併並正式發布（[v0.9.12 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.12)、[Windows 建置 #50627797500](https://github.com/coloplay1/PDFEditor/actions/runs/50627797500)）。

- **改字格式刷與字級寬度**：`foldpdf/web/editor_tools.js` 新增 `measureLineWidthPt`、`fitLineRoom` 與 `refitLineWhenFontReady`，修正 `paintLine`、`applyFormatToSelectedBlocks`（字型／字級／粗斜體）與 `Ctrl＋滾輪` 放大字級時未同步展開 `line_width` 而導致橫向壓縮（`scaleX < 1`）的問題；保留原本 `--mask-width` / `--mask-height` 遮罩範圍，刷回較小字級時會還原行高。
- **安裝版所有使用者（`allusers`）文件圖示**：`scripts/build_windows.py` 在 `[Registry]` 新增 `Root: HKCU` 的 `Applications\FoldPDF.exe\DefaultIcon` 項目與 `MatchesCurrentUserFoldPDF` 檢查（僅在 `IsAdminInstallMode` 且 `HKCU` 有對應舊式指令時補寫，並相容已不存在的舊搬移路徑），解決 `allusers` 模式未補寫 `HKCU` 舊式關聯圖示的問題。
- **頁面右鍵選單與右側工具列長按排序**：`foldpdf/web/app.js` 移除右鍵選單中與左／右側工具列重複的 6 個項目，保留「列印目前文件…」與所有當頁／圖片動作；`foldpdf/web/workspace.js` 與 `styles.css` 在 `#tool-rail-list` 加入長按 240ms 上下拖曳排序（具插入指示線、跨越最愛區自動同步、放開不誤開抽屜、Esc 取消、持久化至 `/api/workspace/settings`）。
- **測試結果**：在僅本機回環的 Linux 環境，以 Chromium、Playwright 與合成 PDF 執行完整驗證：`node --check foldpdf/web/*.js`、`node tests/*.js`、`FOLDPDF_BROWSER_TEST=1 python -m pytest -q` 共 **121 項全數通過**（含新增的 `test_format_painter_preserves_text_aspect_ratio_and_width`、`test_context_menu_dedup_and_right_rail_long_press_reorder` 與更新後的 `test_pdf_document_icon_registration`）。

## v0.9.11 工具列、圖示及使用者回報修正

已正式發布（[v0.9.11 下載頁](https://github.com/coloplay1/PDFEditor/releases/tag/v0.9.11)、[Windows 建置 #50619321619](https://github.com/coloplay1/PDFEditor/actions/runs/50619321619)）。

- 左側移除「更多」，改用「圖片」直接選檔放置。右側移除重複的改字與批註，改用印章圖示和「印章與簽核」，保留內部 annotate 識別碼沿用自訂排序、隱藏和最愛。右鍵選單及「工具」頁仍可進入改字。靜態表單可直接啟用文字框。
- 測試 `test_edit_rail_picture_signature_and_stamp_drawer` 以舊版設定驗證升級、插圖、簽名、印章面板及表單捷徑。人工檢查圖示模式、清單模式、窄版視窗和儲存簽名。
- 關閉分頁時，未動過的新空白文件及儲存後未再變更的文件預設直接關閉。設定可選擇每次提醒。行內輸入、未儲存批註、待塗黑等仍須確認。新增空白分頁與插入空白頁分開判斷，復原或重做到儲存時的頁面狀態可回到已儲存。
- 使用者選擇保留原分頁和檔名，另外開啟 OCR 新檔。「掃描檔離線 OCR」以原稿加上批註的副本辨識，新分頁先預覽，再另存並沿用新檔名。取消另存會保留預覽，若選到原始 PDF 路徑則阻止覆寫。原分頁保留可編輯的批註和復原紀錄。辨識文字清單跟隨分頁。未改動行內單行辨識。
- 從檔案總管啟動及轉交給已開啟的 FoldPDF 都曾重現右側工具列寬度為 0。統一在成功開檔後清除工具篩選並展開右欄，保留圖示、清單及自訂寬度。單純切換分頁或重繪仍保留手動收合狀態。
- Linux 上限制僅本機回環，使用 Chromium、Playwright 和合成 PDF。調整工具列前完整測試 118 項通過。修正圖示測試使用的 Pillow 棄用方法後，重跑圖示及安裝腳本相關測試 6 項均通過。另有第三方 anyio 的 pytest 棄用警告。JavaScript 語法、兩組 Node 測試和 git diff 檢查通過。
- 待 Windows 10／11 實測。將 FoldPDF 選為預設程式，收合右欄、退出後雙擊含中文與空格的 PDF，確認右欄可用。再次收合，保留有未存變更的分頁，再雙擊另一份 PDF。另以原生另存視窗測取消、誤選來源、另存成功、切換新舊分頁及再次儲存。
- 已將摺角白紙、綠色標誌與紅底白字 PDF 納入文件圖示，保留程式與安裝檔原圖。以 `brand/PDF-FileIcon.svg` 及獨立的 16、24 像素 SVG 重建，ICO 含 16、24、32、48、64、128、256 七種尺寸。只需在重新輸出素材時用 Inkscape，打包沿用已建好的 ICO。
- 安裝版透過 `FoldPDF.Document`、OpenWithProgids 及 Capabilities 註冊 PDF 的開檔指令與圖示。更新前若已由「瀏覽」指定同一路徑的執行檔且未指定圖示，另補舊式關聯圖示。保留使用者選擇的預設程式，免安裝版不註冊。Windows 需驗證詳細資料檢視、小圖示、舊版升級及移除後的結果，若未更新可重新選擇一次 FoldPDF。
- `tests/test_windows_installer.py` 檢查產出的安裝腳本。`scripts/smoke_update.py` 已加入 Windows 封裝後的圖示、預設程式及移除測試，僅在拋棄式 GitHub Windows 執行環境使用，請從建置紀錄核對結果。

## v0.9.10 回歸檢查

- 2026-12-20 發布後重新跑過 Linux、Chromium 本機回環測試，109 項通過。另用三頁合成 PDF 驗證首份空白分頁、最近開啟、200% 定位、圖片複製和另存、22 pt 格式刷、改字、常用章及掃描頁。另存後原始檔雜湊不變，第 1、3 頁均讀出「系統帳號管理」。
- 另在同一測試程序連續三輪開檔、100% 檢視、第 3 頁辨識、關閉文件。每次關閉 3 秒後 Python 程序 RSS 依序為 356.8、367.9、414.4 MiB。每次預覽快取及該測試工作目錄檔案量都歸零。完整功能測試另有匯出副本，關閉文件後仍占 206.5 KiB，停止伺服器後清除。未計入 Chromium，不能直接和 Windows 工作管理員比較，也不足以確認洩漏。後續先區分 OCR 引擎常駐、重複配置和 WebView2 用量。

- `editor_tools.js` 將拖曳後的字級同步寫入預覽、復原快照與 PDF。取代 v0.9.9 的原字級限制。Shift 鎖定長寬比例，框內 Ctrl＋滾輪每次微調 0.5 pt，最高 72 pt。保留原始遮罩和 OCR 取樣範圍。格式刷只複製排版和前景色，按 Ctrl 可連續套用，Esc 取消。
- `editor_ops.py` 的 `extract_embedded_image` 以 PDFium 反算點擊位置，包含巢狀表單與旋轉。剪貼簿由本機 API 直接回傳 PNG，另存使用既有下載生命週期。依賴 pypdfium2 5.13 以上。原圖可能包含裁切與遮蓋下的內容，待永久塗黑時阻擋擷取。向量圖及超過 2,400 萬像素或單邊 32,768 像素的圖片請用整頁匯出。
- `app.js`、`server.py` 和 `workspace.py` 在 recent.json 的既有紀錄加入縮放和相對位置。未啟用最近紀錄、加密來源、未儲存的結構修改不寫入位置。常用章獨立存在 stamps.json，最多 24 個，儲存文字與格式。今天會依本機日期產生，自訂日期固定。
- 合成文件測試涵蓋 OCR 放大後儲存字級、格式刷與復原、圖片複製和下載、旋轉與重疊圖、200% 縮放的分頁和重啟還原、民國日期與常用章刪除。第一次完整測試發現歷史紀錄開啟時工具列超寬，調整窄版排列後已用深色截圖確認。
- Windows 實機仍建議檢查 WebView2 剪貼簿權限、跨螢幕 DPI、不同縮放與圖文重疊的特殊 PDF。尚未做長時間資源用量比較。

## v0.9.9 回歸檢查

- Ctrl+H 使用 /api/doc/find 的 editable_lines 模式，比對改字工具使用的水平文字行。reader.js 將目前單頁 OCR、可見文字行與既有改字草稿合併，依逐筆位置更新同一行的後續命中。editor_tools.js 的 replaceLines 驗證文字並保存一個復原步驟。原文仍可存在，不能作為機密塗黑。Ctrl+F 原有搜尋維持獨立。
- /api/tabs/copy_pages 核對來源與目標版本，依來源頁序組裝選取頁並套用所選頁的批註，將獨立副本插入目標末端。來源待塗黑或目標有未寫入的圖層時會提示先處理。保護文件的副本沿用停用復原備份的限制。
- Ctrl+Tab 和 Ctrl+Shift+Tab 依實際順序切換。關閉其他分頁透過 keep_tab_id 排除指定分頁，儲存、放棄、清除復原草稿及重開紀錄都須排除該分頁。
- 測試涵蓋繁中多次取代、取消和復原、特殊符號、已辨識掃描頁、跨文件多頁與旋轉、來源關閉、修改版本不符，以及保留分頁的未儲存草稿。Windows 實機仍需留意 WebView2 快捷鍵、長文件、大量取代和原稿背景色。
- 本版包含下列兩項先前在本機完成的修正。

- 使用者回報沒有開啟文件時按「＋」建立空白 PDF，右側工具列沒有出現。以 `rightOpen: false` 啟動，修正前已重現新增後工具列寬度仍為 0。
- `file_menu.js` 新增首份空白文件成功時，與「最近開啟」共用 `app.js` 的 `applyDocState` 顯示工具列流程，保留圖示或清單模式及自訂寬度。已有文件時再新增分頁尊重手動收合狀態，沒有更動改字程式。
- Chromium 本機測試涵蓋「＋」、Ctrl+T、Ctrl+N、檔案選單、工具操作、最近開啟、分頁及改字，10 項通過。JavaScript 語法與現有 Node.js 測試通過。尚待下一次發版的完整 CI 與 Windows 驗證。
- 同一分支加入行內改字提示。按住右下角控制點，顯示目前字級（pt，至小數一位）。文字受水平壓縮時再顯示編輯框內的字寬比例。放開或取消即移除提示。原有遮罩、OCR 取樣區、工具列指定字級和拖曳邏輯保持不變。
- `editor_tools.js` 的 `fittedLinePoints` 用 PDF 頁高及調整後的框高計算字級，與 `editor_ops.py` 寫入單行改字的規則一致。加高框時最多恢復至選定字級，更大字級須由上方選單指定。測試 `test_live_line_size_during_drag` 比對 100% 與 150% 頁面縮放、水平壓縮、取消、預覽及儲存後的實際字級。`test_resize_scanned_chinese_line` 同步檢查繁中 OCR 行的提示。
- 前兩項修正完成時通過 102 項測試。v0.9.9 合併所有改動後，在僅開啟本機回環的 Linux 環境，以 Chromium 及合成測試檔完整跑完 105 項測試，全部通過。JavaScript 語法及 Node.js 測試亦通過。

## v0.9.8 回歸檢查

- 首頁與檔案選單的最近清單共用 `openRecent`。將 `rightOpen` 設為 false 可重現舊版右側寬度為 0。成功開啟後顯示工具列，保留圖示或清單偏好，清除工具篩選。測試涵蓋兩種入口及抽屜操作。
- `foldpdf/web/reader.js` 顯示選取文字層和搜尋位置。`/api/doc/find` 按目前頁序搜尋各來源，不產生解密暫存副本。原生搜尋上限 10,000 筆。單頁 OCR 結果留在目前檢視，切換文件或版本時清空。測試改字與搜尋時須區分原文字層、隱藏 OCR 和尚未寫入的草稿。
- `foldpdf/editor_ops.py` 取每行首字的可見字型和填色。缺字型時使用替代字型。待用 Windows 實機測試系統字型、密集表格、多欄、直排文字和繁中輸入法。
- 分頁排序須保留原分頁識別碼。Ctrl+Shift+T 只重開來源，未儲存內容依原有草稿程序處理。頁碼跟隨最近清單，清除或停用紀錄時一併移除。
- 本機 Chromium 以合成繁中 PDF 測試拖選複製、搜尋、縮放、分頁與改字，掃描件實測「系統帳號」。另一份 174 頁合成檔搜尋到 348 筆，從首筆往前跳至末筆，停留時載入 2 頁影像與文字層。此結果僅代表該視窗與測試文件。
- 本機原有 93 項測試通過，新增及擴充測試分批通過。重跑整套時環境重啟，請核對本版 PR 的 Test 與 main 的 Windows 工作結果。

## v0.9.7 回歸檢查

- `foldpdf/web/workspace.js` 與 `foldpdf/server.py` 共同處理更新前的儲存、取消與放棄。比對分頁及版本，先啟動已驗證的更新程式，再移除草稿。更新啟動失敗須保留文件。
- `foldpdf/web/app.js` 使用 IntersectionObserver 保留可視區上下 900 px 內的頁面影像。IPC 輪詢附上已讀事件序號，收到新事件仍要讀完整狀態。
- `foldpdf/session.py` 清理已移除的合併上傳副本。主日誌由 `foldpdf/main.py` 設定 2 MiB 輪替並保留三份備份。暫存清理只限已登記的工作檔，不掃描舊版遺留資料夾。
- 本機 Chromium 用相同 174 頁測試檔在 12 個位置跳頁並回到起點，讀取已載入完整圖像的數量。v0.9.6 最多 36 張，v0.9.7 最多 3 張。未發生新事件時，單次查詢的回應本文從 19,569 降到 26 位元組。圖像數量會隨縮放和視窗大小變化。尚無 Windows 整體記憶體節省比例。

## 驗證與發布

在 Python 3.12、Node.js 22、Chrome 環境，從專案根目錄執行下列命令。瀏覽器測試需設定環境變數，Windows PowerShell 可用 `$env:FOLDPDF_BROWSER_TEST="1"` 後執行 pytest。

```bash
python -m pip install -r requirements-dev.txt playwright
python scripts/download_fonts.py --strict
for file in foldpdf/web/*.js; do node --check "$file" || exit 1; done
for file in tests/*.js; do node "$file" || exit 1; done
FOLDPDF_BROWSER_TEST=1 python -m pytest -q
```

v0.9.7 在只啟用回環介面的 Linux 隔離環境以 Chromium 和合成 PDF 執行，93 項測試通過。OCR 載入前呼叫 ONNX Runtime 的停用遙測介面。

v0.9.6 曾以 8 個分頁各 1,000 個模擬頁面量測 get_tabs_state，單次 Python 配置峰值約從 598 KiB 降至 2 KiB。這項數據只適用於取得分頁清單。實際 Windows 使用量、中文輸入法與使用者原稿仍待實機核對。

發布時同步 `foldpdf/__init__.py`、`pyproject.toml`、`foldpdf/web/app.js`、`foldpdf/web/index.html`、對應的 RELEASE 文件和 Windows 工作流程。先過 PR 測試，再核對合併的提交。一般 main 推送會建置，指定版本的發布提交標題才會啟動對應的發布步驟。另推 v 開頭標籤也會觸發工作流程，避免同時使用兩條發布路徑。

正式版應有 `FoldPDF-Setup.exe` 與 `FoldPDF-win64-portable.zip`。核對版本、大小、SHA-256、桌面視窗、打包程式 OCR 與更新測試。交接時附上 PR、Actions 和 Release 連結。
