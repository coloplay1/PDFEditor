"""Standalone Windows helper. Wait for a clean exit before changing any files."""
import ctypes
import hashlib
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


def wait_for_exit(pid):
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        if ctypes.get_last_error() == 87:  # already gone
            return
        raise OSError("無法確認 FoldPDF 已關閉。")
    try:
        if kernel.WaitForSingleObject(handle, 60000) != 0:
            raise OSError("FoldPDF 尚未關閉，已停止更新。")
    finally:
        kernel.CloseHandle(handle)


def portable_update(package, root):
    # Stage on the destination volume. Only replace shipped files, never the
    # user's portable folder or its unrelated contents.
    with tempfile.TemporaryDirectory(prefix=".foldpdf-", dir=root) as work:
        work = Path(work)
        stage, backup = work / "new", work / "old"
        files = []
        with zipfile.ZipFile(package) as archive:
            if sum(i.file_size for i in archive.infolist()) > 2 * 1024**3:
                raise ValueError("免安裝版解壓縮大小異常。")
            for item in archive.infolist():
                if item.is_dir():
                    continue
                parts = item.filename.split("/")
                if (len(parts) < 2 or parts[0] != "FoldPDF" or
                        any(p in ("", ".", "..") or ":" in p or "\\" in p or
                            p.endswith((" ", ".")) for p in parts)):
                    raise ValueError("免安裝版檔案路徑異常。")
                rel = Path(*parts[1:])
                if not (root / rel).resolve().is_relative_to(root.resolve()):
                    raise ValueError("更新路徑不在程式資料夾內。")
                (stage / rel).parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, (stage / rel).open("xb") as dest:
                    shutil.copyfileobj(src, dest)
                files.append(rel)
        if not (stage / "FoldPDF.exe").is_file() or not (stage / "_internal").is_dir():
            raise ValueError("免安裝版檔案不完整。")
        moved = []
        try:
            for rel in files:
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    if not target.is_file() or target.is_symlink():
                        raise OSError("更新目標檔案異常。")
                    (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                    target.replace(backup / rel)
                moved.append(rel)
                (stage / rel).replace(target)
        except Exception:
            for rel in reversed(moved):
                if (backup / rel).exists():
                    (backup / rel).replace(root / rel)
                else:
                    (root / rel).unlink(missing_ok=True)
            raise


def main():
    smoke = len(sys.argv) == 6 and sys.argv[-1] == "--check-webview"
    if len(sys.argv) != 5 and not smoke:
        return 1
    pid, app, mode, digest = sys.argv[1:5]
    app = Path(app)
    directory = Path(sys.executable).parent
    if (not re.fullmatch(r"job-[a-f0-9]{32}", directory.name)
            or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or not app.is_absolute() or app.name != "FoldPDF.exe"
            or mode not in ("portable", "currentuser", "allusers")):
        return 1
    package = directory / ("FoldPDF-win64-portable.zip" if mode == "portable" else "FoldPDF-Setup.exe")
    try:
        wait_for_exit(int(pid))
        with package.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise ValueError("更新檔驗證失敗。")
        # PyInstaller's own DLL search path must not leak to the installer.
        ctypes.windll.kernel32.SetDllDirectoryW(None)
        if mode == "portable":
            portable_update(package, app.parent)
        else:
            result = subprocess.run([str(package), "/SP-", "/SILENT", "/NORESTART",
                                     "/NOCLOSEAPPLICATIONS", "/NORESTARTAPPLICATIONS",
                                     "/" + mode.upper(), "/DIR=" + str(app.parent)])
            if result.returncode:
                raise OSError("安裝未完成，請重新開啟 FoldPDF 或下載官方安裝檔。")
        if smoke:
            return subprocess.run([str(app), "--check-webview"], cwd=app.parent, timeout=60,
                                  env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}).returncode
        subprocess.Popen([str(app)], cwd=app.parent,
                         env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        return 0
    except Exception as exc:
        if smoke:
            (directory / "error.txt").write_text(str(exc), encoding="utf-8")
            return 1
        ctypes.windll.user32.MessageBoxW(None, str(exc), "FoldPDF 更新未完成", 0x10)
        return 1
    finally:
        package.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
