"""On Windows: prints a real document into a file with the printer that every Windows has, and looks at the result.

Then it opens the window of the driver and the print window of Windows, presses their buttons, and looks whether what was
chosen in FoldPDF went in and came back. Pictures of both go to the folder that is given.
"""
import ctypes
import logging
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
logging.basicConfig(level=logging.INFO, stream=sys.stdout)

from foldpdf import win_print  # noqa: E402

if sys.platform != "win32":
    sys.exit("only on Windows")
from ctypes import wintypes  # noqa: E402

user = ctypes.WinDLL("user32")
user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user.GetDlgItem.restype, user.GetDlgItem.argtypes = wintypes.HWND, [wintypes.HWND, ctypes.c_int]
user.GetParent.restype, user.GetParent.argtypes = wintypes.HWND, [wintypes.HWND]
user.GetDlgCtrlID.argtypes = user.IsWindow.argtypes = user.IsWindowVisible.argtypes = [wintypes.HWND]
user.MapWindowPoints.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_void_p, wintypes.UINT]
user.GetWindowRect.argtypes = user.GetClientRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
EACH = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
pictures = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def words(hwnd):
    text, kind = ctypes.create_unicode_buffer(300), ctypes.create_unicode_buffer(100)
    user.GetWindowTextW(hwnd, text, 300)
    user.GetClassNameW(hwnd, kind, 100)
    return kind.value, text.value


def windows(parent=None):
    found = []
    call = EACH(lambda hwnd, _: found.append(hwnd) or True)
    user.EnumChildWindows(parent, call, 0) if parent else user.EnumWindows(call, 0)
    return found


user.SendMessageW.restype, user.SendMessageW.argtypes = ctypes.c_ssize_t, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p]
LISTS = {0x7F01: "gray", 0x7F02: "layout", 0x7F03: "paper", 0x7F04: "duplex"}


def chosen_in(box):
    """What stands in a list, and all that can be chosen there"""
    texts = []
    for n in range(user.SendMessageW(box, 0x146, 0, None)):
        text = ctypes.create_unicode_buffer(200)
        user.SendMessageW(box, 0x148, n, ctypes.addressof(text))
        texts.append(text.value)
    at = user.SendMessageW(box, 0x147, 0, None)
    return texts[at] if at >= 0 else None, texts


def choose(window, box, text):
    """As with the mouse: the list changes, and the window hears of it."""
    user.SendMessageW(box, 0x14E, chosen_in(box)[1].index(text), None)
    user.SendMessageW(user.GetParent(box), 0x111, 1 << 16 | user.GetDlgCtrlID(box), ctypes.c_void_p(box))


def area(hwnd):
    found = wintypes.RECT()
    user.GetWindowRect(hwnd, ctypes.byref(found))
    return found.left, found.top, found.right, found.bottom


def seen(window):
    return {what: chosen_in(user.GetDlgItem(window, number))[0] for number, what in LISTS.items()}


def dialog(but=()):
    """The next window of this program that asks something"""
    for _ in range(300):
        time.sleep(0.1)
        for hwnd in windows():
            owner = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == os.getpid() and user.IsWindowVisible(hwnd) and words(hwnd)[0] == "#32770" and hwnd not in but:
                time.sleep(1.5)
                return hwnd
    print("Nothing opened. Windows:", [words(hwnd) for hwnd in windows() if user.IsWindowVisible(hwnd)], flush=True)
    os._exit(1)


def picture(name):
    if not pictures:
        return
    from PIL import ImageGrab

    pictures.mkdir(parents=True, exist_ok=True)
    try:
        ImageGrab.grab().save(pictures / f"{name}.png")
    except OSError as error:
        print("no picture:", error)


def press(name, button, use):
    """Waits for a dialog of this program, tells what is in it, does something there, and presses OK (1) or Cancel (2)"""
    try:
        hwnd = dialog()
        print(name, words(hwnd), [words(child) for child in windows(hwnd) if words(child)[1]], flush=True)
        picture(name)
        if use:
            use(hwnd)
            picture(name + "-used")
        user.PostMessageW(hwnd, 0x111, button, user.GetDlgItem(hwnd, button) or 0)
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)


def nothing_overlaps(window):
    """What FoldPDF added stands between what was there and the buttons, and inside the window."""
    inner = wintypes.RECT()
    user.GetClientRect(window, ctypes.byref(inner))
    user.MapWindowPoints(window, None, ctypes.byref(inner), 2)
    shown = [child for child in windows(window) if user.GetParent(child) == window and user.IsWindowVisible(child)]
    ours = [child for child in shown if user.GetDlgCtrlID(child) in LISTS or words(child)[1] in ("彩色：", "方向：", "紙張：", "雙面：")]
    assert len(ours) == 8, [words(child) for child in ours]
    for one in ours:
        a = area(one)
        assert inner.left <= a[0] < a[2] <= inner.right and inner.top <= a[1] < a[3] <= inner.bottom, (words(one), a)
        for other in shown:
            b = area(other)
            if other != one:
                assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (words(one), a, words(other), b)
    for button in (1, 2):
        b = area(user.GetDlgItem(window, button))
        assert b[3] <= inner.bottom and b[1] >= max(area(one)[3] for one in ours), (button, b)
    print("places:", [(words(one), area(one)) for one in ours], area(window), flush=True)


def in_time():
    time.sleep(150)
    print("A window did not close.", flush=True)
    os._exit(1)


def opened(name, button, show, use=None):
    threading.Thread(target=press, args=(name, button, use), daemon=True).start()
    told = show()
    print(name, {**told, "driver": len(told["driver"])} if told else told, flush=True)
    return told


with tempfile.TemporaryDirectory() as folder:
    print(win_print.check(Path(folder)))
printer = next((name for name in win_print.printers()["printers"] if win_print.writes_a_file(name)), "")
if printer:
    threading.Thread(target=in_time, daemon=True).start()
    chosen = {"copies": 2, "gray": True, "duplex": "off", "paper": 8, "landscape": True, "layout": "landscape", "lying": False, "wish": {"gray": True}}

    user.CreateWindowExW.restype, user.CreateWindowExW.argtypes = wintypes.HWND, [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
    program = user.CreateWindowExW(0, "STATIC", "FoldPDF", 0x10CF0000, 250, 120, 740, 560, None, None, None, None)

    def system(span, **other):
        return win_print.system(printer, {**chosen, **other}, program, span, 5)

    def in_the_middle(window, of):
        a, b = area(window), area(of)
        print("middle", a, "of", b, flush=True)
        screen = wintypes.RECT()
        user.SystemParametersInfoW(0x30, 0, ctypes.byref(screen), 0)
        for n, (low, high) in enumerate(((screen.left, screen.right), (screen.top, screen.bottom))):
            size = a[n + 2] - a[n]
            wanted = max(low, min((b[n] + b[n + 2] - size) // 2, high - size))
            assert abs(a[n] - wanted) <= 2, (n, a, b, wanted)

    def look(window):
        in_the_middle(window, program)
        nothing_overlaps(window)
        assert seen(window) == {"gray": "黑白", "layout": "橫向", "paper": "A3", "duplex": "單面"}, seen(window)

    told = opened("system", 1, lambda: system((2, 3)), look)
    # Nobody changed anything: without colors, lying, on A3, twice, pages 2 and 3.
    assert told["printer"] == printer and told["span"] == (2, 3) and told["changed"] == ["copies"], told
    assert told["now"] == {"gray": True, "layout": "landscape", "paper": 8, "duplex": "off", "copies": 2}, told
    later = win_print.about(printer, told["driver"])["now"]  # The next print begins as always.
    assert (later["landscape"], later["paper"], later["copies"]) == tuple(win_print.about(printer)["now"][what] for what in ("landscape", "paper", "copies"))

    def change(window):
        choose(window, user.GetDlgItem(window, 0x7F01), "彩色")
        choose(window, user.GetDlgItem(window, 0x7F02), "直向")
        choose(window, user.GetDlgItem(window, 0x7F03), "A4")
    told = opened("system-changed", 1, lambda: system((1, 5)), change)
    assert told["changed"] == ["copies", "gray", "layout", "paper"] and told["span"] == (1, 5), told
    assert told["now"] == {"gray": False, "layout": "portrait", "paper": 9, "duplex": "off", "copies": 2}, told

    def properties(window):
        """The button of Windows opens the window of the driver with what the lists say, and they say what was changed there."""
        choose(window, user.GetDlgItem(window, 0x7F02), "直向")
        user.PostMessageW(window, 0x111, 0x401, user.GetDlgItem(window, 0x401))
        inner = dialog(but=[window])
        picture("system-properties")
        in_the_middle(inner, window)
        boxes = [(box, *chosen_in(box)) for box in windows(inner) if words(box)[0] == "ComboBox"]
        way = next(box for box in boxes if "Landscape" in box[2])
        assert way[1] == "Portrait", boxes
        choose(inner, way[0], "Landscape")
        user.PostMessageW(inner, 0x111, 1, user.GetDlgItem(inner, 1))
        for _ in range(100):
            time.sleep(0.1)
            if not user.IsWindow(inner):
                break
        time.sleep(0.5)
        assert seen(window) == {"gray": "黑白", "layout": "橫向", "paper": "A3", "duplex": "單面"}, seen(window)
    told = opened("system-driver", 1, lambda: system((1, 5)), properties)
    assert told["now"]["layout"] == "landscape" and "layout" in told["changed"], told
    other = next((name for name in win_print.printers()["printers"] if name != printer), "")
    if other:
        print("second printer", other, win_print.about(other), flush=True)
        before = {"gray": "彩色", "layout": "橫向", "paper": "A3", "duplex": "單面"}
        wanted = {"gray": False, "wish": {"gray": False, "paper": 8}}
        on_other = {}

        def change_printer(window, name):
            choose(window, user.GetDlgItem(window, 0x473), name)
            time.sleep(1)

        def there(window):
            assert seen(window) == before, seen(window)
            change_printer(window, other)
            on_other.update(seen(window))
            print("on", other, on_other, {number: chosen_in(user.GetDlgItem(window, number)) for number in LISTS}, flush=True)
            assert on_other["layout"] == "橫向"

        def there_and_back(window):
            there(window)
            change_printer(window, printer)
            assert seen(window) == before, seen(window)
        told = opened("printers-there", 1, lambda: system((1, 5), **wanted), there)
        names = {number: paper for paper, number, *_ in win_print.PAPERS}
        assert told["printer"] == other and told["changed"] == ["copies"], told
        # What is told is what the lists said last.
        assert ({True: "黑白", False: "彩色"}[told["now"]["gray"]], names.get(told["now"]["paper"], "印表機目前的紙張")) == (on_other["gray"], on_other["paper"]), told
        told = opened("printers-back", 1, lambda: system((1, 5), **wanted), there_and_back)
        assert told["printer"] == printer and told["now"] == {"gray": False, "layout": "landscape", "paper": 8, "duplex": "off", "copies": 2}, told
    assert opened("system-some", 1, lambda: system(None, layout="auto"))["now"]["layout"] == "auto"
    assert opened("system-cancel", 2, lambda: system(None)) is None
    told = opened("driver", 1, lambda: win_print.setup(printer, chosen, program), lambda window: in_the_middle(window, program))
    assert told["changed"] == [] and told["now"]["landscape"] and told["now"]["paper"] == 8, told
    assert opened("driver-cancel", 2, lambda: win_print.setup(printer, chosen, 0)) is None
    print("Both windows begin with what was chosen, and tell it back.")
