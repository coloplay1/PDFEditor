"""Exercise the actual Windows updater and both release payloads on a disposable CI host."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid


def user_value(key, name=""):
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Software\\" + key) as handle:
            return winreg.QueryValueEx(handle, name)[0]
    except FileNotFoundError:
        return None


def pdf_association():
    return (user_value(r"Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice", "ProgId"),
            user_value(r"Classes\.pdf"))


def verify(mode, filename):
    dist = Path("dist").resolve()
    with tempfile.TemporaryDirectory(prefix="FoldPDF update ") as tmp:
        job = Path(tmp) / ("job-" + uuid.uuid4().hex)
        job.mkdir()
        target = Path(tmp) / "FoldPDF"
        target.mkdir()
        app = target / "FoldPDF.exe"
        app.write_bytes(b"old executable")
        personal = target / "user-file.txt"
        personal.write_text("preserve")
        runner = job / "FoldPDFUpdate.exe"
        shutil.copyfile(dist / "FoldPDF" / "_internal" / runner.name, runner)
        package = job / filename
        shutil.copyfile(dist / filename, package)
        defaults = pdf_association()
        prog = r"Classes\FoldPDF.Document"
        legacy = r"Classes\Applications\FoldPDF.exe"
        auto_file = r"Classes\pdf_auto_file"
        if mode == "currentuser":
            # Model the pre-0.9.11 "Browse to FoldPDF.exe" case (both Applications\FoldPDF.exe and pdf_auto_file).
            import winreg

            assert user_value(legacy + r"\shell\open\command") is None
            assert user_value(auto_file + r"\shell\open\command") is None
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\" + legacy + r"\shell\open\command") as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, f'"{app}" "%1"')
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\" + auto_file + r"\shell\open\command") as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, f'"{app}" "%1"')
        with package.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"]) as parent:
            proc = subprocess.run([str(runner), str(parent.pid), str(app), mode, digest, "--check-webview"],
                                  cwd=job, timeout=180)
        if proc.returncode:
            failure = job / "error.txt"
            raise RuntimeError(failure.read_text(encoding="utf-8") if failure.exists()
                               else f"{mode} updater failed: {proc.returncode}")
        assert not package.exists()
        assert personal.read_text() == "preserve"
        assert (target / "_internal" / runner.name).is_file()
        icon = target / "PDF-FileIcon.ico"
        assert icon.read_bytes() == Path("brand/PDF-FileIcon.ico").read_bytes()
        assert pdf_association() == defaults
        marker = target / "FoldPDF.install"
        if mode == "portable":
            assert not marker.exists()
            assert user_value(prog + r"\DefaultIcon") is None
        else:
            assert marker.read_text(encoding="ascii").strip() == mode
            assert user_value(prog + r"\DefaultIcon") == f'"{icon}",0'
            assert user_value(prog + r"\shell\open\command") == f'"{app}" --open "%1"'
            assert user_value(legacy + r"\DefaultIcon") == f'"{icon}",0'
            assert user_value(legacy + r"\shell\open\command") == f'"{app}" "%1"'
            assert user_value(auto_file + r"\DefaultIcon") == f'"{icon}",0'
            assert user_value(auto_file + r"\shell\open\command") == f'"{app}" "%1"'
            assert user_value(r"Classes\.pdf\OpenWithProgids", "FoldPDF.Document") == ""
            assert user_value("RegisteredApplications", "FoldPDF") == r"Software\FoldPDF\Capabilities"
            assert user_value(r"FoldPDF\Capabilities\FileAssociations", ".pdf") == "FoldPDF.Document"
            subprocess.run([str(target / "unins000.exe"), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"],
                           check=True, timeout=120)
            assert pdf_association() == defaults
            assert user_value(prog + r"\DefaultIcon") is None
            assert user_value(legacy + r"\DefaultIcon") is None
            assert user_value(legacy + r"\shell\open\command") == f'"{app}" "%1"'
            assert user_value(auto_file + r"\DefaultIcon") is None
            assert user_value(auto_file + r"\shell\open\command") == f'"{app}" "%1"'
            assert user_value(r"Classes\.pdf\OpenWithProgids", "FoldPDF.Document") is None
            assert user_value("RegisteredApplications", "FoldPDF") is None
            assert personal.read_text() == "preserve"
        print(f"Verified {mode} upgrade and application restart")


if __name__ == "__main__":
    if sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Run only on disposable GitHub Windows runners.")
    verify("portable", "FoldPDF-win64-portable.zip")
    verify("currentuser", "FoldPDF-Setup.exe")
