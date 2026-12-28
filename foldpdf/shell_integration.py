"""User-level Windows Explorer integration (no administrator privileges required).

Provides two seamless ways to merge multi-selected files from any folder:
1. Per-user Explorer context menu (HKCU\\Software\\Classes):
   - `.pdf` files: '使用 FoldPDF 開啟與編輯'
   - All files (`*\\shell`): '在 FoldPDF 中合併檔案...' (supports mixed PDF + Image + Office multi-select)
   - Folders (`Directory\\shell`): '在 FoldPDF 中合併資料夾內檔案...'
2. Windows 'Send to' ('傳送到 -> FoldPDF 合併成 PDF'): native Windows multi-select
   passes all selected file paths in a single command-line invocation (no 15-file limit).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from .packaged import app_user_model_id, is_store_app
from .pdf_engine import SUPPORTED_MERGE_EXTS

SENDTO_LINK_NAME = "FoldPDF 合併成 PDF.lnk"
CONTEXT_OPEN_KEY = "FoldPDF.Open"
CONTEXT_MERGE_KEY = "FoldPDF.Merge"
STORE_MENU = "Microsoft Store 版的右鍵選單由 Windows 管理，不需另外設定。"


def _get_launch_command(extra_args: str) -> tuple[str, str]:
    """Return (executable, arguments) for invoking FoldPDF from Windows Explorer."""
    if getattr(sys, "frozen", False):
        exe = str(Path(sys.executable).resolve())
        return exe, extra_args
    py_exe = Path(sys.executable).resolve()
    pythonw = py_exe.with_name("pythonw.exe")
    target = str(pythonw if pythonw.is_file() else py_exe)
    return target, f"-m foldpdf {extra_args}".strip()


def _get_sendto_path() -> Optional[Path]:
    if sys.platform != "win32":
        return None
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "SendTo" / SENDTO_LINK_NAME


def get_shell_integration_status() -> dict[str, Any]:
    """Report current Windows integration status safely on any OS."""
    if sys.platform != "win32":
        return {
            "platform": sys.platform,
            "supported": False,
            "sendto_installed": False,
            "context_menu_installed": False,
            "note": "檔案總管右鍵與「傳送到」整合僅於 Windows 環境啟用。",
        }

    if is_store_app():
        # The package brings its own commands; anything written here would stay invisible to Explorer.
        return {
            "platform": "win32",
            "supported": True,
            "store": True,
            "sendto_installed": False,
            "context_menu_installed": True,
            "note": "檔案總管右鍵選單隨 Microsoft Store 版安裝，不需另外啟用。解除安裝時會一併移除。",
        }

    sendto_path = _get_sendto_path()
    sendto_installed = bool(sendto_path and sendto_path.is_file())
    ctx_installed = False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            rf"Software\Classes\*\shell\{CONTEXT_MERGE_KEY}",
        ):
            ctx_installed = True
    except OSError:
        ctx_installed = False

    return {
        "platform": "win32",
        "supported": True,
        "sendto_installed": sendto_installed,
        "context_menu_installed": ctx_installed,
        "sendto_path": str(sendto_path or ""),
        "note": "所有整合皆寫入目前使用者設定（HKCU / SendTo），無須系統管理員權限。",
    }


def install_sendto() -> dict[str, Any]:
    """Create a 'Send To -> FoldPDF 合併成 PDF' shortcut (best for >15 multi-selected files)."""
    if is_store_app():
        return {"ok": False, "message": STORE_MENU}
    if sys.platform != "win32":
        return {"ok": False, "message": "僅支援於 Windows 系統註冊「傳送到」捷徑。"}
    sendto_path = _get_sendto_path()
    if not sendto_path:
        return {"ok": False, "message": "找不到目前使用者的 SendTo 資料夾。"}

    exe, args = _get_launch_command("--merge")
    sendto_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import win32com.client  # type: ignore

        shell = win32com.client.Dispatch("WScript.Shell")
        shortcut = shell.CreateShortCut(str(sendto_path))
        shortcut.Targetpath = exe
        shortcut.Arguments = args
        shortcut.WorkingDirectory = str(Path(exe).parent)
        shortcut.IconLocation = f"{exe},0"
        shortcut.Description = "使用 FoldPDF 將選取的檔案合併成 PDF"
        shortcut.save()
    except Exception as exc:
        return {"ok": False, "message": f"建立「傳送到」捷徑失敗：{exc}"}

    return {"ok": True, "message": "已成功加入「右鍵 → 傳送到 → FoldPDF 合併成 PDF」。", **get_shell_integration_status()}


def uninstall_sendto() -> dict[str, Any]:
    if is_store_app():
        return {"ok": False, "message": STORE_MENU}
    if sys.platform != "win32":
        return {"ok": False, "message": "僅支援於 Windows 系統移除「傳送到」捷徑。"}
    sendto_path = _get_sendto_path()
    if sendto_path and sendto_path.is_file():
        sendto_path.unlink(missing_ok=True)
    return {"ok": True, "message": "已移除「傳送到 → FoldPDF 合併成 PDF」。", **get_shell_integration_status()}


def _delete_reg_tree(root: Any, subkey: str) -> None:
    import winreg

    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_ALL_ACCESS) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                    _delete_reg_tree(root, f"{subkey}\\{child}")
                except OSError:
                    break
        winreg.DeleteKey(root, subkey)
    except OSError:
        pass


def install_context_menu() -> dict[str, Any]:
    """Register per-user HKCU Explorer context menu entries supporting mixed-type multi-select."""
    if is_store_app():
        return {"ok": False, "message": STORE_MENU}
    if sys.platform != "win32":
        return {"ok": False, "message": "僅支援於 Windows 系統註冊檔案總管右鍵選單。"}
    try:
        import winreg

        # Remove legacy per-extension merge entries from v0.1.0 to avoid duplicate menu items
        for ext in sorted(SUPPORTED_MERGE_EXTS):
            _delete_reg_tree(
                winreg.HKEY_CURRENT_USER,
                rf"Software\Classes\SystemFileAssociations\{ext}\shell\{CONTEXT_MERGE_KEY}",
            )

        exe, open_base_args = _get_launch_command("--open")
        _, merge_base_args = _get_launch_command("--merge")
        open_cmd = f'"{exe}" {open_base_args} "%1"'
        merge_cmd = f'"{exe}" {merge_base_args} "%1"'

        # 1. Open & edit with FoldPDF on .pdf files
        open_key_path = rf"Software\Classes\SystemFileAssociations\.pdf\shell\{CONTEXT_OPEN_KEY}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, open_key_path) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "使用 FoldPDF 開啟與編輯")
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, f'"{exe}",0')
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{open_key_path}\\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, open_cmd)

        # 2. Merge in FoldPDF on all files (*\shell) so mixed PDF + Office + Image multi-select always works
        merge_key_path = rf"Software\Classes\*\shell\{CONTEXT_MERGE_KEY}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, merge_key_path) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "在 FoldPDF 中合併檔案...")
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, f'"{exe}",0')
            winreg.SetValueEx(k, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{merge_key_path}\\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, merge_cmd)

        # 3. Folder right-click: merge all supported files inside folder
        dir_key_path = rf"Software\Classes\Directory\shell\{CONTEXT_MERGE_KEY}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, dir_key_path) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "在 FoldPDF 中合併資料夾內檔案...")
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, f'"{exe}",0')
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{dir_key_path}\\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, merge_cmd)
    except Exception as exc:
        return {"ok": False, "message": f"註冊右鍵選單失敗：{exc}"}

    return {"ok": True, "message": "已成功註冊檔案總管右鍵選單（支援 PDF／圖片／Office 混合多選，免管理員權限）。", **get_shell_integration_status()}


def uninstall_context_menu() -> dict[str, Any]:
    if is_store_app():
        return {"ok": False, "message": STORE_MENU}
    if sys.platform != "win32":
        return {"ok": False, "message": "僅支援於 Windows 系統移除檔案總管右鍵選單。"}
    try:
        import winreg

        _delete_reg_tree(
            winreg.HKEY_CURRENT_USER,
            rf"Software\Classes\SystemFileAssociations\.pdf\shell\{CONTEXT_OPEN_KEY}",
        )
        _delete_reg_tree(
            winreg.HKEY_CURRENT_USER,
            rf"Software\Classes\*\shell\{CONTEXT_MERGE_KEY}",
        )
        for ext in sorted(SUPPORTED_MERGE_EXTS):
            _delete_reg_tree(
                winreg.HKEY_CURRENT_USER,
                rf"Software\Classes\SystemFileAssociations\{ext}\shell\{CONTEXT_MERGE_KEY}",
            )
        _delete_reg_tree(
            winreg.HKEY_CURRENT_USER,
            rf"Software\Classes\Directory\shell\{CONTEXT_MERGE_KEY}",
        )
    except Exception as exc:
        return {"ok": False, "message": f"移除右鍵選單失敗：{exc}"}

    return {"ok": True, "message": "已移除 FoldPDF 檔案總管右鍵選單。", **get_shell_integration_status()}


def open_default_apps_settings() -> dict[str, Any]:
    """Open Windows Default Apps settings directly to FoldPDF so the user can set .pdf default safely."""
    if sys.platform != "win32":
        return {"ok": False, "message": "此功能僅支援 Windows 10／11。"}
    import winreg  # type: ignore

    uri = "ms-settings:defaultapps"
    if is_store_app():
        uri += f"?registeredAUMID={app_user_model_id()}"
    for root, param in () if is_store_app() else (
        (winreg.HKEY_CURRENT_USER, "registeredAppUser=FoldPDF"),
        (winreg.HKEY_LOCAL_MACHINE, "registeredAppMachine=FoldPDF"),
    ):
        try:
            with winreg.OpenKey(root, r"Software\RegisteredApplications") as key:
                winreg.QueryValueEx(key, "FoldPDF")
                uri = f"ms-settings:defaultapps?{param}"
                break
        except OSError:
            continue
    try:
        os.startfile(uri)  # type: ignore[attr-defined]
    except Exception as exc:
        return {"ok": False, "message": f"無法開啟 Windows 預設應用程式設定：{exc}"}
    return {
        "ok": True,
        "uri": uri,
        "message": "已開啟 Windows 預設應用程式設定，請點選「設為預設值」完成 .pdf 關聯。",
    }


def show_in_folder(path: str) -> None:
    """Open Explorer at a saved file with the file selected, or at a folder."""
    from .pdf_engine import PDFEngineError

    target = os.path.abspath(path)
    if sys.platform != "win32":
        raise PDFEngineError("這個功能只能在 Windows 使用。")
    if os.path.isfile(target):
        # Explorer reads this line by itself: one string, so that spaces and commas in the name stay in place.
        subprocess.Popen(f'explorer.exe /select,"{target}"')
        return
    folder = target if os.path.isdir(target) else os.path.dirname(target)
    if not os.path.isdir(folder):
        raise PDFEngineError("找不到檔案所在的資料夾，檔案可能已移動或刪除。")
    os.startfile(folder)  # type: ignore[attr-defined]
