"""Exercise the actual Windows updater and both release payloads on a disposable CI host."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid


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
        marker = target / "FoldPDF.install"
        if mode == "portable":
            assert not marker.exists()
        else:
            assert marker.read_text(encoding="ascii").strip() == mode
        print(f"Verified {mode} upgrade and application restart")


if __name__ == "__main__":
    if sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Run only on disposable GitHub Windows runners.")
    verify("portable", "FoldPDF-win64-portable.zip")
    verify("currentuser", "FoldPDF-Setup.exe")
