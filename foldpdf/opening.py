"""What the window shows until the page is there.

The first start of WebView2 after Windows was started or FoldPDF was installed can take many
seconds. Without this the window stays empty all that time, as if the program had stopped.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path

STARTED = time.monotonic()
PAPER = {False: ("#F5F7FA", "#202124", "#5F6368"), True: ("#081828", "#F5F7FA", "#9BB0C7")}  # Page, title and text


def is_dark(theme: str) -> bool:
    if theme != "system" or sys.platform != "win32":
        return theme == "dark"
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def _icon() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "brand" / "AppIcon.png"


def _cover(form, dark: bool):
    """A plain Windows panel over the page: its name and what is going on. Returns the panel and its text."""
    import System.Drawing as Drawing  # type: ignore
    import System.Windows.Forms as Forms  # type: ignore

    paper, title, text = (Drawing.ColorTranslator.FromHtml(color) for color in PAPER[dark])
    size = lambda value: round(value * form.DeviceDpi / 96)
    panel = Forms.TableLayoutPanel()
    panel.Dock = Forms.DockStyle.Fill
    panel.BackColor = paper
    panel.ColumnCount, panel.RowCount = 1, 5
    panel.ColumnStyles.Add(Forms.ColumnStyle(Forms.SizeType.Percent, 100.0))
    for share in (50.0, 0, 0, 0, 50.0):
        panel.RowStyles.Add(Forms.RowStyle(Forms.SizeType.Percent, share) if share else Forms.RowStyle(Forms.SizeType.AutoSize))
    icon = Forms.PictureBox()
    icon.Image = Drawing.Image.FromFile(str(_icon()))
    icon.SizeMode = Forms.PictureBoxSizeMode.Zoom
    icon.Size = Drawing.Size(size(72), size(72))
    icon.Anchor = getattr(Forms.AnchorStyles, "None")
    panel.Controls.Add(icon, 0, 1)
    labels = []
    for row, (words, points, color) in enumerate((("FoldPDF", 20.0, title), ("正在開啟…", 10.5, text)), 2):
        label = Forms.Label()
        label.Text = words
        label.AutoSize = True
        label.Font = Drawing.Font("Microsoft JhengHei UI", points)
        label.ForeColor = color
        label.Anchor = getattr(Forms.AnchorStyles, "None")
        label.Margin = Forms.Padding(0, size(10), 0, 0)
        panel.Controls.Add(label, 0, row)
        labels.append(label)
    form.Controls.Add(panel)
    panel.BringToFront()

    def draw(_sender, _args):
        # WebView2 keeps the window busy from here on, so the parts are drawn before that.
        for part in (panel, icon, *labels):
            part.Refresh()

    form.Shown += draw
    return panel, labels[-1]


def cover_until_loaded(win, dark: bool) -> None:
    """Only in the first window. The page opens in a moment when WebView2 is already running."""
    parts: list = []

    def on_window(action) -> None:
        from System import Action  # type: ignore

        try:
            win.native.BeginInvoke(Action(action))
        except Exception:
            logging.debug("開啟畫面更新失敗。", exc_info=True)  # The window was closed in the meantime.

    def show():
        try:
            parts.extend(_cover(win.native, dark))
        except Exception:
            logging.warning("無法顯示開啟畫面。", exc_info=True)

    def explain():
        if parts:
            parts[1].Text = "第一次開啟需要多一點時間，請稍候…"

    def remove():
        if not parts:
            return
        panel = parts[0]
        parts.clear()
        win.native.Controls.Remove(panel)
        panel.Dispose()
        win.native.Refresh()  # Draws the page anew, as switching to another window and back would.

    def loaded():
        logging.info("畫面已載入：程式啟動後 %.1f 秒。", time.monotonic() - STARTED)
        on_window(remove)

    def shown():
        logging.info("視窗已顯示：程式啟動後 %.1f 秒。", time.monotonic() - STARTED)
        for seconds, action in ((2.5, explain), (40, remove)):
            timer = threading.Timer(seconds, on_window, (action,))
            timer.daemon = True
            timer.start()

    win.events.before_show += show
    win.events.shown += shown
    win.events.loaded += loaded


def warm_up(limit: float = 25) -> int:
    """Run once by the installer, so that Windows has read the parts of FoldPDF and WebView2 before the first start."""
    timer = threading.Timer(limit, os._exit, (0,))
    timer.daemon = True
    timer.start()
    try:
        from . import server  # noqa: F401
        from .fonts import list_available_fonts

        list_available_fonts()
        import webview  # type: ignore

        win = webview.create_window("FoldPDF", html="<!doctype html><title>FoldPDF</title>", hidden=True)
        win.events.loaded += win.destroy
        webview.start(gui="edgechromium" if sys.platform == "win32" else None)
        logging.info("第一次開啟的準備已完成，共 %.1f 秒。", time.monotonic() - STARTED)
    except Exception:
        logging.warning("第一次開啟的準備沒有完成，不影響使用。", exc_info=True)
    return 0
