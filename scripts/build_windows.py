"""Build a portable (no-install, --onedir) Windows ZIP package for FoldPDF."""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from foldpdf import APP_NAME, APP_VERSION  # noqa: E402


PORTABLE_README = f"""{APP_NAME} v{APP_VERSION}（Windows 免安裝綠色版）
==============================================

1. 解壓縮整個資料夾到任意固定位置（例如 D:\\Tools\\FoldPDF\\）。
2. 直接雙擊 FoldPDF.exe 即可啟動使用，不需要安裝也不需要管理員權限。
3. 建議開啟後切換到「設定與右鍵整合」分頁，點擊啟用：
   - 右鍵「傳送到 → FoldPDF 合併成 PDF」（最推薦：資料夾多選多檔一次合併）
   - 檔案總管右鍵選單「使用 FoldPDF 合併為 PDF / 開啟」
4. 支援 PDF、圖片（PNG/JPG/BMP/TIFF/WebP）與 Office（Word/Excel/PPT）混合合併。
   （Office 轉檔會自動呼叫電腦上已安裝的 Microsoft Office 或 LibreOffice。）
5. 所有檔案皆於本機離線處理，不會上傳至任何外部網路。
   開源授權細節請參閱本資料夾內的 LICENSE 與 THIRD_PARTY_LICENSES.md。
"""


def main() -> int:
    dist_dir = ROOT / "dist"
    build_dir = ROOT / "build"
    shutil.rmtree(dist_dir, ignore_errors=True)
    shutil.rmtree(build_dir, ignore_errors=True)

    entry = ROOT / "foldpdf" / "__main__.py"
    sep = ";" if sys.platform == "win32" else ":"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        APP_NAME,
        "--add-data",
        f"{ROOT / 'foldpdf' / 'web'}{sep}foldpdf/web",
        "--collect-all",
        "pypdfium2",
        "--collect-all",
        "pypdfium2_raw",
        "--collect-all",
        "pikepdf",
        "--collect-all",
        "webview",
        "--hidden-import",
        "reportlab.pdfbase._fontdata_enc_winansi",
        "--hidden-import",
        "reportlab.pdfbase._fontdata_widths_helvetica",
        "--hidden-import",
        "reportlab.pdfbase.cidfonts",
        "--hidden-import",
        "win32com.client",
        "--hidden-import",
        "pythoncom",
        "--hidden-import",
        "pywintypes",
        str(entry),
    ]

    assets_dir = ROOT / "foldpdf" / "assets"
    if assets_dir.is_dir():
        cmd.insert(-1, "--add-data")
        cmd.insert(-1, f"{assets_dir}{sep}foldpdf/assets")

    print("Running PyInstaller:", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)

    bundle_dir = dist_dir / APP_NAME
    if not bundle_dir.is_dir():
        raise RuntimeError(f"Expected bundle directory not found: {bundle_dir}")

    # Ship license & quick-start guide inside the portable folder
    shutil.copy2(ROOT / "LICENSE", bundle_dir / "LICENSE")
    shutil.copy2(ROOT / "THIRD_PARTY_LICENSES.md", bundle_dir / "THIRD_PARTY_LICENSES.md")
    (bundle_dir / "使用說明.txt").write_text(PORTABLE_README, encoding="utf-8")

    zip_name = f"{APP_NAME}-v{APP_VERSION}-win64-portable.zip"
    zip_path = dist_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if file_path.is_file():
                arc = Path(APP_NAME) / file_path.relative_to(bundle_dir)
                zf.write(file_path, arcname=str(arc))

    print(f"Created portable package: {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
