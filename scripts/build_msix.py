"""Pack the finished dist/FoldPDF folder as an MSIX for the Microsoft Store.

    python scripts/build_windows.py
    python scripts/build_msix.py            # dist/FoldPDF-Store.msix, unsigned: the Store signs it

The three identity values come from Partner Center (產品管理 → 產品身分識別). They are public:
every installed copy shows them. The GitHub installer and portable ZIP do not use this script.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from foldpdf import APP_VERSION  # noqa: E402

IDENTITY = {
    "NAME": os.environ.get("MSIX_NAME") or "JiaRong.FoldPDF",
    "PUBLISHER": os.environ.get("MSIX_PUBLISHER") or "CN=FC6F343D-1016-4729-AA35-351BE8FA7987",
    "PUBLISHER_NAME": os.environ.get("MSIX_PUBLISHER_NAME") or "Jia Rong",
    "DISPLAY_NAME": os.environ.get("MSIX_DISPLAY_NAME") or "FoldPDF",
}
# The updater has no place in a Store package: the Store delivers new versions.
# python-docx keeps an unpacked copy of its default.docx; the "[Content_Types].xml" in it is a name
# that MSIX reserves for itself, and python-docx never reads that folder.
LEFT_OUT = ("FoldPDFUpdate.exe", "使用說明.txt", "default-docx-template")
SQUARES = {"Square44x44Logo": 44, "Square71x71Logo": 71, "Square150x150Logo": 150,
           "Square310x310Logo": 310, "StoreLogo": 50}


def manifest() -> str:
    text = (ROOT / "store" / "AppxManifest.xml").read_text(encoding="utf-8")
    values = dict(IDENTITY, VERSION=APP_VERSION + ".0")  # The Store keeps the fourth number for itself
    for key, value in values.items():
        text = text.replace(f"@{key}@", escape(value, {'"': "&quot;"}))
    return text


def menu_source() -> str:
    from foldpdf.pdf_engine import SUPPORTED_MERGE_EXTS

    kinds = ", ".join(f'L"{ext}"' for ext in sorted(SUPPORTED_MERGE_EXTS))
    return (ROOT / "store" / "ExplorerMenu.cpp").read_text(encoding="utf-8").replace("/*EXTS*/", kinds)


def write_assets(folder: Path) -> None:
    from PIL import Image

    folder.mkdir(parents=True, exist_ok=True)
    icon = Image.open(ROOT / "brand" / "AppIcon.png").convert("RGBA")
    page = Image.open(ROOT / "brand" / "PDF-FileIcon.png").convert("RGBA")

    def save(name: str, width: int, height: int, share: float, source=icon) -> None:
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        side = max(1, round(min(width, height) * share))
        small = source.resize((side, side), Image.LANCZOS)
        canvas.paste(small, ((width - side) // 2, (height - side) // 2))
        canvas.save(folder / name)

    for scale in (100, 125, 150, 200, 400):
        for name, side in SQUARES.items():
            if name == "Square310x310Logo" and scale > 200:
                continue
            size = round(side * scale / 100)
            save(f"{name}.scale-{scale}.png", size, size, 1.0 if side <= 50 else 0.6)
        save(f"Wide310x150Logo.scale-{scale}.png", round(310 * scale / 100), round(150 * scale / 100), 0.6)
    for size in (16, 20, 24, 32, 40, 48, 64, 256):
        save(f"Square44x44Logo.targetsize-{size}.png", size, size, 1.0)
        for form in ("unplated", "lightunplated"):  # The taskbar shows the icon without a coloured plate
            save(f"Square44x44Logo.targetsize-{size}_altform-{form}.png", size, size, 1.0)
        save(f"PdfFile.targetsize-{size}.png", size, size, 1.0, page)


def sdk_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    kits = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    tools = sorted(kits.glob(f"10.*/x64/{name}"), key=lambda p: [int(n) for n in p.parts[-3].split(".")])
    if not tools:
        raise RuntimeError(f"找不到 Windows SDK 的 {name}")
    return str(tools[-1])


def build_menu(out: Path, work: Path) -> None:
    """Compile the Explorer commands with the Visual Studio C++ tools."""
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / \
        "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    studio = subprocess.run([str(vswhere), "-latest", "-products", "*", "-requires",
                             "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                            capture_output=True, text=True, check=True).stdout.strip()
    if not studio:
        raise RuntimeError("找不到 Visual Studio 的 C++ 工具")
    source = work / "ExplorerMenu.cpp"
    source.write_text(menu_source(), encoding="utf-8")
    shutil.copy2(ROOT / "store" / "ExplorerMenu.def", work / "ExplorerMenu.def")
    batch = work / "compile.cmd"
    batch.write_text(
        f'@call "{studio}\\VC\\Auxiliary\\Build\\vcvars64.bat" >nul || exit /b 1\r\n'
        '@cl /nologo /utf-8 /std:c++17 /EHsc /O1 /MT /W4 /guard:cf /LD ExplorerMenu.cpp ExplorerMenu.def '
        f'/Fe:"{out}" /link /guard:cf ole32.lib shell32.lib user32.lib\r\n', encoding="ascii")
    subprocess.run(["cmd", "/c", str(batch)], cwd=work, check=True)


def main() -> int:
    if sys.platform != "win32":
        raise SystemExit("MSIX 只能在 Windows 建置。")
    bundle = ROOT / "dist" / "FoldPDF"
    if not (bundle / "FoldPDF.exe").is_file():
        raise SystemExit("請先執行 scripts/build_windows.py。")
    work = ROOT / "build" / "msix"
    shutil.rmtree(work, ignore_errors=True)
    layout = work / "layout"
    shutil.copytree(bundle, layout, ignore=shutil.ignore_patterns(*LEFT_OUT))
    (layout / "AppxManifest.xml").write_text(manifest(), encoding="utf-8")
    write_assets(layout / "Assets")
    build_menu(work / "FoldPDFExplorerMenu.dll", work)
    shutil.copy2(work / "FoldPDFExplorerMenu.dll", layout)

    config = work / "priconfig.xml"
    makepri = sdk_tool("makepri.exe")
    subprocess.run([makepri, "createconfig", "/cf", str(config), "/dq", "zh-TW", "/pv", "10.0.0", "/o"], check=True)
    # One resources.pri with every icon size, not separate files for resource packages.
    text = config.read_text(encoding="utf-8-sig")
    start, end = text.find("<packaging>"), text.find("</packaging>")
    if start >= 0:
        text = text[:start] + text[end + len("</packaging>"):]
    config.write_text(text, encoding="utf-8")
    # Index the icons only: the application's own files are read by path.
    assets = work / "resources"
    shutil.copytree(layout / "Assets", assets / "Assets")
    subprocess.run([makepri, "new", "/pr", str(assets), "/cf", str(config), "/mn", str(layout / "AppxManifest.xml"),
                    "/of", str(layout / "resources.pri"), "/o"], check=True)

    package = ROOT / "dist" / "FoldPDF-Store.msix"
    packed = subprocess.run([sdk_tool("makeappx.exe"), "pack", "/d", str(layout), "/p", str(package), "/o"],
                            capture_output=True, text=True, errors="replace")
    if packed.returncode:  # One line per packed file otherwise
        raise RuntimeError(packed.stdout[-3000:] + packed.stderr)
    print(f"{package} ({package.stat().st_size / 1048576:.1f} MB) {IDENTITY['NAME']} {APP_VERSION}.0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
