"""Install the Store package on a Windows build machine and use it the way Windows would.

    python scripts/smoke_msix.py dist/FoldPDF-Store.msix

Signs a copy with a throw-away certificate (the Store signs the real one), installs it, checks
file association, Explorer commands, files that other programs must be able to read, and removes it.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import build_msix  # noqa: E402
from smoke_packaged_exe import _make_pdf_b64  # noqa: E402

LOCAL = Path(os.environ["LOCALAPPDATA"])
OPEN, MERGE, FOLDER = ("{6B0E7C41-52B4-4C0A-9F5D-0C1A7E2D9A0%d}" % n for n in (1, 2, 3))


def ps(script: str) -> str:
    # A PowerShell 7 parent leaves module paths behind that Windows PowerShell cannot load.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    done = subprocess.run(["powershell", "-NoProfile", "-Command",
                           "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
                           "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if done.returncode:
        raise RuntimeError(done.stdout + done.stderr)
    return done.stdout.strip()


def install(package: Path) -> str:
    signed = package.with_name("FoldPDF-Store-test.msix")
    shutil.copy2(package, signed)
    pfx = package.with_name("test.pfx")
    subject = build_msix.IDENTITY["PUBLISHER"]
    ps(f"""$c = New-SelfSignedCertificate -Type Custom -Subject '{subject}' -KeyUsage DigitalSignature `
        -FriendlyName 'FoldPDF build test' -CertStoreLocation 'Cert:\\CurrentUser\\My' `
        -TextExtension @('2.5.29.37={{text}}1.3.6.1.5.5.7.3.3','2.5.29.19={{text}}')
        $p = ConvertTo-SecureString -String 'build-test' -Force -AsPlainText
        Export-PfxCertificate -Cert $c -FilePath '{pfx}' -Password $p | Out-Null
        Import-PfxCertificate -FilePath '{pfx}' -CertStoreLocation 'Cert:\\LocalMachine\\TrustedPeople' -Password $p | Out-Null""")
    subprocess.run([build_msix.sdk_tool("signtool.exe"), "sign", "/fd", "SHA256", "/f", str(pfx), "/p", "build-test",
                    str(signed)], check=True)
    pfx.unlink()
    ps(f"Add-AppxPackage -Path '{signed}'")
    family = ps(f"(Get-AppxPackage -Name '{build_msix.IDENTITY['NAME']}').PackageFamilyName")
    signed.unlink()
    return family


def running() -> list[dict]:
    found = ps("@(Get-CimInstance Win32_Process -Filter \"Name='FoldPDF.exe'\" | Select-Object ProcessId,CommandLine,"
               "ExecutablePath) | ConvertTo-Json -Compress")
    data = json.loads(found) if found else []
    return data if isinstance(data, list) else [data]


def stop_all() -> None:
    subprocess.run(["taskkill", "/IM", "FoldPDF.exe", "/T", "/F"], capture_output=True)
    for _ in range(40):
        if not running():
            return
        time.sleep(0.25)


def wait(what: str, check, seconds: float = 60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.5)
    raise AssertionError("等不到：" + what)


class App:
    """The running window, reached through the same file that a second start uses."""

    def __init__(self, home: Path):
        self.home = home

        def ready():
            try:
                info = json.loads((home / "instance.json").read_text(encoding="utf-8"))
                self.base = f"http://127.0.0.1:{info['port']}"
                self.token = info["token"]
                return self.get("/api/health").get("ok")
            except (OSError, ValueError):
                return False
        wait("FoldPDF 啟動", ready)
        with urllib.request.urlopen(self.base + "/", timeout=10) as page:
            html = page.read().decode("utf-8")
        self.boot = json.loads(re.search(r"window\.__FOLDPDF_BOOTSTRAP__\s*=\s*(\{.*?\});", html).group(1))

    def get(self, path):
        sep = "&" if "?" in path else "?"
        with urllib.request.urlopen(f"{self.base}{path}{sep}token={self.token}", timeout=60) as r:
            return json.loads(r.read())

    def post(self, path, **body):
        request = urllib.request.Request(self.base + path, json.dumps(body).encode(),
                                         {"Content-Type": "application/json", "X-FoldPDF-Token": self.token})
        with urllib.request.urlopen(request, timeout=300) as r:
            return json.loads(r.read())


def office(app: App, work: Path, check) -> None:
    """Convert a Word file, if the machine has Word or LibreOffice."""
    found = app.get("/api/info")["office"]
    if not (found["ms_office_available"] or found["libreoffice_available"]):
        print("skip Office conversion: no Word or LibreOffice here")
        return
    from docx import Document

    source = work / "報告.docx"
    doc = Document()
    doc.add_paragraph("Store package 測試")
    doc.save(source)
    app.post("/api/merge/clear")
    app.post("/api/merge/add", paths=[str(source)])
    out = work / "合併.pdf"
    app.post("/api/merge/execute", target_path=str(out))
    check("Word file is converted and saved", out.is_file() and out.read_bytes()[:5] == b"%PDF-")


def explorer_command(clsid: str, paths: list[Path], invoke: bool = True):
    """Ask Windows for the command the way Explorer does, outside the package."""
    import pythoncom
    from win32com.shell import shell

    pythoncom.CoInitialize()
    items = [shell.SHParseDisplayName(str(p), 0)[0] for p in paths]
    array = shell.SHCreateShellItemArrayFromIDLists(items)
    command = pythoncom.CoCreateInstance(clsid, None, pythoncom.CLSCTX_LOCAL_SERVER, shell.IID_IExplorerCommand)
    title, icon, state = command.GetTitle(array), command.GetIcon(array), command.GetState(array, True)
    if invoke:
        command.Invoke(array, None)
    return title, icon, state


def classic_menu(paths: list[Path]) -> list[str]:
    """Texts of Explorer's own right-click menu (Windows 10, or「顯示其他選項」in Windows 11)."""
    import pythoncom
    import win32gui
    import win32gui_struct
    from win32com.shell import shell, shellcon

    pythoncom.CoInitialize()
    desktop = shell.SHGetDesktopFolder()
    folder_pidl = shell.SHParseDisplayName(str(paths[0].parent), 0)[0]
    folder = desktop.BindToObject(folder_pidl, None, shell.IID_IShellFolder)
    children = [folder.ParseDisplayName(0, None, p.name)[1] for p in paths]
    _, menu = folder.GetUIObjectOf(0, children, shell.IID_IContextMenu, 0)
    handle = win32gui.CreatePopupMenu()
    menu.QueryContextMenu(handle, 0, 1, 0x7FFF, shellcon.CMF_NORMAL | shellcon.CMF_EXPLORE)
    texts = []
    for i in range(win32gui.GetMenuItemCount(handle)):
        info, extra = win32gui_struct.EmptyMENUITEMINFO()
        win32gui.GetMenuItemInfo(handle, i, True, info)
        text = win32gui_struct.UnpackMENUITEMINFO(info).text
        if text:
            texts.append(text)
    return texts


def main() -> int:
    package = Path(sys.argv[1]).resolve()
    failures = []

    def check(name, good, detail=""):
        print(("ok   " if good else "FAIL ") + name + (f"  {detail}" if detail != "" else ""), flush=True)
        if not good:
            failures.append(name)

    family = install(package)
    print("installed", family, flush=True)
    home = LOCAL / "Packages" / family / "LocalCache" / "FoldPDF"
    work = Path(os.environ.get("RUNNER_TEMP", LOCAL / "Temp")) / "store test 測試"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    pdfs = [work / f"文件 {n}.pdf" for n in (1, 2, 3)]
    for pdf in pdfs:
        pdf.write_bytes(base64.b64decode(_make_pdf_b64(2)))
    (work / "資料夾").mkdir()
    shutil.copy2(pdfs[0], work / "資料夾" / "內頁.pdf")
    note = work / "note.xyz"
    note.write_text("x")
    try:
        # Start menu
        subprocess.run(["explorer.exe", rf"shell:AppsFolder\{family}!FoldPDF"])
        app = App(home)
        check("start menu starts the packaged program", app.boot.get("storeApp") is True)
        check("updates are left to the Store", app.boot["updatesDisabled"] is True)
        info = app.get("/api/info")
        check("settings page describes the Store menu", info["shell_integration"].get("store") is True,
              info["shell_integration"]["note"])
        check("OCR model is present", info["ocr_available"])
        print("exe", running()[0]["ExecutablePath"])
        temp = list((home / "Temp").iterdir())
        check("temporary files are readable by other programs", bool(temp), [p.name for p in temp][:5])
        logs = home / "logs" / "foldpdf.log"
        check("log is in the package folder", logs.is_file())
        check("nothing is written to the ordinary FoldPDF folder", not (LOCAL / "FoldPDF" / "instance.json").exists())
        titles = wait("視窗", lambda: ps("(Get-Process FoldPDF | Where-Object MainWindowTitle).MainWindowTitle"))
        check("native window opened", "FoldPDF" in titles, titles)
        browser = ps("(Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | Where-Object CommandLine -Match "
                     "'type=renderer' | Measure-Object).Count")
        check("WebView2 draws the page", int(browser or 0) > 0, browser)

        # Explorer commands into the running window
        for clsid, chosen, word in ((OPEN, pdfs[:1], "開啟與編輯"), (MERGE, pdfs, "合併檔案"),
                                    (FOLDER, [work / "資料夾"], "資料夾")):
            title, icon, state = explorer_command(clsid, chosen, invoke=False)
            check(f"command「{title}」", word in title and state == 0, icon)
        check("merge is hidden for other file types", explorer_command(MERGE, [note], invoke=False)[2] == 2)

        def state():
            return json.dumps(app.get("/api/state"), ensure_ascii=False)
        explorer_command(OPEN, pdfs[:1])
        wait("從檔案總管開啟文件", lambda: pdfs[0].name in state())
        check("Explorer opens the document in the running window", True)
        explorer_command(MERGE, pdfs)
        wait("合併清單", lambda: all(p.name in state() for p in pdfs))
        check("Explorer sends all chosen files to the merge list", True)
        explorer_command(FOLDER, [work / "資料夾"])
        wait("資料夾內的檔案", lambda: "內頁.pdf" in state())
        check("Explorer sends a folder to the merge list", True)
        check("only one FoldPDF is running", len(running()) == 1, [p["CommandLine"] for p in running()])

        for chosen in (pdfs[:1], pdfs[:2], [work / "資料夾"], [note]):
            texts = classic_menu(chosen)
            print("menu", [p.name for p in chosen], [t for t in texts if "FoldPDF" in t] or texts, flush=True)
        check("Explorer's menu lists FoldPDF", any("FoldPDF" in t for t in classic_menu(pdfs[:1])))
        stop_all()

        # The same command while FoldPDF is closed: the new program must still belong to the package
        explorer_command(OPEN, pdfs[2:])
        app = App(home)
        check("Explorer starts the Store edition", app.boot.get("storeApp") is True
              and pdfs[2].name in json.dumps(app.get("/api/state"), ensure_ascii=False))

        # An ordinary GitHub copy keeps its own window, settings and updates beside it
        ordinary = ROOT / "dist" / "FoldPDF" / "FoldPDF.exe"
        if ordinary.is_file():
            subprocess.Popen([str(ordinary)])
            other = App(LOCAL / "FoldPDF")
            check("the ordinary edition runs beside it", other.boot.get("storeApp") is False
                  and other.boot["updatesDisabled"] is False and other.base != app.base and App(home).base == app.base)
        stop_all()

        # Default application: opening the file through the association
        prog = ps(r"Get-ChildItem 'HKCU:\Software\Classes' | Where-Object { $_.PSChildName -like 'AppX*' } | "
                  "ForEach-Object { $c = Get-ItemProperty ($_.PSPath + '\\Shell\\open') -ErrorAction SilentlyContinue; "
                  f"if ($c.AppUserModelID -eq '{family}!FoldPDF') {{ $_.PSChildName }} }}").split()
        check("PDF association is registered", bool(prog), prog)
        openwith = ps(r"(Get-Item 'HKCU:\Software\Classes\.pdf\OpenWithProgids').Property -join ' '")
        check("FoldPDF is offered under「開啟檔案」for PDF", any(p in openwith for p in prog), openwith)
        if prog:
            import ctypes
            from ctypes import wintypes

            class Execute(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                            ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                            ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                            ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                            ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                            ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]
            run = Execute(fMask=0x1, lpVerb="open", lpFile=str(pdfs[1]), nShow=1, lpClass=prog[0])
            run.cbSize = ctypes.sizeof(run)
            check("open through the association", bool(ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(run))))
            app = App(home)
            check("the document is open", pdfs[1].name in json.dumps(app.get("/api/state"), ensure_ascii=False),
                  [p["CommandLine"] for p in running()])
            office(app, work, check)
    finally:
        log = home / "logs" / "foldpdf.log"
        if failures and log.is_file():
            print(log.read_text(encoding="utf-8", errors="replace")[-4000:])
        stop_all()
        ps(f"Get-AppxPackage -Name '{build_msix.IDENTITY['NAME']}' | Remove-AppxPackage")
    time.sleep(2)
    check("uninstall removes its data", not home.exists())
    if failures:
        print("failed:", failures)
        return 1
    print("The Store package installs, opens files and answers Explorer.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
