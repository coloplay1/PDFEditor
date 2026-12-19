# 第三方開源元件授權清冊（Third-Party Licenses）

FoldPDF 以企業內部安心商用、無版權爭議為設計原則。所有底層元件皆採用寬鬆開源授權（MIT、Apache 2.0、BSD、MPL 2.0、SIL OFL 1.1），**不包含任何 GPL 或 AGPL 強制開源傳染性套件，亦不打包任何具版權限制之商用作業系統字型**。

## 核心 PDF 與影像引擎

| 元件名稱 | 用途 | 授權條款 | 專案網址 |
| :--- | :--- | :--- | :--- |
| **pypdfium2** / **PDFium** | 高速 PDF 頁面渲染與文字座標擷取 | Apache-2.0 / BSD-3-Clause | https://github.com/pypdfium2-team/pypdfium2 |
| **pikepdf** | PDF 結構操作、AES-256 加密／解密、串流最佳化 | MPL-2.0 | https://github.com/pikepdf/pikepdf |
| **QPDF**（隨 pikepdf 內建） | 底層 PDF 結構檢查、重組與加密引擎 | Apache-2.0 | https://github.com/qpdf/qpdf |
| **pypdf** | PDF 頁面合併、拆分、書籤與表單讀寫 | BSD-3-Clause | https://github.com/py-pdf/pypdf |
| **Pillow** | 圖片轉 PDF、PDF 轉圖片與影像重採樣壓縮 | MIT-CMU | https://python-pillow.org/ |
| **ReportLab** | 浮水印、頁碼、頁首頁尾與註解疊加向量繪製 | BSD-3-Clause | https://www.reportlab.com/ |

## Word 文件匯出

| 元件名稱 | 用途 | 授權條款 | 專案網址 |
| :--- | :--- | :--- | :--- |
| python-docx | 建立 Word 段落、表格、圖片與分節 | MIT | https://github.com/python-openxml/python-docx |
| NumPy | 頁面格線與影像處理 | BSD-3-Clause | https://numpy.org/ |

## Windows 桌面外殼與系統整合

| 元件名稱 | 用途 | 授權條款 | 專案網址 |
| :--- | :--- | :--- | :--- |
| **pywebview** | 呼叫 Windows 系統內建 Edge WebView2 顯示桌面介面 | BSD-3-Clause | https://github.com/r0x0r/pywebview |
| **pywin32** | 呼叫本機已授權之 Microsoft Office COM 介面進行轉檔與建立 Windows 捷徑 | PSF-2.0 | https://github.com/mhammond/pywin32 |

## 開源繁體中文字型（內建打包 4 套，皆為 SIL OFL 1.1 免費商用）

| 字型名稱 | 用途 | 授權條款 | 來源 |
| :--- | :--- | :--- | :--- |
| **思源黑體（Noto Sans TC）** | 預設繁中黑體：編輯、文字方塊、浮水印與頁碼 | SIL Open Font License 1.1 | https://github.com/notofonts/noto-cjk |
| **思源宋體（Noto Serif TC）** | 正式明體／宋體：合約、公文與長文排版 | SIL Open Font License 1.1 | https://github.com/notofonts/noto-cjk |
| **霞鶩文楷（LXGW WenKai TC）** | 開源楷書字型：台灣公文楷體合法替代方案 | SIL Open Font License 1.1 | https://github.com/lxgw/LxgwWenKaiTC |
| **粉圓體（jf-openhuninn 2.1）** | 圓潤親切圓體：簡報標題、海報與備註 | SIL Open Font License 1.1 | https://github.com/justfont/open-huninn-font |

## 離線掃描檔 OCR 引擎（v0.5.0 起內建）

| 元件名稱 | 用途 | 授權條款 | 專案網址 |
| :--- | :--- | :--- | :--- |
| **RapidOCR (`rapidocr`) 與 PaddleOCR 模型（PP-OCRv6 偵測及辨識、文字方向分類）** | 全離線繁體中文／簡體中文／英文掃描檔 OCR 文字辨識 | Apache-2.0 | https://github.com/RapidAI/RapidOCR |
| **ONNX Runtime** | 本機離線神經網路推論引擎 | MIT | https://github.com/microsoft/onnxruntime |
| **OpenCV (`opencv-python`)** | OCR 影像前處理與文字區塊幾何運算 | Apache-2.0 | https://github.com/opencv/opencv-python |
| **Shapely / pyclipper / NumPy** | OCR 文字框多邊形與數值運算 | BSD-3-Clause / MIT | https://github.com/shapely/shapely |

## 合規注意事項

1. **Office 轉檔機制**：FoldPDF 本身不包含 Microsoft Office 程式碼，僅透過 Windows 標準 COM 介面呼叫使用者電腦上已合法安裝之 Microsoft Office（或免費開源之 LibreOffice）進行本機檔案轉換。
2. **完全離線運作**：所有 PDF 處理均於本機完成，絕不上傳任何公司文件至外部伺服器。
3. **字型合規**：Windows 發行包僅內建上述 4 套 SIL OFL 1.1 開源繁體中文字型，絕不重散布 Windows 專有字型；程式執行時可如同 Microsoft Word／LibreOffice 讀取使用者電腦中已合法安裝之系統字型（`C:\Windows\Fonts`）供本機編輯使用。

## python-docx

The MIT License (MIT)
Copyright (c) 2013 Steve Canny, https://github.com/scanny

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
