"""User-initiated updates. URLs, digest and file names never come from the UI."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import APP_VERSION
from .packaged import is_store_app

REPO = "coloplay1/PDFEditor"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
SETUP = "FoldPDF-Setup.exe"
ZIP = "FoldPDF-win64-portable.zip"
RUNNER = "FoldPDFUpdate.exe"
HOSTS = {"github.com", "api.github.com", "release-assets.githubusercontent.com",
         "objects.githubusercontent.com", "github-releases.githubusercontent.com"}
LIMIT = 512 * 1024 * 1024


class UpdateError(Exception):
    pass


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urllib.parse.urlsplit(newurl)
        if parts.scheme != "https" or parts.netloc not in HOSTS:
            raise UpdateError("更新下載位置不符合預期，已停止。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "FoldPDF-Update"})
    return urllib.request.build_opener(_Redirect()).open(req, timeout=20)


def _release(data, mode):
    tag = data.get("tag_name", "")
    if data.get("draft") or data.get("prerelease") or not re.fullmatch(r"v\d{1,5}\.\d{1,5}\.\d{1,5}", tag):
        raise UpdateError("目前找不到可用的正式版。")
    result = {"version": tag[1:], "available": False, "mode": mode}
    if tuple(map(int, tag[1:].split("."))) <= tuple(map(int, APP_VERSION.split("."))):
        return result
    name = ZIP if mode == "portable" else SETUP
    url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    asset = next((a for a in data["assets"] if a["name"] == name), {})
    size = asset.get("size")
    digest = asset.get("digest") or ""
    if (asset.get("browser_download_url") != url or asset.get("state") != "uploaded"
            or type(size) is not int or not 0 < size <= LIMIT
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
        raise UpdateError("新版檔案或 SHA-256 資訊不完整，請稍後再試。")
    return dict(result, available=True, name=name, size=size, url=url, digest=digest[7:],
                notes=(data.get("body") or "")[:2000], id=secrets.token_hex(16))


def install_mode():
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return "preview"
    root = Path(sys.executable).parent
    marker = root / "FoldPDF.install"
    if marker.is_file():
        mode = marker.read_text(encoding="ascii").strip()
        if mode in ("currentuser", "allusers"):
            return mode
    if any(root.glob("unins*.exe")):
        return "preview"
    return "portable"


def disabled():
    return is_store_app() or os.environ.get("FOLDPDF_DISABLE_UPDATES", "").lower() in ("1", "true", "yes")


class Updates:
    def __init__(self, profile):
        self.root = profile / "updates"
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.received = 0
        self.offer = self.ready = None
        self.launched = False
        # The running updater cannot remove its own executable on Windows.
        if self.root.is_dir():
            for folder in self.root.glob("job-*"):
                if re.fullmatch(r"job-[a-f0-9]{32}", folder.name):
                    try:
                        if (time.time() - folder.stat().st_mtime > 86400
                                and not folder.is_symlink() and folder.resolve().parent == self.root.resolve()):
                            self._clean(folder)
                    except OSError:
                        pass

    @staticmethod
    def _clean(folder):
        for name in (RUNNER, SETUP, ZIP):
            (folder / name).unlink(missing_ok=True)
        folder.rmdir()

    def close(self):
        self.cancel.set()
        if self.ready and not self.launched:
            try:
                self._clean(self.ready)
            except OSError:
                pass
            self.ready = None

    def request(self, action, ident, desktop):
        if disabled():
            raise UpdateError("Microsoft Store 會自動更新 FoldPDF。" if is_store_app() else "已停用線上更新。")
        if action == "progress":
            return {"received": self.received}
        if action == "cancel":
            self.cancel.set()
            return {"ok": True}
        if not self.lock.acquire(blocking=False):
            raise UpdateError("更新作業進行中，請稍候。")
        try:
            if self.launched:
                raise UpdateError("正在安裝更新。")
            if action == "check":
                self.close()
                self.offer = None
                mode = install_mode() if desktop else "preview"
                with _get(LATEST) as response:
                    raw = response.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    raise UpdateError("版本資訊過大，已停止。")
                offer = _release(json.loads(raw), mode)
                self.offer = offer if offer["available"] else None
                return {k: v for k, v in offer.items() if k not in ("digest", "url")}
            offer = self.offer
            if (not desktop or not offer or offer["mode"] == "preview" or ident != offer["id"]
                    or install_mode() != offer["mode"]):
                raise UpdateError("請在 Windows 桌面版重新檢查更新。")
            if action == "download":
                if not self.ready:
                    self._download(offer)
                return {"ready": True}
            if action == "apply" and self.ready:
                self._launch(offer)
                return {"ok": True}
            raise UpdateError("請重新檢查更新。")
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                raise UpdateError("GitHub 暫時限制查詢次數，請稍後再試。") from exc
            raise UpdateError("GitHub 暫時無法提供更新，請稍後再試。") from exc
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise UpdateError("更新未完成，請檢查網路連線、磁碟空間及寫入權限後再試。") from exc
        finally:
            self.lock.release()

    def _download(self, offer):
        self.cancel.clear()
        self.received = 0
        folder = self.root / ("job-" + offer["id"])
        folder.mkdir(parents=True, mode=0o700)
        digest = hashlib.sha256()
        try:
            with _get(offer["url"]) as response, (folder / offer["name"]).open("xb") as target:
                while chunk := response.read(256 * 1024):
                    if self.cancel.is_set():
                        raise UpdateError("已取消下載。")
                    self.received += len(chunk)
                    if self.received > offer["size"]:
                        raise UpdateError("檔案大小不符，已停止更新。")
                    target.write(chunk)
                    digest.update(chunk)
            if self.cancel.is_set():
                raise UpdateError("已取消下載。")
            if self.received != offer["size"] or digest.hexdigest() != offer["digest"]:
                raise UpdateError("更新檔不完整或 SHA-256 不符，已刪除並停止更新。")
            self.ready = folder
        finally:
            if not self.ready:
                self._clean(folder)

    def _launch(self, offer):
        runner = self.ready / RUNNER
        shutil.copyfile(Path(sys._MEIPASS) / RUNNER, runner)
        subprocess.Popen([str(runner), str(os.getpid()), sys.executable, offer["mode"], offer["digest"]],
                         cwd=self.ready, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        self.launched = True
