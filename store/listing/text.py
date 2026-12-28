"""Texts of the Microsoft Store page. Run it to check them against the limits of Partner Center."""

SHORT = "在自己的電腦上編輯、合併和整理 PDF，不用上傳文件，也不用註冊帳號。可以改字、加註解、蓋章簽名、修正掃描檔、辨識繁體中文，還能一次處理多個檔案。免費、沒有廣告。"

DESCRIPTION = """\
FoldPDF 是繁體中文的 PDF 編輯工具。所有文件都在你的電腦上處理，不會上傳，沒有網路也能使用。免費、沒有廣告，存出來的檔案也不會多出浮水印。

【編輯與註解】
• 直接修改 PDF 裡的文字，或搜尋後取代
• 選取文字後，旁邊的圖示可以馬上畫螢光筆、底線或刪除線
• 加入文字框、便利貼、圖片、線條、箭頭和圖形
• 蓋公司章、職章，或放上手寫簽名
• 填寫 PDF 表單

【合併與整理頁面】
• 把 PDF、圖片和 Office 檔案合併成一份 PDF，合併前可以看縮圖、調整順序
• 用拖曳調整頁面順序，也能旋轉、刪除、插入和裁切
• 依頁碼或書籤拆分文件
• 兩份文件左右並排，或把分頁拉成新的視窗

【掃描檔】
• 校正歪斜、清除黑邊和黑點、讓紙張變白
• 辨識繁體中文和英文，之後就能搜尋與複製文字

【分享前的處理】
• 永久塗黑敏感資料，底下的文字會一併移除
• 清除作者等隱藏資訊，加上或移除密碼
• 壓縮檔案、加浮水印、頁碼和頁首頁尾
• 匯出成 Word 或圖片

【大量檔案】
• 一次對多份文件做浮水印、壓縮、掃描檔修正等處理，常用的組合可以存成範本

【其他】
• 用 Windows 內建的語音朗讀文件，並標示正在唸的句子
• 比較兩份 PDF 的差異
• 在檔案總管按右鍵，就能開啟或合併檔案
• 支援淺色與深色模式
• 程式異常關閉時，可以找回未儲存的修改

【使用前請知道】
• 合併 Word、Excel、PowerPoint 檔案時，電腦需要安裝 Microsoft Office 或 LibreOffice。
• 朗讀中文需要 Windows 的中文語音，可以在 Windows 設定中加入。
• 手寫簽名是簽名圖案，不是電子憑證簽章。
• 文字辨識可能有誤，重要的數字和姓名請和原稿核對。"""

FEATURES = [
    "文件只在你的電腦上處理，不上傳、不用註冊",
    "直接修改 PDF 文字，或搜尋後取代",
    "螢光筆、底線、刪除線、便利貼、文字框與圖形",
    "蓋公司章、職章與手寫簽名",
    "合併 PDF、圖片與 Office 檔案，合併前可看縮圖調整順序",
    "拖曳調整頁面順序，旋轉、刪除、插入與裁切",
    "依頁碼或書籤拆分文件",
    "掃描檔校正歪斜、清除黑邊與黑點、紙張變白",
    "離線辨識繁體中文與英文",
    "永久塗黑敏感資料，清除隱藏資訊",
    "加上或移除密碼、壓縮、浮水印與頁碼",
    "匯出成 Word 或圖片",
    "一次處理多份文件，常用設定可存成範本",
    "用 Windows 內建語音朗讀文件",
    "兩份文件左右並排，或比較差異",
    "從檔案總管按右鍵開啟與合併",
]

KEYWORDS = ["PDF 編輯", "PDF 合併", "PDF 拆分", "掃描檔", "OCR 文字辨識", "PDF 簽名", "離線 PDF"]

CAPTIONS = {
    "1-標註與選取文字": "選取文字後可以馬上畫重點，也能加上箭頭和圖形",
    "2-合併檔案": "合併前先看縮圖，確認內容和順序",
    "3-掃描檔修正": "校正歪斜、清除黑邊與黑點、讓紙張變白",
    "4-左右並排": "兩份文件左右並排對照",
    "5-組織頁面": "拖曳頁面調整順序，也能旋轉、插入和刪除",
    "6-永久塗黑": "搜尋並永久塗黑敏感資料",
    "7-批次處理": "一次處理多份文件，套用前可以預覽",
}

FULL_TRUST = (
    "FoldPDF is an existing Win32 desktop application (Python with a WebView2 interface) packaged as MSIX, so it "
    "needs runFullTrust to run. It uses this access to open and save PDF files the user chooses, to print, to read "
    "aloud with the voices installed in Windows, and to convert Office documents with Microsoft Office or "
    "LibreOffice if the user has them. It does not run elevated, does not install drivers or services, and makes "
    "no network connections of its own."
)

NOTES = """\
No account or sign-in is needed. The interface is in Traditional Chinese.

Quick test:
1. Start FoldPDF. Click 開啟檔案 (Open file) on the home page and choose any PDF.
2. Drag over a line of text. Small icons appear beside it: the pen marks it as highlighted.
3. Press Ctrl+S to save.
4. In File Explorer, select two or more PDF files, right-click and choose 在 FoldPDF 中合併檔案… (Merge files in FoldPDF).

All documents are processed on the device. The app opens a local server on 127.0.0.1 for its own window only; it is not reachable from other computers. The interface uses the Microsoft Edge WebView2 Runtime.
Merging Word, Excel or PowerPoint files needs Microsoft Office or LibreOffice on the test computer. Everything else works without them."""

if __name__ == "__main__":
    assert len(SHORT) <= 270 and len(DESCRIPTION) <= 10000
    assert len(FEATURES) <= 20 and all(len(f) <= 200 for f in FEATURES)
    assert len(KEYWORDS) <= 7 and all(len(c) <= 200 for c in CAPTIONS.values())
    print(len(SHORT), len(DESCRIPTION), len(FEATURES), max(map(len, FEATURES)), len(FULL_TRUST), len(NOTES))
