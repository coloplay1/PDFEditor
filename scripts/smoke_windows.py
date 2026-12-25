"""Real windows on Windows: pull a tab out with the mouse, move one from the menu, close the first window.

Run from the source folder on a desktop. The tests on Linux cover everything but the native part.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("LOCALAPPDATA", tempfile.mkdtemp(prefix="foldpdf_smoke_"))

from reportlab.pdfgen.canvas import Canvas  # noqa: E402

from foldpdf import main as desktop  # noqa: E402
from foldpdf.server import FoldPDFServer  # noqa: E402

failures: list[str] = []


def wait(what, check, seconds=60.0):
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            return found
        time.sleep(0.2)
    raise AssertionError(f"timed out: {what}")


def post(server, route, body):
    request = urllib.request.Request(server.url + "api/" + route, json.dumps(body).encode(), {
        "Content-Type": "application/json", "X-FoldPDF-Token": server.app_state.token})
    return json.loads(urllib.request.urlopen(request, timeout=20).read())


def names(state):
    return [tab["doc_name"] for tab in state.get_tabs_state()]


def rect(win):
    r = ctypes.wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(int(win.native.Handle.ToInt64()), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def drag(start, stops):
    user32 = ctypes.windll.user32
    user32.SetCursorPos(*start)
    time.sleep(0.3)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    x, y = start
    for tx, ty in stops:
        for step in range(1, 16):
            user32.SetCursorPos(round(x + (tx - x) * step / 15), round(y + (ty - y) * step / 15))
            user32.mouse_event(0x0001, 1, 0, 0, 0)
            time.sleep(0.03)
        x, y = tx, ty
    time.sleep(0.4)
    user32.mouse_event(0x0004, 0, 0, 0, 0)


def drive(server, webview):
    first = server.app_state
    group = first.group
    try:
        wait("first page", lambda: first.last_heartbeat)
        time.sleep(2)
        win = webview.windows[0]
        user32 = ctypes.windll.user32
        screen = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        user32.SetWindowPos(int(win.native.Handle.ToInt64()), 0, 0, 0, min(1100, screen[0] - 60), min(700, screen[1] - 60), 0x0040)
        time.sleep(1.5)
        print("screen", screen, "window", rect(win), flush=True)

        # Exactly what a person does: press on the tab, move out of the window, let go.
        box = json.loads(win.evaluate_js(
            "JSON.stringify((r => [r.left + 40, r.top + r.height / 2, devicePixelRatio])"
            "([...document.querySelectorAll('#doc-tabs-strip .doc-tab')].at(-1).getBoundingClientRect()))"))
        origin = ctypes.wintypes.POINT(0, 0)
        user32.ClientToScreen(int(win.native.Handle.ToInt64()), ctypes.byref(origin))
        start = round(origin.x + box[0] * box[2]), round(origin.y + box[1] * box[2])
        outside = screen[0] - 15, 200
        print("drag", start, "->", outside, flush=True)
        drag(start, [(start[0] + 30, start[1] + 3), (start[0] + 80, start[1] + 150), outside])
        wait("window from the drag", lambda: len(webview.windows) == 2, 30)
        second = group.others(first)[0]
        wait("second page", lambda: second.last_heartbeat)
        assert names(first) == ["a.pdf", "b.pdf"] and names(second) == ["c.pdf"], (names(first), names(second))
        print("second window", rect(webview.windows[1]), flush=True)

        time.sleep(1.5)
        win.evaluate_js(
            "document.querySelectorAll('#doc-tabs-strip .doc-tab')[1].dispatchEvent("
            "new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 200, clientY: 20}));"
            "[...document.querySelectorAll('.ctx-item')].find(e => e.textContent.includes('移到新視窗')).click()")
        wait("window from the menu", lambda: len(webview.windows) == 3, 30)
        third = next(w for w in group.windows if w not in (first, second))
        wait("third page", lambda: third.last_heartbeat)
        assert names(first) == ["a.pdf"] and names(third) == ["b.pdf"]

        # The first window goes, and a file from Explorer still finds one.
        post(server, "workspace/exit", {"tabs": first.get_tabs_state()})
        wait("first window closed", lambda: len(webview.windows) == 2 and first not in group.windows)
        time.sleep(1)
        extra = Path(tempfile.mkdtemp()) / "x.pdf"
        make(extra)
        post(server, "ipc/enqueue", {"mode": "open", "paths": [str(extra)]})
        assert sum("x.pdf" in names(state) for state in (second, third)) == 1

        for state in (second, third):
            state.exit_allowed.set()
            state.destroy_window()
            time.sleep(1.5)
        wait("all windows closed", lambda: not webview.windows)
    except BaseException:
        failures.append(traceback.format_exc())
        for state in list(group.windows):
            state.exit_allowed.set()
            try:
                state.destroy_window()
            except Exception:
                traceback.print_exc()


def make(path):
    canvas = Canvas(str(path))
    canvas.drawString(50, 700, path.stem)
    canvas.save()


def run():
    import webview

    folder = Path(tempfile.mkdtemp(prefix="foldpdf_smoke_files_"))
    server = FoldPDFServer()
    for name in ("a", "b", "c"):
        make(folder / f"{name}.pdf")
        server.app_state.open_in_new_tab(folder / f"{name}.pdf")
    url = server.start()
    threading.Thread(target=drive, args=(server, webview), daemon=True).start()
    threading.Timer(240, lambda: (print("the program did not end", *failures, flush=True), os._exit(2))).start()
    opened = desktop._launch_desktop_window(url, server.app_state)
    server.stop()
    print(*failures, sep="\n", flush=True)
    print("native windows:", "failed" if failures or not opened else "ok", flush=True)
    os._exit(1 if failures or not opened else 0)


if __name__ == "__main__":
    import ctypes.wintypes  # noqa: F401

    run()
