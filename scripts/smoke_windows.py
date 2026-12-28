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
from foldpdf.shell_integration import show_in_folder  # noqa: E402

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


def glide(start, stops, press=False):
    """Move the mouse as a hand does. The button stays as it is, or goes down at the start."""
    user32 = ctypes.windll.user32
    if press:
        user32.SetCursorPos(*start)
        time.sleep(0.3)
        user32.mouse_event(0x0002, 0, 0, 0, 0)
    x, y = start
    for tx, ty in stops:
        for step in range(1, 16):
            user32.SetCursorPos(round(x + (tx - x) * step / 15), round(y + (ty - y) * step / 15))
            user32.mouse_event(0x0001, 0, 0, 0, 0)
            time.sleep(0.02)
        x, y = tx, ty


def release():
    ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.5)


def tab_point(win):
    """Where the last tab of a window is on the screen."""
    return point_on(win, "[...document.querySelectorAll('#doc-tabs-strip .doc-tab')].at(-1)", "r.left + 40, r.top + r.height / 2")


def point_on(win, element, place="r.left + r.width / 2, r.top + r.height / 2"):
    """Where a part of the page is on the screen."""
    box = json.loads(win.evaluate_js(
        f"JSON.stringify((r => [{place}, devicePixelRatio])(({element}).getBoundingClientRect()))"))
    origin = ctypes.wintypes.POINT(0, 0)
    ctypes.windll.user32.ClientToScreen(int(win.native.Handle.ToInt64()), ctypes.byref(origin))
    return round(origin.x + box[0] * box[2]), round(origin.y + box[1] * box[2])


def situation(webview, group):
    """What was on the screen when a check failed."""
    user32 = ctypes.windll.user32
    point = ctypes.wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))

    def title(handle):
        text, kind = ctypes.create_unicode_buffer(200), ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(handle, text, 200)
        user32.GetClassNameW(handle, kind, 200)
        return handle, text.value, kind.value

    user32.WindowFromPoint.argtypes = [ctypes.wintypes.POINT]
    print("mouse", (point.x, point.y), "button down", bool(user32.GetAsyncKeyState(1) & 0x8000), flush=True)
    print("over", title(user32.WindowFromPoint(point)), "in front", title(user32.GetForegroundWindow()), flush=True)
    print("windows", len(webview.windows), [names(state) for state in group.windows], flush=True)
    for win in list(webview.windows):
        try:
            print("page", win.evaluate_js(
                "JSON.stringify({focus: document.hasFocus(), body: document.body.className, "
                "busy: !document.getElementById('loading-overlay').classList.contains('hidden'), "
                "toasts: [...document.querySelectorAll('.toast')].map(t => t.textContent.trim()), "
                "dialogs: [...document.querySelectorAll('dialog[open], .modal:not(.hidden)')].map(d => d.id)})"), flush=True)
        except Exception as exc:
            print("page", exc, flush=True)


def right_click(win):
    """The menu of a page with the real mouse, also slantwise into the entries at its side."""
    user32 = ctypes.windll.user32
    shown = lambda name: win.evaluate_js(f"!document.getElementById('{name}').classList.contains('hidden')")
    spot = point_on(win, "document.querySelector('.preview-canvas-wrap')", "r.left + r.width / 2, Math.max(r.top, 0) + 260")
    for name, last in (("旋轉", "向左旋轉"), ("擷取", "另存成 PNG…")):
        glide((spot[0] - 60, spot[1] - 40), [spot])
        user32.mouse_event(0x0008, 0, 0, 0, 0)
        time.sleep(0.1)
        user32.mouse_event(0x0010, 0, 0, 0, 0)
        wait("the menu of the page", lambda: shown("pdf-context-menu"), 5)
        entry = point_on(win, f"[...document.querySelectorAll('#pdf-context-menu .ctx-item')].find(e => e.textContent.includes('{name}'))")
        glide(spot, [entry])
        wait("the entries at its side", lambda: shown("pdf-context-submenu"), 5)
        win.evaluate_js(  # Only noted, not done
            "window.pickedEntry = ''; document.getElementById('pdf-context-submenu').addEventListener('click', "
            "e => { window.pickedEntry = e.target.closest('.ctx-item')?.textContent; e.stopPropagation(); }, { capture: true, once: true }); 0")
        target = point_on(win, "document.querySelector('#pdf-context-submenu .ctx-item:last-child')")
        glide(entry, [target])
        time.sleep(0.4)
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        release()
        assert last in (win.evaluate_js("window.pickedEntry") or ""), ("not the entry", name, win.evaluate_js("window.pickedEntry"))
        win.evaluate_js("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })); 0")
        wait("the menu closed", lambda: not shown("pdf-context-menu"), 5)
    print("right click ok", flush=True)

    # On a word, first without and then with a selection. A double click selects it and brings the icons.
    word = point_on(win, "document.querySelector('.reader-text span')")
    glide(target, [word])

    def menu_on_word(buttons):
        user32.mouse_event(0x0008, 0, 0, 0, 0)
        user32.mouse_event(0x0010, 0, 0, 0, 0)
        wait("the menu on a word", lambda: shown("pdf-context-menu"), 5)
        assert win.evaluate_js("document.querySelectorAll('#pdf-context-menu .selection-icons button').length") == buttons
        win.evaluate_js("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })); 0")
        wait("the menu closed", lambda: not shown("pdf-context-menu"), 5)

    menu_on_word(0)
    time.sleep(1)
    for _ in range(2):
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
    wait("the icons beside selected words", lambda: shown("selection-bar"), 5)
    grip = "document.querySelector('#selection-bar .grip')"
    here = point_on(win, grip)
    there = here[0] + 90, here[1] + 120
    glide(word, [here])
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    glide(here, [there])
    release()
    now = point_on(win, grip)
    assert abs(now[0] - there[0]) < 4 and abs(now[1] - there[1]) < 4, ("the icons did not follow", here, there, now)
    glide(there, [word])
    menu_on_word(5)
    win.evaluate_js("getSelection().removeAllRanges(); 0")
    print("icons ok", flush=True)


def drive(server, webview):
    first = server.app_state
    group = first.group
    try:
        wait("first page", lambda: first.last_heartbeat)
        time.sleep(2)
        win = webview.windows[0]
        voices = win.evaluate_js("speechSynthesis.getVoices().filter(v => v.localService).map(v => v.name).join(', ')")
        print("voices", voices, flush=True)
        assert voices, "Windows has voices, but the page does not see them"
        user32 = ctypes.windll.user32
        screen = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        user32.SetWindowPos(int(win.native.Handle.ToInt64()), 0, 0, 0, min(1100, screen[0] - 60), min(700, screen[1] - 60), 0x0040)
        time.sleep(1.5)
        print("screen", screen, "window", rect(win), flush=True)

        # On a slow machine the opening screen is still there and would take the first click.
        wait("the end of the opening screen", lambda: win.evaluate_js(
            "getComputedStyle(document.getElementById('splash-overlay')).display === 'none'"))
        wait("the words of the page", lambda: win.evaluate_js("Boolean(document.querySelector('.reader-text span'))"))
        time.sleep(0.5)
        right_click(win)

        # Exactly what a person does: press on the tab and pull it down a little. The button stays down.
        start = tab_point(win)
        pulled = start[0] + 10, start[1] + 75
        began = time.time()
        glide(start, [pulled], press=True)
        wait("window while the button is down", lambda: len(webview.windows) == 2 and webview.windows[1].native, 30)
        print("shown after", round(time.time() - began, 2), "seconds", flush=True)
        second = group.others(first)[0]
        pulled_out = webview.windows[1]
        for stop in ((500, 260), (300, 150)):
            glide(pulled, [stop])
            pulled = stop
            time.sleep(0.4)
            left, top, *_ = rect(pulled_out)
            assert (left, top) == (stop[0] - 150, stop[1] - 16), ("does not follow", stop, rect(pulled_out))
        release()
        glide(pulled, [(700, 500)])
        time.sleep(0.3)
        assert rect(pulled_out)[:2] == (150, 134), ("does not stay", rect(pulled_out))
        wait("second page", lambda: second.last_heartbeat)
        assert names(first) == ["a.pdf", "b.pdf"] and names(second) == ["c.pdf"], (names(first), names(second))

        # The only tab takes its window along, also a maximized one.
        for maximized in (False, True):
            time.sleep(1.5)
            if maximized:
                pulled_out.maximize()
                time.sleep(1.5)
            before, start = rect(pulled_out), tab_point(pulled_out)
            stop = start[0] + 60, start[1] + 90
            glide(start, [stop], press=True)
            time.sleep(0.8)
            glide(stop, [(stop[0] + 40, stop[1] + 30)])
            release()
            after = rect(pulled_out)
            print("moved", before, after, flush=True)
            assert after[1] > before[1] + 60 and len(webview.windows) == 2
            if maximized:
                assert after[2] - after[0] < before[2] - before[0]
                assert after[0] <= stop[0] + 40 <= after[2]
            user32.SetWindowPos(int(pulled_out.native.Handle.ToInt64()), 0, 40, 40, 0, 0, 0x0001 | 0x0004)
            time.sleep(0.5)

        # Back onto the tab bar of the first window. Both are seen while the button is down.
        time.sleep(1.5)
        bar = tab_point(win)
        first_tab = bar[0] - 60, bar[1]
        glide(tab_point(pulled_out), [(500, 400), first_tab], press=True)
        time.sleep(0.5)
        handle = int(pulled_out.native.Handle.ToInt64())
        assert user32.GetWindowLongW(handle, -20) & 0x80000, "no sign that it can be let go here"
        glide(first_tab, [(500, 400)])
        time.sleep(0.3)
        assert not user32.GetWindowLongW(handle, -20) & 0x80000
        glide((500, 400), [first_tab])
        release()
        began = time.time()
        wait("one window again", lambda: len(webview.windows) == 1, 30)
        wait("the tab on the page", lambda: not first.arrivals)
        print("back after", round(time.time() - began, 2), "seconds", flush=True)
        time.sleep(1)
        assert sorted(names(first)) == ["a.pdf", "b.pdf", "c.pdf"], names(first)
        assert group.windows == [first] and len(group.servers) == 1, "the other window has not ended"

        # Pulled out and put back in one go, before the new window has loaded
        def out(back=False):
            start = tab_point(win)
            down = start[0] + 10, start[1] + 75
            glide(start, [down], press=True)
            wait("window", lambda: len(webview.windows) == 2 and webview.windows[1].native, 30)
            if back:
                glide(down, [start])
            release()

        for _ in range(3):
            out(back=True)
            wait("one window after changing one's mind", lambda: len(webview.windows) == 1 and group.windows == [first], 40)
            wait("the tab on the page", lambda: not first.arrivals)
            time.sleep(1)
            assert sorted(names(first)) == ["a.pdf", "b.pdf", "c.pdf"], names(first)
        out()
        second = group.others(first)[0]
        wait("page of the window for the rest", lambda: second.last_heartbeat)
        assert len(names(first)) == 2 and len(names(second)) == 1
        print("put back and pulled out again", names(first), names(second), flush=True)

        # From the File menu
        win.evaluate_js("document.dispatchEvent(new KeyboardEvent('keydown', "
                        "{key: 'N', code: 'KeyN', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true}))")
        wait("empty window", lambda: len(webview.windows) == 3, 30)
        empty = next(w for w in group.windows if w not in (first, second))
        wait("page of the empty window", lambda: empty.last_heartbeat)
        assert names(empty) == [] and len(names(first)) == 2

        # The way to a saved file: Explorer at its folder
        folder = Path(tempfile.mkdtemp()) / "儲存, 測試 1"
        folder.mkdir()
        (folder / "範例 (1).pdf").write_bytes(b"x")
        show_in_folder(str(folder / "範例 (1).pdf"))

        def explorer():
            found = []

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
            def look(handle, _):
                text = ctypes.create_unicode_buffer(200)
                user32.GetWindowTextW(handle, text, 200)
                if text.value.startswith(folder.name):
                    found.append(handle)
                return True

            user32.EnumWindows(look, 0)
            return found

        wait("Explorer at the folder", explorer, 30)
        for handle in explorer():
            user32.PostMessageW(handle, 0x0010, 0, 0)
        print("folder ok", flush=True)
        time.sleep(1)
        post(group.servers[id(empty)], "workspace/exit", {"tabs": []})
        wait("the empty window closed", lambda: len(webview.windows) == 2 and empty not in group.windows)

        time.sleep(1.5)
        win.evaluate_js(
            "document.querySelectorAll('#doc-tabs-strip .doc-tab')[1].dispatchEvent("
            "new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 200, clientY: 20}));"
            "[...document.querySelectorAll('.ctx-item')].find(e => e.textContent.includes('移到新視窗')).click()")
        wait("window from the menu", lambda: len(webview.windows) == 3, 30)
        third = next(w for w in group.windows if w not in (first, second))
        wait("third page", lambda: third.last_heartbeat)
        assert len(names(first)) == 1 and len(names(third)) == 1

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
        try:
            situation(webview, group)
        except Exception:
            traceback.print_exc()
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
    threading.Timer(400, lambda: (print("the program did not end", *failures, flush=True), os._exit(2))).start()
    opened = desktop._launch_desktop_window(url, server.app_state)
    server.stop()
    print(*failures, sep="\n", flush=True)
    print("native windows:", "failed" if failures or not opened else "ok", flush=True)
    os._exit(1 if failures or not opened else 0)


if __name__ == "__main__":
    import ctypes.wintypes  # noqa: F401

    run()
