"""Build FoldPDF Windows portable ZIP (--onedir) and optional Inno Setup installer (.exe)."""

from __future__ import annotations

import os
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
2. 直接雙擊 FoldPDF.exe 即可開啟獨立桌面視窗使用，無須安裝也不需管理員權限。
3. 開啟後可切換到「設定與右鍵整合」分頁，一鍵啟用：
   - 檔案總管右鍵選單（「使用 FoldPDF 開啟與編輯」／「在 FoldPDF 中合併檔案...」）
   - 右鍵「傳送到 → FoldPDF 合併成 PDF」（適合一次多選超過 15 個檔案）
4. 支援 PDF、圖片（PNG/JPG/BMP/TIFF/WebP）與 Office（Word/Excel/PPT）混合合併。
   （Office 轉檔會自動呼叫電腦上已安裝的 Microsoft Office 或 LibreOffice。）
5. PDF 皆在本機處理。可在「說明」手動檢查更新，僅在操作更新時連線 GitHub。
   開源授權細節請參閱本資料夾內的 LICENSE 與 THIRD_PARTY_LICENSES.md。
"""


def _find_iscc() -> Path | None:
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    for base in (
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.environ.get("ProgramFiles", r"C:\Program Files"),
    ):
        cand = Path(base) / "Inno Setup 6" / "ISCC.exe"
        if cand.is_file():
            return cand
    return None


def _build_inno_installer(dist_dir: Path, bundle_dir: Path, icon_path: Path) -> Path | None:
    iscc = _find_iscc()
    if not iscc:
        print("Inno Setup (ISCC.exe) not found; skipping FoldPDF-Setup.exe build.")
        return None

    # Use UTF-8 with BOM so Inno Setup 6 renders Traditional Chinese UI strings cleanly
    lang_file = iscc.parent / "Languages" / "ChineseTraditional.isl"
    if lang_file.is_file():
        lang_line = 'Name: "chinesetraditional"; MessagesFile: "compiler:Languages\\ChineseTraditional.isl"'
    else:
        lang_line = 'Name: "english"; MessagesFile: "compiler:Default.isl"'

    for scope in ("currentuser", "allusers"):
        (ROOT / "build" / scope).write_text(scope, encoding="ascii")

    iss_content = f'''[Setup]
AppId={{{{7F6A0C4D-9C68-4F6F-A6C2-8F6D51B5E2A1}}}}
AppName={APP_NAME}
AppVersion={APP_VERSION}
AppPublisher={APP_NAME} Contributors
AppPublisherURL=https://github.com/coloplay1/PDFEditor
DefaultDirName={{autopf}}\\{APP_NAME}
DefaultGroupName={APP_NAME}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={dist_dir}
OutputBaseFilename={APP_NAME}-Setup
SetupIconFile={icon_path}
UninstallDisplayIcon={{app}}\\{APP_NAME}.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ChangesAssociations=yes
DisableProgramGroupPage=yes

[Languages]
{lang_line}

[Tasks]
Name: "desktopicon"; Description: "建立桌面捷徑（FoldPDF）"; GroupDescription: "捷徑與系統整合："
Name: "contextmenu"; Description: "加入檔案總管右鍵選單（「使用 FoldPDF 開啟與編輯」、「在 FoldPDF 中合併檔案...」）"; GroupDescription: "捷徑與系統整合："
Name: "sendto"; Description: "加入右鍵「傳送到 → FoldPDF 合併成 PDF」（支援一次合併超過 15 個檔案）"; GroupDescription: "捷徑與系統整合："
Name: "defaultpdf"; Description: "安裝完成後開啟 Windows「預設應用程式」設定（將 FoldPDF 設為預設 PDF 程式）"; GroupDescription: "捷徑與系統整合："; Flags: unchecked

[Files]
Source: "{ROOT / 'build' / 'currentuser'}"; DestDir: "{{app}}"; DestName: "FoldPDF.install"; Flags: ignoreversion; Check: not IsAdminInstallMode
Source: "{ROOT / 'build' / 'allusers'}"; DestDir: "{{app}}"; DestName: "FoldPDF.install"; Flags: ignoreversion; Check: IsAdminInstallMode
Source: "{bundle_dir}\\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{{autoprograms}}\\{APP_NAME}"; Filename: "{{app}}\\{APP_NAME}.exe"
Name: "{{autodesktop}}\\{APP_NAME}"; Filename: "{{app}}\\{APP_NAME}.exe"; Tasks: desktopicon
Name: "{{usersendto}}\\FoldPDF 合併成 PDF"; Filename: "{{app}}\\{APP_NAME}.exe"; Parameters: "--merge"; IconFilename: "{{app}}\\{APP_NAME}.exe"; Tasks: sendto

[Registry]
; Register an available PDF handler without assigning the user's default.
Root: HKA; Subkey: "Software\\Classes\\FoldPDF.Document"; ValueType: string; ValueName: ""; ValueData: "PDF 文件 (FoldPDF)"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\\Classes\\FoldPDF.Document\\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{{app}}\\PDF-FileIcon.ico"",0"
Root: HKA; Subkey: "Software\\Classes\\FoldPDF.Document\\shell\\open\\command"; ValueType: string; ValueName: ""; ValueData: """{{app}}\\{APP_NAME}.exe"" --open ""%1"""
Root: HKA; Subkey: "Software\\Classes\\.pdf\\OpenWithProgids"; ValueType: string; ValueName: "FoldPDF.Document"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty
Root: HKA; Subkey: "Software\\FoldPDF\\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{APP_NAME}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\\FoldPDF\\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "離線檢視與編輯 PDF 文件"
Root: HKA; Subkey: "Software\\FoldPDF\\Capabilities"; ValueType: string; ValueName: "ApplicationIcon"; ValueData: """{{app}}\\{APP_NAME}.exe"",0"
Root: HKA; Subkey: "Software\\FoldPDF\\Capabilities\\FileAssociations"; ValueType: string; ValueName: ".pdf"; ValueData: "FoldPDF.Document"
Root: HKA; Subkey: "Software\\RegisteredApplications"; ValueType: string; ValueName: "FoldPDF"; ValueData: "Software\\FoldPDF\\Capabilities"; Flags: uninsdeletevalue
; Older installs selected via Browse may use Applications\\FoldPDF.exe or pdf_auto_file as the ProgID.
Root: HKA; Subkey: "Software\\Classes\\Applications\\FoldPDF.exe\\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{{app}}\\PDF-FileIcon.ico"",0"; Flags: uninsdeletevalue uninsdeletekeyifempty; Check: MatchesExistingFoldPDF
Root: HKCU; Subkey: "Software\\Classes\\Applications\\FoldPDF.exe\\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{{app}}\\PDF-FileIcon.ico"",0"; Flags: uninsdeletevalue uninsdeletekeyifempty; Check: MatchesCurrentUserFoldPDF
Root: HKA; Subkey: "Software\\Classes\\pdf_auto_file\\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{{app}}\\PDF-FileIcon.ico"",0"; Flags: uninsdeletevalue uninsdeletekeyifempty; Check: MatchesExistingPdfAutoFile
Root: HKCU; Subkey: "Software\\Classes\\pdf_auto_file\\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{{app}}\\PDF-FileIcon.ico"",0"; Flags: uninsdeletevalue uninsdeletekeyifempty; Check: MatchesCurrentUserPdfAutoFile

; 1. Open & edit .pdf files with FoldPDF
Root: HKCU; Subkey: "Software\\Classes\\SystemFileAssociations\\.pdf\\shell\\FoldPDF.Open"; ValueType: string; ValueName: ""; ValueData: "使用 FoldPDF 開啟與編輯"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKCU; Subkey: "Software\\Classes\\SystemFileAssociations\\.pdf\\shell\\FoldPDF.Open"; ValueType: string; ValueName: "Icon"; ValueData: """{{app}}\\{APP_NAME}.exe"",0"; Tasks: contextmenu
Root: HKCU; Subkey: "Software\\Classes\\SystemFileAssociations\\.pdf\\shell\\FoldPDF.Open\\command"; ValueType: string; ValueName: ""; ValueData: """{{app}}\\{APP_NAME}.exe"" --open ""%1"""; Tasks: contextmenu

; 2. Mixed multi-select merge on all files (*\\shell)
Root: HKCU; Subkey: "Software\\Classes\\*\\shell\\FoldPDF.Merge"; ValueType: string; ValueName: ""; ValueData: "在 FoldPDF 中合併檔案..."; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKCU; Subkey: "Software\\Classes\\*\\shell\\FoldPDF.Merge"; ValueType: string; ValueName: "Icon"; ValueData: """{{app}}\\{APP_NAME}.exe"",0"; Tasks: contextmenu
Root: HKCU; Subkey: "Software\\Classes\\*\\shell\\FoldPDF.Merge"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: contextmenu
Root: HKCU; Subkey: "Software\\Classes\\*\\shell\\FoldPDF.Merge\\command"; ValueType: string; ValueName: ""; ValueData: """{{app}}\\{APP_NAME}.exe"" --merge ""%1"""; Tasks: contextmenu

; 3. Folder right-click merge
Root: HKCU; Subkey: "Software\\Classes\\Directory\\shell\\FoldPDF.Merge"; ValueType: string; ValueName: ""; ValueData: "在 FoldPDF 中合併資料夾內檔案..."; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKCU; Subkey: "Software\\Classes\\Directory\\shell\\FoldPDF.Merge"; ValueType: string; ValueName: "Icon"; ValueData: """{{app}}\\{APP_NAME}.exe"",0"; Tasks: contextmenu
Root: HKCU; Subkey: "Software\\Classes\\Directory\\shell\\FoldPDF.Merge\\command"; ValueType: string; ValueName: ""; ValueData: """{{app}}\\{APP_NAME}.exe"" --merge ""%1"""; Tasks: contextmenu

[Run]
Filename: "{{app}}\\{APP_NAME}.exe"; Parameters: "--warm-up"; StatusMsg: "正在準備第一次開啟…"; Flags: runhidden skipifsilent runasoriginaluser
Filename: "ms-settings:defaultapps?registeredAppUser={APP_NAME}"; Flags: shellexec nowait skipifsilent; Tasks: defaultpdf; Check: not IsAdminInstallMode
Filename: "ms-settings:defaultapps?registeredAppMachine={APP_NAME}"; Flags: shellexec nowait skipifsilent; Tasks: defaultpdf; Check: IsAdminInstallMode
Filename: "{{app}}\\{APP_NAME}.exe"; Description: "安裝完成後立即啟動 {APP_NAME}"; Flags: nowait postinstall skipifsilent

[Code]
function ExtractCommandExe(const Command: String): String;
var
  S: String;
  P: Integer;
begin
  S := Trim(Command);
  if S = '' then begin
    Result := '';
    Exit;
  end;
  if S[1] = '"' then begin
    Delete(S, 1, 1);
    P := Pos('"', S);
    if P > 0 then Result := Copy(S, 1, P - 1)
    else Result := S;
  end else begin
    P := Pos(' ', S);
    if P > 0 then Result := Copy(S, 1, P - 1)
    else Result := S;
  end;
end;

function MatchesExistingFoldPDFKeyIn(RootKey: Integer; const ProgIdSubkey: String): Boolean;
var
  Command, CmdExe, Exe: String;
begin
  Result := False;
  if RegValueExists(RootKey, ProgIdSubkey + '\\DefaultIcon', '') then Exit;
  if not RegQueryStringValue(RootKey, ProgIdSubkey + '\\shell\\open\\command', '', Command) then Exit;
  Exe := ExpandConstant('{{app}}\\{APP_NAME}.exe');
  CmdExe := ExtractCommandExe(Command);
  if CmdExe = '' then Exit;
  if CompareText(CmdExe, Exe) = 0 then begin
    Result := True;
    Exit;
  end;
  Result := (CompareText(ExtractFileName(CmdExe), '{APP_NAME}.exe') = 0) and (not FileExists(CmdExe));
end;

function MatchesExistingFoldPDF: Boolean;
begin
  Result := MatchesExistingFoldPDFKeyIn(HKEY_AUTO, 'Software\\Classes\\Applications\\FoldPDF.exe');
end;

function MatchesCurrentUserFoldPDF: Boolean;
begin
  Result := IsAdminInstallMode and MatchesExistingFoldPDFKeyIn(HKEY_CURRENT_USER, 'Software\\Classes\\Applications\\FoldPDF.exe');
end;

function MatchesExistingPdfAutoFile: Boolean;
begin
  Result := MatchesExistingFoldPDFKeyIn(HKEY_AUTO, 'Software\\Classes\\pdf_auto_file');
end;

function MatchesCurrentUserPdfAutoFile: Boolean;
begin
  Result := IsAdminInstallMode and MatchesExistingFoldPDFKeyIn(HKEY_CURRENT_USER, 'Software\\Classes\\pdf_auto_file');
end;
'''

    iss_path = ROOT / "build" / "foldpdf_generated.iss"
    iss_path.parent.mkdir(parents=True, exist_ok=True)
    iss_path.write_text(iss_content, encoding="utf-8-sig")

    print(f"Building Inno Setup installer with {iscc} ...")
    subprocess.run([str(iscc), str(iss_path)], cwd=ROOT, check=True)
    setup_exe = dist_dir / f"{APP_NAME}-Setup.exe"
    if not setup_exe.is_file():
        raise RuntimeError(f"Expected installer not created: {setup_exe}")
    print(f"Created Windows installer: {setup_exe} ({setup_exe.stat().st_size / (1024 * 1024):.2f} MB)")
    return setup_exe


def main() -> int:
    dist_dir = ROOT / "dist"
    build_dir = ROOT / "build"
    shutil.rmtree(dist_dir, ignore_errors=True)
    shutil.rmtree(build_dir, ignore_errors=True)

    icon_path = ROOT / "brand" / "AppIcon.ico"
    pdf_file_icon = ROOT / "brand" / "PDF-FileIcon.ico"
    if not icon_path.is_file() or not pdf_file_icon.is_file():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build_brand_assets.py")], cwd=ROOT, check=True)

    entry = ROOT / "launcher.py"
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
        "--icon",
        str(icon_path),
        "--add-data",
        f"{ROOT / 'foldpdf' / 'web'}{sep}foldpdf/web",
        "--add-data",
        f"{ROOT / 'brand'}{sep}brand",
        "--collect-all",
        "pypdfium2",
        "--collect-all",
        "pypdfium2_raw",
        "--collect-all",
        "pikepdf",
        "--collect-all",
        "docx",
        "--collect-all",
        "webview",
        "--collect-all",
        "pythonnet",
        "--collect-all",
        "clr_loader",
        "--collect-all",
        "rapidocr",
        "--collect-all",
        "omegaconf",
        "--collect-all",
        "onnxruntime",
        "--collect-all",
        "shapely",
        "--collect-all",
        "pyclipper",
        "--hidden-import",
        "clr",
        "--hidden-import",
        "webview.platforms.winforms",
        "--hidden-import",
        "webview.platforms.edgechromium",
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

    if sys.platform == "win32":
        # The helper runs from the download directory while the main bundle is closed.
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile",
                        "--windowed", "--name", "FoldPDFUpdate", "--icon", str(icon_path),
                        str(ROOT / "scripts" / "update_runner.py")], cwd=ROOT, check=True)
        shutil.move(dist_dir / "FoldPDFUpdate.exe", bundle_dir / "_internal" / "FoldPDFUpdate.exe")

    bundled_ttfs = sorted(bundle_dir.rglob("*.ttf"))
    print(f"Bundled TTF fonts in package ({len(bundled_ttfs)}): {[p.name for p in bundled_ttfs]}")

    # Ship brand file icon, licenses, offline PDF manual & quick-start guide inside the portable folder
    shutil.copy2(pdf_file_icon, bundle_dir / "PDF-FileIcon.ico")
    shutil.copy2(ROOT / "LICENSE", bundle_dir / "LICENSE")
    shutil.copy2(ROOT / "THIRD_PARTY_LICENSES.md", bundle_dir / "THIRD_PARTY_LICENSES.md")
    manual_pdf = ROOT / "docs" / "FoldPDF-使用手冊.pdf"
    if manual_pdf.is_file():
        shutil.copy2(manual_pdf, bundle_dir / "FoldPDF-使用手冊.pdf")
    from importlib.metadata import distribution
    rapid = distribution("rapidocr")
    for name in ("LICENSE", "MODEL_LICENSES.md"):
        notice = next(f for f in rapid.files if str(f).endswith(".dist-info/licenses/" + name))
        shutil.copy2(notice.locate(), bundle_dir / ("RapidOCR-" + name))
    (bundle_dir / "使用說明.txt").write_text(PORTABLE_README, encoding="utf-8")

    zip_name = f"{APP_NAME}-win64-portable.zip"
    zip_path = dist_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if file_path.is_file():
                arc = Path(APP_NAME) / file_path.relative_to(bundle_dir)
                zf.write(file_path, arcname=str(arc))

    print(f"Created portable package ({APP_VERSION}): {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.2f} MB)")

    if sys.platform == "win32":
        _build_inno_installer(dist_dir, bundle_dir, icon_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
