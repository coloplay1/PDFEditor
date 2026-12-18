"""Isolated subprocess converter for Word / Excel / PowerPoint files to PDF.

Uses the user's locally installed Microsoft Office via Windows COM automation
(when running on Windows) or falls back to LibreOffice (`soffice`) if available.
Running conversions in a separate subprocess with a timeout ensures a corrupted
Office document or hung COM server can never crash the main FoldPDF process.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

WORD_EXTS = {".doc", ".docx", ".rtf"}
EXCEL_EXTS = {".xls", ".xlsx", ".xlsm"}
PPT_EXTS = {".ppt", ".pptx"}
OFFICE_EXTS = WORD_EXTS | EXCEL_EXTS | PPT_EXTS


class OfficeConversionError(RuntimeError):
    """Raised when an Office document cannot be converted to PDF."""


def is_office_file(path: str | Path) -> bool:
    return Path(path).suffix.lower() in OFFICE_EXTS


def find_libreoffice() -> Optional[str]:
    """Locate LibreOffice soffice executable if installed."""
    for cmd in ("soffice", "libreoffice"):
        found = shutil.which(cmd)
        if found:
            return found

    if sys.platform == "win32":
        for base in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ):
            candidate = Path(base) / "LibreOffice" / "program" / "soffice.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def _convert_with_ms_office_com_inline(src_path: str, dst_path: str) -> None:
    """Worker routine executed inside an isolated subprocess on Windows."""
    import pythoncom  # type: ignore
    import win32com.client  # type: ignore

    src = str(Path(src_path).resolve())
    dst = str(Path(dst_path).resolve())
    ext = Path(src).suffix.lower()

    pythoncom.CoInitialize()
    app = None
    doc = None
    try:
        if ext in WORD_EXTS:
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            app.DisplayAlerts = 0
            doc = app.Documents.Open(src, ReadOnly=True, ConfirmConversions=False)
            # 17 = wdFormatPDF
            doc.ExportAsFixedFormat(dst, 17)
        elif ext in EXCEL_EXTS:
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            doc = app.Workbooks.Open(src, ReadOnly=True)
            # 0 = xlTypePDF
            doc.ExportAsFixedFormat(0, dst)
        elif ext in PPT_EXTS:
            app = win32com.client.DispatchEx("PowerPoint.Application")
            # PowerPoint COM often requires WithWindow=False for headless open
            doc = app.Presentations.Open(src, ReadOnly=True, Untitled=False, WithWindow=False)
            # 32 = ppSaveAsPDF
            doc.SaveAs(dst, 32)
        else:
            raise OfficeConversionError(f"不支援的 Office 檔案格式：{ext}")
    finally:
        try:
            if doc is not None:
                if ext in WORD_EXTS:
                    doc.Close(False)
                elif ext in EXCEL_EXTS:
                    doc.Close(SaveChanges=False)
                elif ext in PPT_EXTS:
                    doc.Close()
        except Exception:
            pass
        try:
            if app is not None:
                app.Quit()
        except Exception:
            pass
        pythoncom.CoUninitialize()


def _run_ms_office_subprocess(src: Path, dst: Path, timeout: int) -> None:
    """Invoke this module as an isolated child process to isolate COM crashes."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--office-convert-worker", str(src), str(dst)]
    else:
        cmd = [sys.executable, "-m", "foldpdf.office_converter", str(src), str(dst)]

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired as exc:
        raise OfficeConversionError(
            f"轉換 {src.name} 逾時（超過 {timeout} 秒），可能因檔案受密碼保護或 Office 對話框等待回應。"
        ) from exc

    if proc.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise OfficeConversionError(
            f"Microsoft Office 轉換 {src.name} 失敗：{detail or '未產生 PDF 檔案'}"
        )


def _run_libreoffice_subprocess(soffice: str, src: Path, dst: Path, timeout: int) -> None:
    """Convert an Office file using LibreOffice headless mode."""
    out_dir = dst.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    # Isolated user profile prevents conflicts with an already-open LibreOffice window
    profile_dir = out_dir / f".lo_profile_{os.getpid()}"
    profile_uri = profile_dir.resolve().as_uri()
    cmd = [
        soffice,
        "--headless",
        "--nologo",
        "--nodefault",
        "--norestore",
        f"-env:UserInstallation={profile_uri}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(src),
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired as exc:
        raise OfficeConversionError(f"LibreOffice 轉換 {src.name} 逾時（超過 {timeout} 秒）。") from exc
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)

    generated = out_dir / f"{src.stem}.pdf"
    if proc.returncode != 0 or not generated.is_file():
        detail = (proc.stderr or proc.stdout or "").strip()
        raise OfficeConversionError(f"LibreOffice 轉換 {src.name} 失敗：{detail or '未知錯誤'}")

    if generated.resolve() != dst.resolve():
        if dst.exists():
            dst.unlink()
        shutil.move(str(generated), str(dst))


def convert_office_to_pdf(
    src_path: str | Path,
    dst_path: str | Path,
    timeout: int = 90,
) -> Path:
    """Convert Word/Excel/PowerPoint to PDF using isolated child processes."""
    src = Path(src_path).resolve()
    dst = Path(dst_path).resolve()
    if not src.is_file():
        raise OfficeConversionError(f"找不到來源檔案：{src}")
    if not is_office_file(src):
        raise OfficeConversionError(f"不支援的 Office 檔案類型：{src.suffix}")

    dst.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []

    if sys.platform == "win32":
        try:
            _run_ms_office_subprocess(src, dst, timeout=timeout)
            return dst
        except OfficeConversionError as exc:
            errors.append(str(exc))

    soffice = find_libreoffice()
    if soffice:
        try:
            _run_libreoffice_subprocess(soffice, src, dst, timeout=timeout)
            return dst
        except OfficeConversionError as exc:
            errors.append(str(exc))

    if errors:
        raise OfficeConversionError("；".join(errors))
    raise OfficeConversionError(
        f"無法轉換 {src.name}：本機未偵測到可用的 Microsoft Office 或 LibreOffice。"
    )


def detect_office_capabilities() -> dict:
    """Report which Office conversion backends are available on this machine."""
    has_ms_office = False
    if sys.platform == "win32":
        try:
            import winreg

            for prog_id in ("Word.Application", "Excel.Application", "PowerPoint.Application"):
                try:
                    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id):
                        has_ms_office = True
                        break
                except OSError:
                    continue
        except Exception:
            has_ms_office = False

    lo_path = find_libreoffice()
    return {
        "ms_office_available": has_ms_office,
        "libreoffice_available": bool(lo_path),
        "libreoffice_path": lo_path or "",
        "supported_extensions": sorted(OFFICE_EXTS),
    }


def run_cli_worker(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: office_converter <src> <dst>", file=sys.stderr)
        return 2
    try:
        _convert_with_ms_office_com_inline(argv[0], argv[1])
        return 0
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(run_cli_worker(sys.argv[1:]))
